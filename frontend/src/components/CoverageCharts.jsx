export function CategoryCoverageChart({ categoryStats = [] }) {
  if (!categoryStats.length) return null;

  const maxVal = Math.max(
    1,
    ...categoryStats.map((c) =>
      Math.max(c.faculty_covered_count + c.faculty_gap_count, c.fdp_count)
    )
  );

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Category Coverage vs. Potential Training Gaps
          </h3>
          <p className="text-xs text-slate-500">
            Faculty covered via attendance vs. faculty with uncovered direct relevance per category
          </p>
        </div>
        <div className="flex items-center gap-4 text-xs text-slate-600">
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" />
            Covered Faculty
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm bg-amber-500" />
            Potential Gaps
          </span>
        </div>
      </div>

      <div className="mt-5 space-y-3">
        {categoryStats.map((cat) => {
          const coveredPct = (cat.faculty_covered_count / maxVal) * 100;
          const gapPct = (cat.faculty_gap_count / maxVal) * 100;
          return (
            <div key={cat.category_id} className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-slate-800 truncate pr-2">
                  {cat.category_name}
                </span>
                <span className="shrink-0 text-slate-500">
                  {cat.fdp_count} FDPs · {cat.faculty_covered_count} covered ·{' '}
                  {cat.faculty_gap_count} gaps
                </span>
              </div>
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
                {cat.faculty_covered_count > 0 && (
                  <div
                    className="bg-emerald-500 transition-all"
                    style={{ width: `${coveredPct}%` }}
                    title={`Covered faculty: ${cat.faculty_covered_count}`}
                  />
                )}
                {cat.faculty_gap_count > 0 && (
                  <div
                    className="bg-amber-500 transition-all"
                    style={{ width: `${gapPct}%` }}
                    title={`Potential coverage gaps: ${cat.faculty_gap_count}`}
                  />
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function DepartmentBreakdownCard({ departments = [], totalFaculty = 0 }) {
  if (!departments.length) return null;
  const denom = Math.max(1, totalFaculty);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      <h3 className="text-base font-semibold text-slate-900">
        Department Distribution
      </h3>
      <p className="text-xs text-slate-500">
        Faculty distribution across academic departments
      </p>
      <div className="mt-4 space-y-3">
        {departments.map((dept) => {
          const pct = Math.round((dept.faculty_count / denom) * 100);
          return (
            <div key={dept.department}>
              <div className="flex justify-between text-xs font-medium text-slate-700">
                <span>{dept.department}</span>
                <span>
                  {dept.faculty_count} faculty ({pct}%)
                </span>
              </div>
              <div className="mt-1 h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-indigo-600"
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
