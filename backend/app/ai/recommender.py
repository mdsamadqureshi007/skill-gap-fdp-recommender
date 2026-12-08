"""End-to-end grounded RAG FDP recommendation pipeline."""

from datetime import date
import logging
import re
from typing import Any

from app.ai.embeddings import EmbedderProtocol
from app.ai.groq_client import GroqUnavailableError, generate_groq_explanations
from app.ai.vector_store import (
    get_persist_dir_lock,
    get_vector_store_status,
    query_similar_fdps,
    reindex_all_fdps,
)
from app.models.faculty_model import get_faculty_by_id
from app.models.fdp_model import get_fdp_by_id, is_fdp_expired
from app.services.skill_gap_service import (
    FRAMING_DISCLAIMER,
    analyze_faculty_skill_gaps,
)

MIN_HYBRID_RELEVANCE = 0.25
logger = logging.getLogger(__name__)


def _tokenize_terms(items: list[str]) -> set[str]:
    stop = {"and", "the", "for", "with", "using", "systems", "engineering", "based"}
    tokens: set[str] = set()
    for text in items:
        for word in re.findall(r"[a-zA-Z0-9]+", text.lower()):
            if len(word) >= 3 and word not in stop:
                tokens.add(word)
    return tokens


def _build_retrieval_query(faculty: dict, gap_analysis: dict) -> str:
    subjects = ", ".join(s["name"] for s in faculty.get("subjects", []))
    interests = ", ".join(r["name"] for r in faculty.get("research_interests", []))
    high_gaps = ", ".join(
        g["name"]
        for g in gap_analysis.get("potential_coverage_gaps", [])
        if g["gap_priority"] == "high"
    )
    mod_gaps = ", ".join(
        g["name"]
        for g in gap_analysis.get("potential_coverage_gaps", [])
        if g["gap_priority"] == "moderate"
    )
    parts = [
        f"Faculty department: {faculty['department']}.",
        f"Subjects taught: {subjects or 'None listed'}.",
        f"Research interests: {interests or 'None listed'}.",
    ]
    if faculty.get("qualifications"):
        parts.append(f"Qualifications: {faculty['qualifications']}.")
    if faculty.get("skills_summary"):
        parts.append(f"Technical skills: {faculty['skills_summary']}.")
    if faculty.get("experience_summary"):
        parts.append(f"Experience & projects: {faculty['experience_summary'][:300]}.")
    if faculty.get("publications_summary"):
        parts.append(f"Publications: {faculty['publications_summary'][:300]}.")
    parts.append(f"Priority potential FDP coverage gaps: {high_gaps or 'None'}.")
    parts.append(f"Domain-adjacent areas: {mod_gaps or 'None'}.")
    return " ".join(parts)


def _deterministic_explanation(candidate: dict, faculty: dict) -> dict[str, Any]:
    fdp = candidate["fdp"]
    primary_gaps = candidate["primary_matched_gaps"]
    secondary_gaps = candidate["secondary_matched_gaps"]
    matched_terms = candidate["matched_profile_terms"]
    sim_pct = round(candidate["semantic_similarity"] * 100)

    parts = []
    if primary_gaps:
        parts.append(
            f"Directly addresses potential FDP coverage gap(s) in {', '.join(primary_gaps)}."
        )
    if secondary_gaps:
        parts.append(
            f"Primary category is {fdp['primary_category_name']}; "
            f"partially overlaps potential coverage gap(s) in {', '.join(secondary_gaps)} "
            "(secondary topic coverage)."
        )
    if matched_terms:
        parts.append(
            f"Aligns with profile keywords ({', '.join(matched_terms[:5])}) from "
            f"{faculty['name']}'s subjects or research interests."
        )
    parts.append(
        f"Achieved {sim_pct}% semantic similarity against the faculty profile using "
        "all-MiniLM-L6-v2 embeddings."
    )

    highlights = []
    if primary_gaps:
        highlights.append(f"Primary gap: {', '.join(primary_gaps)}")
    if secondary_gaps:
        highlights.append(f"Partial gap overlap: {', '.join(secondary_gaps)}")
    if matched_terms:
        highlights.append(f"Topic overlap: {', '.join(matched_terms[:4])}")
    highlights.append(f"Semantic similarity: {sim_pct}%")

    return {
        "why_recommended": " ".join(parts),
        "alignment_highlights": highlights,
    }


def recommend_fdps_for_faculty(
    faculty_id: int,
    top_k: int = 5,
    use_llm: bool = True,
    include_expired: bool = False,
    reference_date: str | None = None,
    db_path: str | None = None,
    persist_dir: str | None = None,
    embedder: EmbedderProtocol | None = None,
    groq_client: Any | None = None,
) -> dict[str, Any]:
    """Run hybrid SQLite + Rule-Based Gap + ChromaDB RAG + Groq recommendation workflow."""
    today_str = reference_date or date.today().isoformat()

    # 1 & 2. Retrieve faculty profile + attendance from SQLite
    faculty = get_faculty_by_id(faculty_id, db_path=db_path)
    attended_fdp_ids = {a["fdp_id"] for a in faculty.get("attended_fdps", [])}

    # 3 & 4. Rule-based coverage gap analysis
    gap_analysis = analyze_faculty_skill_gaps(faculty_id, db_path=db_path)
    potential_gaps = gap_analysis["potential_coverage_gaps"]
    high_gap_cat_ids = {
        g["category_id"] for g in potential_gaps if g["gap_priority"] == "high"
    }
    mod_gap_cat_ids = {
        g["category_id"] for g in potential_gaps if g["gap_priority"] == "moderate"
    }
    direct_cat_ids = {
        c["category_id"]
        for c in gap_analysis["category_breakdown"]
        if c["relevance"] == "directly_relevant"
    }
    gap_name_by_id = {g["category_id"]: g["name"] for g in potential_gaps}

    # 5. Construct retrieval query & reconcile ChromaDB under per-directory lock
    retrieval_query = _build_retrieval_query(faculty, gap_analysis)
    vector_sync_status = "synced"
    vector_sync_warning: str | None = None
    repair_failed = False

    status = get_vector_store_status(db_path=db_path, persist_dir=persist_dir)
    if not status["is_synced"] or (status["sql_fdp_count"] > 0 and status["vector_count"] == 0):
        with get_persist_dir_lock(persist_dir):
            # Recheck synchronization status after acquiring the lock to prevent redundant repairs
            status = get_vector_store_status(db_path=db_path, persist_dir=persist_dir)
            if not status["is_synced"] or (
                status["sql_fdp_count"] > 0 and status["vector_count"] == 0
            ):
                logger.info(
                    "Reconciling ChromaDB vectors with SQLite before recommendation "
                    "(sql=%s, chroma=%s, missing=%s, orphans=%s).",
                    status["sql_fdp_count"],
                    status["vector_count"],
                    status["missing_count"],
                    status["orphan_count"],
                )
                try:
                    reindex_all_fdps(
                        db_path=db_path, persist_dir=persist_dir, embedder=embedder
                    )
                    status = get_vector_store_status(db_path=db_path, persist_dir=persist_dir)
                    vector_sync_status = "repaired" if status["is_synced"] else "degraded"
                    if not status["is_synced"]:
                        vector_sync_warning = (
                            f"ChromaDB synchronization remains incomplete ({status['missing_count']} "
                            f"missing, {status['orphan_count']} orphan vectors)."
                        )
                except Exception as exc:
                    repair_failed = True
                    vector_sync_status = "failed" if status["vector_count"] == 0 else "degraded"
                    logger.warning(
                        "ChromaDB vector synchronization repair failed (%s): sql=%s, chroma=%s, missing=%s.",
                        type(exc).__name__,
                        status["sql_fdp_count"],
                        status["vector_count"],
                        status["missing_count"],
                    )
                    vector_sync_warning = (
                        f"ChromaDB vector repair failed ({type(exc).__name__}); "
                        "recommendations could not be synchronized with SQLite."
                    )

    if status["sql_fdp_count"] == 0 and status["vector_count"] == 0:
        return {
            "faculty": gap_analysis["faculty"],
            "retrieval_query": retrieval_query,
            "explanation_mode": "none",
            "llm_status": "FDP catalogue is empty; add or import FDPs first.",
            "vector_sync_status": "empty",
            "vector_is_synced": True,
            "vector_sync_warning": None,
            "include_expired": include_expired,
            "excluded_expired_count": 0,
            "potential_coverage_gaps": potential_gaps,
            "recommendations": [],
            "no_match_message": (
                "No FDP programs are currently available in the catalogue. "
                "Add or import FDP programs before generating recommendations."
            ),
            "disclaimer": FRAMING_DISCLAIMER,
        }

    if status["vector_count"] == 0 and (repair_failed or status["sql_fdp_count"] > 0):
        return {
            "faculty": gap_analysis["faculty"],
            "retrieval_query": retrieval_query,
            "explanation_mode": "none",
            "llm_status": "Recommendations could not be retrieved because ChromaDB vector synchronization failed.",
            "vector_sync_status": "failed",
            "vector_is_synced": False,
            "vector_sync_warning": vector_sync_warning
            or "ChromaDB contains no indexed vectors despite existing SQLite FDPs.",
            "include_expired": include_expired,
            "excluded_expired_count": 0,
            "potential_coverage_gaps": potential_gaps,
            "recommendations": [],
            "no_match_message": (
                "Recommendations cannot currently be retrieved safely because ChromaDB vector "
                "synchronization failed. Please check server logs and retry embedding sync."
            ),
            "disclaimer": FRAMING_DISCLAIMER,
        }

    profile_tokens = _tokenize_terms(
        [s["name"] for s in faculty.get("subjects", [])]
        + [r["name"] for r in faculty.get("research_interests", [])]
        + ([faculty["qualifications"]] if faculty.get("qualifications") else [])
        + ([faculty["skills_summary"]] if faculty.get("skills_summary") else [])
        + ([faculty["experience_summary"]] if faculty.get("experience_summary") else [])
        + ([faculty["publications_summary"]] if faculty.get("publications_summary") else [])
    )

    def _collect_scored_candidates(fetch_k: int) -> tuple[list[dict[str, Any]], int]:
        hits = query_similar_fdps(
            retrieval_query,
            top_k=fetch_k,
            persist_dir=persist_dir,
            embedder=embedder,
        )
        candidates: list[dict[str, Any]] = []
        expired_skipped = 0
        for hit in hits:
            fdp_id = hit["fdp_id"]
            if fdp_id in attended_fdp_ids:
                continue
            try:
                fdp = get_fdp_by_id(fdp_id, db_path=db_path)
            except Exception as exc:
                logger.warning(
                    "Skipping missing or unreadable FDP id=%s during RAG hydration: %s",
                    fdp_id,
                    type(exc).__name__,
                )
                continue

            expired = is_fdp_expired(fdp.get("end_date"), reference_date=today_str)
            if not include_expired and expired:
                expired_skipped += 1
                continue

            cat_weights: dict[int, float] = {
                int(c["id"]): float(c.get("relevance_weight", 1.0))
                for c in fdp.get("categories", [])
            }
            primary_cat_id = int(fdp["primary_category_id"])
            cat_weights.setdefault(primary_cat_id, 1.0)
            cat_weights[primary_cat_id] = max(cat_weights[primary_cat_id], 1.0)

            fdp_cat_ids = set(cat_weights.keys())
            matched_high = fdp_cat_ids & high_gap_cat_ids
            matched_mod = fdp_cat_ids & mod_gap_cat_ids
            matched_direct = fdp_cat_ids & direct_cat_ids

            if matched_high:
                gap_score = max(cat_weights[cid] for cid in matched_high)
            elif matched_mod:
                gap_score = 0.55 * max(cat_weights[cid] for cid in matched_mod)
            elif matched_direct:
                gap_score = 0.35 * max(cat_weights[cid] for cid in matched_direct)
            else:
                gap_score = 0.0

            fdp_text = f"{fdp['title']} {fdp['topics']} {fdp['description']}".lower()
            matched_terms = sorted(
                tok for tok in profile_tokens if re.search(rf"\b{re.escape(tok)}\b", fdp_text)
            )
            overlap_score = (
                min(1.0, len(matched_terms) / max(1, min(4, len(profile_tokens))))
                if profile_tokens
                else 0.0
            )

            sim = hit["semantic_similarity"]
            hybrid_score = round((0.55 * sim) + (0.30 * gap_score) + (0.15 * overlap_score), 4)

            if hybrid_score < MIN_HYBRID_RELEVANCE:
                continue

            matched_gap_ids = sorted(matched_high | matched_mod)
            matched_gap_names = [
                gap_name_by_id[cid] for cid in matched_gap_ids if cid in gap_name_by_id
            ]
            primary_matched_gaps = [
                gap_name_by_id[cid]
                for cid in matched_gap_ids
                if cid in gap_name_by_id and cat_weights[cid] >= 0.8
            ]
            secondary_matched_gaps = [
                gap_name_by_id[cid]
                for cid in matched_gap_ids
                if cid in gap_name_by_id and cat_weights[cid] < 0.8
            ]

            candidates.append(
                {
                    "fdp": {**fdp, "is_expired": expired},
                    "semantic_similarity": sim,
                    "gap_alignment_score": round(gap_score, 4),
                    "keyword_overlap_score": round(overlap_score, 4),
                    "hybrid_score": hybrid_score,
                    "matched_gap_categories": matched_gap_names,
                    "primary_matched_gaps": primary_matched_gaps,
                    "secondary_matched_gaps": secondary_matched_gaps,
                    "matched_profile_terms": matched_terms,
                }
            )
        return candidates, expired_skipped

    # 6-9. Retrieve widened candidate pool before attendance & expiry filtering;
    # if fewer than top_k survive and more vectors exist, expand to full collection.
    total_vectors = status["vector_count"]
    initial_k = min(total_vectors, max(25, top_k * 5 + len(attended_fdp_ids) + 15))
    try:
        scored_candidates, excluded_expired_count = _collect_scored_candidates(initial_k)
        if len(scored_candidates) < top_k and initial_k < total_vectors:
            scored_candidates, excluded_expired_count = _collect_scored_candidates(total_vectors)
    except Exception as exc:
        logger.warning("ChromaDB similarity retrieval failed (%s).", type(exc).__name__)
        return {
            "faculty": gap_analysis["faculty"],
            "retrieval_query": retrieval_query,
            "explanation_mode": "none",
            "llm_status": "Recommendations could not be retrieved because ChromaDB vector search failed.",
            "vector_sync_status": "failed",
            "vector_is_synced": False,
            "vector_sync_warning": (
                f"ChromaDB retrieval failed ({type(exc).__name__}); "
                "semantic recommendations could not be retrieved safely."
            ),
            "include_expired": include_expired,
            "excluded_expired_count": 0,
            "potential_coverage_gaps": potential_gaps,
            "recommendations": [],
            "no_match_message": (
                "Recommendations cannot currently be retrieved safely because ChromaDB vector "
                "search failed. Please inspect server logs and verify the vector index."
            ),
            "disclaimer": FRAMING_DISCLAIMER,
        }

    scored_candidates.sort(
        key=lambda c: (c["hybrid_score"], c["semantic_similarity"]), reverse=True
    )
    top_candidates = scored_candidates[:top_k]

    if not top_candidates:
        no_match_msg = (
            "No suitable upcoming FDP program currently available in the catalogue "
            "matches this faculty member's subjects, research interests, and "
            "uncovered categories above the relevance threshold."
        )
        if excluded_expired_count > 0:
            no_match_msg = (
                f"{excluded_expired_count} matching historical FDP(s) were excluded because "
                "their end date has already passed. You can enable 'Include expired FDPs' to view past programs."
            )
        return {
            "faculty": gap_analysis["faculty"],
            "retrieval_query": retrieval_query,
            "explanation_mode": "none",
            "llm_status": "No matching upcoming FDP met the minimum relevance threshold.",
            "vector_sync_status": vector_sync_status,
            "vector_is_synced": status["is_synced"] and not repair_failed,
            "vector_sync_warning": vector_sync_warning,
            "include_expired": include_expired,
            "excluded_expired_count": excluded_expired_count,
            "potential_coverage_gaps": potential_gaps,
            "recommendations": [],
            "no_match_message": no_match_msg,
            "disclaimer": FRAMING_DISCLAIMER,
        }

    # 10, 11 & 12. Groq personalized explanations + validation + deterministic fallback
    groq_explanations: dict[int, dict[str, Any]] = {}
    explanation_mode = "deterministic_fallback"
    llm_status = "LLM explanation disabled by request; using Python fallback."

    if use_llm:
        try:
            groq_explanations = generate_groq_explanations(
                faculty=faculty,
                potential_gaps=potential_gaps,
                candidates=top_candidates,
                client=groq_client,
            )
            explanation_mode = "groq_llm_grounded"
            llm_status = "Personalized explanations generated by Groq and validated against SQLite FDP records."
        except GroqUnavailableError as exc:
            explanation_mode = "deterministic_fallback"
            llm_status = f"Using Python fallback explanation ({exc})"

    # 13. Build validated final response using SQLite as single source of truth for FDP fields
    final_recommendations: list[dict[str, Any]] = []
    for rank, cand in enumerate(top_candidates, start=1):
        fdp = cand["fdp"]
        fdp_id = fdp["id"]
        exp = groq_explanations.get(fdp_id) or _deterministic_explanation(
            cand, faculty
        )
        final_recommendations.append(
            {
                "rank": rank,
                "fdp_id": fdp["id"],
                "fdp_code": fdp["fdp_code"],
                "title": fdp["title"],
                "description": fdp["description"],
                "primary_category": fdp["primary_category_name"],
                "organizer": fdp["organizer"],
                "start_date": fdp["start_date"],
                "end_date": fdp["end_date"],
                "duration_hours": fdp["duration_hours"],
                "mode": fdp["mode"],
                "topics": fdp["topics"],
                "is_synthetic": fdp["is_synthetic"],
                "is_expired": fdp.get("is_expired", False),
                "scores": {
                    "hybrid_score": cand["hybrid_score"],
                    "semantic_similarity": cand["semantic_similarity"],
                    "gap_alignment_score": cand["gap_alignment_score"],
                    "keyword_overlap_score": cand["keyword_overlap_score"],
                },
                "matched_gap_categories": cand["matched_gap_categories"],
                "primary_matched_gaps": cand["primary_matched_gaps"],
                "secondary_matched_gaps": cand["secondary_matched_gaps"],
                "matched_profile_terms": cand["matched_profile_terms"],
                "why_recommended": exp["why_recommended"],
                "alignment_highlights": exp["alignment_highlights"],
                "explanation_source": "groq"
                if fdp_id in groq_explanations
                else "python_fallback",
            }
        )

    return {
        "faculty": gap_analysis["faculty"],
        "retrieval_query": retrieval_query,
        "explanation_mode": explanation_mode,
        "llm_status": llm_status,
        "vector_sync_status": vector_sync_status,
        "vector_is_synced": status["is_synced"] and not repair_failed,
        "vector_sync_warning": vector_sync_warning,
        "include_expired": include_expired,
        "excluded_expired_count": excluded_expired_count,
        "potential_coverage_gaps": potential_gaps,
        "recommendations": final_recommendations,
        "no_match_message": None,
        "disclaimer": FRAMING_DISCLAIMER,
    }
