"""Transparent Python rule-based FDP coverage & potential training gap engine.

Important framing:
Not attending an FDP in a category NEVER proves a faculty member lacks that skill.
All uncovered categories are reported strictly as potential FDP coverage gaps
or unrecorded training areas relative to teaching and research profiles.
"""

import re

from app.database.db import get_db_connection
from app.models.faculty_model import get_faculty_by_id
from app.models.taxonomy_model import list_skill_categories

FRAMING_DISCLAIMER = (
    "Not attending an FDP does not indicate lack of skill or competence. "
    "These findings represent potential FDP coverage gaps based solely on "
    "recorded subjects taught, research interests, and logged FDP attendance."
)


def _match_categories_for_item(item: dict, categories: list[dict]) -> set[int]:
    """Map a subject or research interest to category IDs via FK or whole-word keywords."""
    if item.get("category_id"):
        return {int(item["category_id"])}

    matched: set[int] = set()
    text = f"{item.get('name', '')} {item.get('department', '')}".lower()
    for cat in categories:
        kw_tokens = [
            kw.strip().lower()
            for kw in (cat.get("keywords") or "").split(",")
            if kw.strip()
        ]
        for kw in kw_tokens:
            if re.search(rf"\b{re.escape(kw)}\b", text):
                matched.add(cat["id"])
                break
    return matched


def analyze_faculty_skill_gaps(
    faculty_id: int, db_path: str | None = None
) -> dict:
    """Compute transparent rule-based FDP coverage and potential gap analysis."""
    faculty = get_faculty_by_id(faculty_id, db_path=db_path)
    categories = list_skill_categories(db_path=db_path)
    cat_by_id = {c["id"]: c for c in categories}

    # 1. Map subjects and research interests to categories
    subject_cat_sources: dict[int, list[str]] = {}
    for subj in faculty["subjects"]:
        for cid in _match_categories_for_item(subj, categories):
            subject_cat_sources.setdefault(cid, []).append(subj["name"])

    research_cat_sources: dict[int, list[str]] = {}
    for interest in faculty["research_interests"]:
        for cid in _match_categories_for_item(interest, categories):
            research_cat_sources.setdefault(cid, []).append(interest["name"])

    directly_relevant_ids = set(subject_cat_sources.keys()) | set(
        research_cat_sources.keys()
    )
    active_domains = {
        cat_by_id[cid]["parent_domain"]
        for cid in directly_relevant_ids
        if cid in cat_by_id
    }

    # 2. Map attended FDPs to covered categories via fdp_skill_categories + primary_category_id
    covered_map: dict[int, list[dict]] = {}
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT a.fdp_id, a.attended_date, a.completion_status,
                   f.fdp_code, f.title, fsc.category_id, fsc.relevance_weight
            FROM attendance a
            JOIN fdps f ON f.id = a.fdp_id
            JOIN fdp_skill_categories fsc ON fsc.fdp_id = f.id
            WHERE a.faculty_id = ?
            ORDER BY a.attended_date DESC
            """,
            (faculty_id,),
        ).fetchall()
        for row in rows:
            cid = row["category_id"]
            covered_map.setdefault(cid, []).append(
                {
                    "fdp_id": row["fdp_id"],
                    "fdp_code": row["fdp_code"],
                    "title": row["title"],
                    "attended_date": row["attended_date"],
                    "completion_status": row["completion_status"],
                    "relevance_weight": row["relevance_weight"],
                }
            )
    finally:
        conn.close()

    # 3. Classify every taxonomy category deterministically
    category_breakdown: list[dict] = []
    covered_categories: list[dict] = []
    potential_gaps: list[dict] = []
    unrelated_categories: list[dict] = []
    divergence_categories: list[dict] = []

    for cat in categories:
        cid = cat["id"]
        subj_matches = subject_cat_sources.get(cid, [])
        res_matches = research_cat_sources.get(cid, [])
        attended_in_cat = covered_map.get(cid, [])
        is_covered = len(attended_in_cat) > 0

        if cid in directly_relevant_ids:
            relevance = "directly_relevant"
        elif cat["parent_domain"] in active_domains:
            relevance = "partially_relevant"
        else:
            relevance = "unrelated"

        # Transparent human-readable rule explanation
        reasons = []
        if subj_matches:
            reasons.append(f"Taught subject(s): {', '.join(subj_matches)}")
        if res_matches:
            reasons.append(f"Research interest(s): {', '.join(res_matches)}")
        if relevance == "partially_relevant":
            reasons.append(
                f"Shares parent domain '{cat['parent_domain']}' with faculty's active areas"
            )
        if relevance == "unrelated":
            reasons.append(
                "No direct match with recorded subjects, research interests, or active domains"
            )

        if is_covered:
            fdp_titles = ", ".join(item["title"] for item in attended_in_cat)
            coverage_status = "covered"
            reasons.append(f"Covered via recorded FDP attendance: {fdp_titles}")
        elif relevance == "directly_relevant":
            coverage_status = "potential_gap_high"
            reasons.append(
                "No recorded FDP attendance in this directly relevant category (potential training coverage gap)"
            )
        elif relevance == "partially_relevant":
            coverage_status = "potential_gap_moderate"
            reasons.append(
                "No recorded FDP attendance in this domain-adjacent category (optional exploratory FDP opportunity)"
            )
        else:
            coverage_status = "not_applicable"

        entry = {
            "category_id": cid,
            "slug": cat["slug"],
            "name": cat["name"],
            "parent_domain": cat["parent_domain"],
            "relevance": relevance,
            "coverage_status": coverage_status,
            "is_covered": is_covered,
            "matched_subjects": subj_matches,
            "matched_research_interests": res_matches,
            "attended_fdps": attended_in_cat,
            "explanation": " | ".join(reasons),
        }
        category_breakdown.append(entry)

        if is_covered:
            covered_categories.append(entry)
        if not is_covered and relevance in ("directly_relevant", "partially_relevant"):
            potential_gaps.append(
                {
                    **entry,
                    "gap_priority": "high"
                    if relevance == "directly_relevant"
                    else "moderate",
                }
            )
        if relevance == "unrelated":
            unrelated_categories.append(entry)

        if res_matches and not subj_matches:
            divergence_categories.append(
                {
                    "category_id": cid,
                    "category_name": cat["name"],
                    "research_interests": res_matches,
                    "is_covered_by_fdp": is_covered,
                    "note": (
                        f"Research interest ({', '.join(res_matches)}) extends beyond "
                        "current teaching subjects into this category."
                    ),
                }
            )

    direct_total = sum(
        1 for c in category_breakdown if c["relevance"] == "directly_relevant"
    )
    direct_covered = sum(
        1
        for c in category_breakdown
        if c["relevance"] == "directly_relevant" and c["is_covered"]
    )
    coverage_percentage = (
        round((direct_covered / direct_total) * 100, 1) if direct_total > 0 else 100.0
    )

    # Sort potential gaps so high-priority directly relevant gaps appear first
    potential_gaps.sort(
        key=lambda g: (0 if g["gap_priority"] == "high" else 1, g["name"])
    )

    return {
        "faculty": {
            "id": faculty["id"],
            "faculty_code": faculty["faculty_code"],
            "name": faculty["name"],
            "department": faculty["department"],
            "designation": faculty["designation"],
            "is_synthetic": faculty["is_synthetic"],
            "subjects": [s["name"] for s in faculty["subjects"]],
            "research_interests": [
                r["name"] for r in faculty["research_interests"]
            ],
            "attendance_count": faculty["attendance_count"],
        },
        "summary": {
            "directly_relevant_total": direct_total,
            "directly_relevant_covered": direct_covered,
            "directly_relevant_gap_count": direct_total - direct_covered,
            "partially_relevant_gap_count": sum(
                1 for g in potential_gaps if g["gap_priority"] == "moderate"
            ),
            "covered_category_count": len(covered_categories),
            "unrelated_category_count": len(unrelated_categories),
            "coverage_percentage": coverage_percentage,
        },
        "covered_categories": covered_categories,
        "potential_coverage_gaps": potential_gaps,
        "unrelated_categories": unrelated_categories,
        "subject_research_divergence": divergence_categories,
        "category_breakdown": category_breakdown,
        "disclaimer": FRAMING_DISCLAIMER,
    }
