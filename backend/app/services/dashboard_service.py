"""Dashboard aggregation service combining SQLite counts and coverage metrics."""

from app.database.db import get_db_connection
from app.models.faculty_model import list_faculty
from app.models.taxonomy_model import list_skill_categories
from app.services.skill_gap_service import FRAMING_DISCLAIMER, analyze_faculty_skill_gaps


def get_dashboard_summary(
    db_path: str | None = None,
    *,
    restrict_faculty_id: int | None = None,
    is_faculty_scoped: bool = False,
) -> dict:
    """Compute overall KPIs, category coverage stats, and faculty coverage rows."""
    conn = get_db_connection(db_path)
    try:
        total_fdps = conn.execute("SELECT COUNT(*) FROM fdps").fetchone()[0]
        real_fdps = conn.execute(
            "SELECT COUNT(*) FROM fdps WHERE is_synthetic = 0"
        ).fetchone()[0]
        synthetic_fdps = total_fdps - real_fdps
        total_categories = conn.execute(
            "SELECT COUNT(*) FROM skill_categories"
        ).fetchone()[0]

        if is_faculty_scoped:
            if restrict_faculty_id is None:
                total_faculty = real_faculty = synthetic_faculty = total_attendance = 0
                dept_rows = []
            else:
                total_faculty = conn.execute(
                    "SELECT COUNT(*) FROM faculty WHERE id = ?",
                    (restrict_faculty_id,),
                ).fetchone()[0]
                real_faculty = conn.execute(
                    "SELECT COUNT(*) FROM faculty WHERE id = ? AND is_synthetic = 0",
                    (restrict_faculty_id,),
                ).fetchone()[0]
                synthetic_faculty = total_faculty - real_faculty
                total_attendance = conn.execute(
                    "SELECT COUNT(*) FROM attendance WHERE faculty_id = ?",
                    (restrict_faculty_id,),
                ).fetchone()[0]
                dept_rows = conn.execute(
                    """
                    SELECT department, COUNT(*) AS faculty_count
                    FROM faculty
                    WHERE id = ?
                    GROUP BY department
                    """,
                    (restrict_faculty_id,),
                ).fetchall()
        else:
            total_faculty = conn.execute("SELECT COUNT(*) FROM faculty").fetchone()[0]
            real_faculty = conn.execute(
                "SELECT COUNT(*) FROM faculty WHERE is_synthetic = 0"
            ).fetchone()[0]
            synthetic_faculty = total_faculty - real_faculty
            total_attendance = conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0]
            dept_rows = conn.execute(
                """
                SELECT department, COUNT(*) AS faculty_count
                FROM faculty
                GROUP BY department
                ORDER BY faculty_count DESC, department
                """
            ).fetchall()

        fdp_cat_rows = conn.execute(
            """
            SELECT sc.id AS category_id, sc.name AS category_name,
                   COUNT(DISTINCT f.id) AS fdp_count,
                   COUNT(DISTINCT a.id) AS attendance_count
            FROM skill_categories sc
            LEFT JOIN fdps f ON f.primary_category_id = sc.id
            LEFT JOIN attendance a ON a.fdp_id = f.id
            GROUP BY sc.id
            ORDER BY sc.name
            """
        ).fetchall()
    finally:
        conn.close()

    faculty_list = list_faculty(db_path=db_path)
    if is_faculty_scoped:
        faculty_list = (
            [f for f in faculty_list if f["id"] == restrict_faculty_id]
            if restrict_faculty_id is not None
            else []
        )
    categories = list_skill_categories(db_path=db_path)

    faculty_coverage: list[dict] = []
    cat_gap_counts: dict[int, int] = {c["id"]: 0 for c in categories}
    cat_covered_counts: dict[int, int] = {c["id"]: 0 for c in categories}

    total_high_gaps = 0
    for fac in faculty_list:
        analysis = analyze_faculty_skill_gaps(fac["id"], db_path=db_path)
        summary = analysis["summary"]
        high_gaps = [
            g for g in analysis["potential_coverage_gaps"] if g["gap_priority"] == "high"
        ]
        total_high_gaps += len(high_gaps)

        for cov in analysis["covered_categories"]:
            cat_covered_counts[cov["category_id"]] = (
                cat_covered_counts.get(cov["category_id"], 0) + 1
            )
        for gap in high_gaps:
            cat_gap_counts[gap["category_id"]] = (
                cat_gap_counts.get(gap["category_id"], 0) + 1
            )

        faculty_coverage.append(
            {
                "faculty_id": fac["id"],
                "faculty_code": fac["faculty_code"],
                "name": fac["name"],
                "department": fac["department"],
                "designation": fac["designation"],
                "attendance_count": fac["attendance_count"],
                "directly_relevant_total": summary["directly_relevant_total"],
                "directly_relevant_covered": summary["directly_relevant_covered"],
                "high_priority_gap_count": len(high_gaps),
                "coverage_percentage": summary["coverage_percentage"],
                "uncovered_direct_categories": [g["name"] for g in high_gaps],
            }
        )

    category_stats = []
    for row in fdp_cat_rows:
        cid = row["category_id"]
        category_stats.append(
            {
                "category_id": cid,
                "category_name": row["category_name"],
                "fdp_count": row["fdp_count"],
                "attendance_count": row["attendance_count"],
                "faculty_covered_count": cat_covered_counts.get(cid, 0),
                "faculty_gap_count": cat_gap_counts.get(cid, 0),
            }
        )

    avg_coverage = (
        round(
            sum(f["coverage_percentage"] for f in faculty_coverage)
            / len(faculty_coverage),
            1,
        )
        if faculty_coverage
        else 0.0
    )

    return {
        "totals": {
            "total_faculty": total_faculty,
            "real_faculty": real_faculty,
            "synthetic_faculty": synthetic_faculty,
            "total_fdps": total_fdps,
            "real_fdps": real_fdps,
            "synthetic_fdps": synthetic_fdps,
            "total_attendance": total_attendance,
            "total_categories": total_categories,
            "total_high_priority_gaps": total_high_gaps,
            "average_direct_coverage_percentage": avg_coverage,
            "is_empty": total_faculty == 0 and total_fdps == 0,
            "demo_mode_active": synthetic_faculty > 0 or synthetic_fdps > 0,
        },
        "department_breakdown": [dict(r) for r in dept_rows],
        "category_stats": category_stats,
        "faculty_coverage": faculty_coverage,
        "disclaimer": FRAMING_DISCLAIMER,
        "synthetic_data_notice": (
            "Records flagged with is_synthetic=true are fictional demonstration "
            "records created for academic project evaluation."
        ),
    }
