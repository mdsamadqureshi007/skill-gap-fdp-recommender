import { useCallback, useEffect, useState } from 'react';
import {
  CategoryCoverageChart,
  DepartmentBreakdownCard,
} from '../components/CoverageCharts';
import {
  DisclaimerBanner,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { useAuth } from '../context/AuthContext';
import { fetchDashboard, loadDemoDataset } from '../services/api';

function KpiCard({ label, value, subtext, accent = 'indigo' }) {
  const accentMap = {
    indigo: 'border-l-indigo-600',
    emerald: 'border-l-emerald-600',
    amber: 'border-l-amber-500',
    sky: 'border-l-sky-600',
  };
  return (
    <div
      className={`rounded-xl border border-slate-200 border-l-4 ${accentMap[accent]} bg-white p-5 shadow-xs`}
    >
      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
        {label}
      </p>
      <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
      {subtext && <p className="mt-1 text-xs text-slate-500">{subtext}</p>}
    </div>
  );
}

export function DashboardPage({
  onInspectFaculty,
  onNavigate,
  onDatasetChanged,
}) {
  const { user, isAdmin } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [loadingDemo, setLoadingDemo] = useState(false);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchDashboard();
      setData(res);
    } catch (err) {
      setError(err.message || 'Failed to load dashboard summary.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const handleLoadDemo = async () => {
    setLoadingDemo(true);
    setError('');
    try {
      const res = await loadDemoDataset();
      await loadDashboard();
      if (onDatasetChanged) onDatasetChanged();
      if (res?.vector_sync?.status === 'deferred') {
        setError(
          res.vector_sync.message ||
            'Demo records loaded, but ChromaDB vector indexing was deferred. Retry Load Sample Demo Data or Reindex.'
        );
      }
    } catch (err) {
      setError(err.message || 'Failed to load sample demo dataset.');
    } finally {
      setLoadingDemo(false);
    }
  };

  if (loading) return <LoadingState message="Loading dashboard analytics..." />;
  if (error) return <ErrorBanner message={error} onRetry={loadDashboard} />;
  if (!data) return null;

  const { totals, category_stats, department_breakdown, faculty_coverage } =
    data;

  if (totals.is_empty) {
    return (
      <div className="space-y-6">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Welcome to Skill Gap &amp; FDP Recommender
          </h2>
          <p className="text-sm text-slate-600">
            Your workspace starts clean with no synthetic records loaded. Import your real institutional dataset or upload a resume/FDP document to begin.
          </p>
        </div>

        <DisclaimerBanner text={data.disclaimer} />

        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center space-y-4">
          <h3 className="text-lg font-semibold text-slate-900">
            No Faculty or FDP Data Imported Yet
          </h3>
          <p className="mx-auto max-w-xl text-sm text-slate-600">
            Choose any input workflow below to build your own real SQLite &amp; ChromaDB dataset, or explicitly load the synthetic sample dataset for demonstration.
          </p>
          <div className="flex flex-wrap justify-center gap-3 pt-2">
            {isAdmin && (
              <button
                type="button"
                onClick={() => onNavigate && onNavigate('import')}
                className="rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700"
              >
                Import CSV / Excel Dataset
              </button>
            )}
            <button
              type="button"
              onClick={() => onNavigate && onNavigate('documents')}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm font-medium text-indigo-700 hover:bg-indigo-100"
            >
              {isAdmin ? 'Upload Resume / FDP Document' : 'Upload Resume / LinkedIn'}
            </button>
            <button
              type="button"
              onClick={() => onNavigate && onNavigate('faculty')}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              {isAdmin ? 'Add Faculty Manually' : 'Create My Faculty Profile'}
            </button>
            {isAdmin && (
              <button
                type="button"
                disabled={loadingDemo}
                onClick={handleLoadDemo}
                className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50"
              >
                {loadingDemo ? 'Loading & Indexing Demo...' : 'Load Sample Demo Data'}
              </button>
            )}
          </div>
          {!isAdmin && !user?.faculty_id && (
            <p className="text-xs text-slate-500">
              Your account is signed in as a Faculty member and not yet linked to a faculty profile. Use your matching email ({user?.email}) when creating your profile.
            </p>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Academic Training &amp; Coverage Dashboard
          </h2>
          <p className="text-sm text-slate-600">
            Overview of faculty profiles, FDP catalogue coverage, and potential training gaps.
          </p>
        </div>
        <button
          type="button"
          onClick={loadDashboard}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Refresh Metrics
        </button>
      </div>

      <DisclaimerBanner text={data.disclaimer} />

      {!isAdmin && !user?.faculty_id && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-5 space-y-3">
          <div>
            <h3 className="text-base font-semibold text-indigo-950">
              Complete Your Faculty Profile to Unlock Skill Gaps &amp; Recommendations
            </h3>
            <p className="mt-1 text-xs text-indigo-900">
              The shared FDP catalogue has {totals.total_fdps} program(s) ready. Upload your resume or create your profile so the AI engine can match FDPs to your subjects and research interests.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => onNavigate && onNavigate('documents')}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              Upload Resume / LinkedIn
            </button>
            <button
              type="button"
              onClick={() => onNavigate && onNavigate('faculty')}
              className="rounded-lg border border-indigo-300 bg-white px-3.5 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-50"
            >
              Create My Faculty Profile
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Total Faculty Members"
          value={totals.total_faculty}
          subtext={`Across ${department_breakdown.length} departments`}
          accent="indigo"
        />
        <KpiCard
          label="Available FDP Programs"
          value={totals.total_fdps}
          subtext={`Spanning ${totals.total_categories} technical categories`}
          accent="sky"
        />
        <KpiCard
          label="FDP Attendance Records"
          value={totals.total_attendance}
          subtext={`Avg. direct coverage: ${totals.average_direct_coverage_percentage}%`}
          accent="emerald"
        />
        <KpiCard
          label="Potential Coverage Gaps"
          value={totals.total_high_priority_gaps}
          subtext="Uncovered directly relevant categories"
          accent="amber"
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <CategoryCoverageChart categoryStats={category_stats} />
        </div>
        <div>
          <DepartmentBreakdownCard
            departments={department_breakdown}
            totalFaculty={totals.total_faculty}
          />
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
        <div className="border-b border-slate-200 px-5 py-4">
          <h3 className="text-base font-semibold text-slate-900">
            Faculty-Wise FDP Coverage Summary
          </h3>
          <p className="text-xs text-slate-500">
            Select any faculty member to inspect transparent skill-gap rules or AI recommendations.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">Faculty</th>
                <th className="px-4 py-3">Department</th>
                <th className="px-4 py-3">Attended FDPs</th>
                <th className="px-4 py-3">Direct Coverage</th>
                <th className="px-4 py-3">Uncovered Direct Categories</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {faculty_coverage.map((row) => (
                <tr key={row.faculty_id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-900">{row.name}</div>
                    <div className="text-xs text-slate-500">
                      {row.faculty_code} · {row.designation}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">
                    {row.department}
                  </td>
                  <td className="px-4 py-3 text-xs font-medium text-slate-800">
                    {row.attendance_count}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <div className="h-2 w-20 overflow-hidden rounded-full bg-slate-200">
                        <div
                          className={`h-full rounded-full ${
                            row.coverage_percentage >= 75
                              ? 'bg-emerald-500'
                              : row.coverage_percentage >= 40
                              ? 'bg-amber-500'
                              : 'bg-rose-500'
                          }`}
                          style={{ width: `${row.coverage_percentage}%` }}
                        />
                      </div>
                      <span className="text-xs font-semibold text-slate-700">
                        {row.coverage_percentage}%
                      </span>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {row.uncovered_direct_categories.length === 0 ? (
                      <span className="inline-block rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                        All direct areas covered
                      </span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {row.uncovered_direct_categories.map((cat) => (
                          <span
                            key={cat}
                            className="inline-block rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 border border-amber-200"
                          >
                            {cat}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          onInspectFaculty(row.faculty_id, 'skill-gaps')
                        }
                        className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Skill Gaps
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          onInspectFaculty(row.faculty_id, 'recommendations')
                        }
                        className="rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700"
                      >
                        Recommend
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
