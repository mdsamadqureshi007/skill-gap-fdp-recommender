import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  DisclaimerBanner,
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { fetchFaculty, fetchSkillGaps } from '../services/api';

const RELEVANCE_BADGE = {
  directly_relevant: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  partially_relevant: 'bg-amber-50 text-amber-800 border-amber-200',
  unrelated: 'bg-slate-100 text-slate-600 border-slate-200',
};

export function SkillGapPage({
  selectedFacultyId,
  onSelectFacultyId,
  onGoToRecommendations,
  onNavigate,
}) {
  const { isAdmin } = useAuth();
  const [facultyList, setFacultyList] = useState([]);
  const [facultyLoaded, setFacultyLoaded] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    fetchFaculty()
      .then((res) => {
        if (cancelled) return;
        const items = res.faculty || [];
        setFacultyList(items);
        setFacultyLoaded(true);
        if (items.length === 0) {
          setLoading(false);
          setAnalysis(null);
          if (selectedFacultyId !== null) onSelectFacultyId(null);
        } else if (
          !selectedFacultyId ||
          !items.some((f) => f.id === selectedFacultyId)
        ) {
          onSelectFacultyId(items[0].id);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err.message || 'Failed to load faculty list.');
        setFacultyLoaded(true);
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const loadAnalysis = useCallback(async () => {
    if (
      !facultyLoaded ||
      !selectedFacultyId ||
      !facultyList.some((f) => f.id === selectedFacultyId)
    ) {
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await fetchSkillGaps(selectedFacultyId);
      setAnalysis(res);
    } catch (err) {
      setError(err.message || 'Failed to run skill-gap analysis.');
    } finally {
      setLoading(false);
    }
  }, [facultyLoaded, facultyList, selectedFacultyId]);

  useEffect(() => {
    loadAnalysis();
  }, [loadAnalysis]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Transparent Rule-Based Skill Gap Analysis
          </h2>
          <p className="text-sm text-slate-600">
            Deterministic Python taxonomy mapping of subjects taught, research interests, and recorded FDPs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedFacultyId || ''}
            onChange={(e) => onSelectFacultyId(Number(e.target.value))}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
          >
            {facultyList.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name} ({f.faculty_code})
              </option>
            ))}
          </select>
          {selectedFacultyId && (
            <button
              type="button"
              onClick={() => onGoToRecommendations(selectedFacultyId)}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              Get AI FDP Recommendations →
            </button>
          )}
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadAnalysis} />}

      {!loading && facultyList.length === 0 ? (
        <EmptyState
          title={isAdmin ? 'No faculty profiles available yet' : 'Complete your faculty profile first'}
          description={
            isAdmin
              ? 'Import your CSV/Excel faculty dataset, upload a faculty resume, or add a faculty member manually to run skill-gap analysis.'
              : 'Upload your resume/LinkedIn PDF or create your faculty profile so we can analyze your FDP skill-gap coverage.'
          }
          action={
            onNavigate && (
              <div className="flex flex-wrap justify-center gap-2">
                {isAdmin && (
                  <button
                    type="button"
                    onClick={() => onNavigate('import')}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    Import Dataset
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onNavigate('documents')}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Upload Resume / LinkedIn
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('faculty')}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  {isAdmin ? 'Add Faculty Manually' : 'Create My Profile'}
                </button>
              </div>
            )
          }
        />
      ) : loading ? (
        <LoadingState message="Running Python rule-based coverage analysis..." />
      ) : analysis ? (
        <>
          <DisclaimerBanner text={analysis.disclaimer} />

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Direct Coverage Score</p>
              <p className="mt-1 text-2xl font-bold text-indigo-700">
                {analysis.summary.coverage_percentage}%
              </p>
              <p className="text-xs text-slate-500">
                {analysis.summary.directly_relevant_covered} of{' '}
                {analysis.summary.directly_relevant_total} direct categories
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Covered Categories</p>
              <p className="mt-1 text-2xl font-bold text-emerald-700">
                {analysis.summary.covered_category_count}
              </p>
              <p className="text-xs text-slate-500">
                Via {analysis.faculty.attendance_count} recorded FDP(s)
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">High-Priority Coverage Gaps</p>
              <p className="mt-1 text-2xl font-bold text-amber-700">
                {analysis.summary.directly_relevant_gap_count}
              </p>
              <p className="text-xs text-slate-500">
                Directly relevant, 0 FDPs logged
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Domain-Adjacent Opportunities</p>
              <p className="mt-1 text-2xl font-bold text-slate-800">
                {analysis.summary.partially_relevant_gap_count}
              </p>
              <p className="text-xs text-slate-500">
                {analysis.summary.unrelated_category_count} unrelated categories excluded
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h3 className="text-base font-semibold text-slate-900">
              {analysis.faculty.name} — Profile Basis
            </h3>
            <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2 text-xs">
              <div>
                <p className="font-semibold text-slate-700">Subjects Taught</p>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {analysis.faculty.subjects.map((s) => (
                    <span
                      key={s}
                      className="rounded-full bg-indigo-50 px-2.5 py-1 font-medium text-indigo-700"
                    >
                      {s}
                    </span>
                  ))}
                </div>
              </div>
              <div>
                <p className="font-semibold text-slate-700">Research Interests</p>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {analysis.faculty.research_interests.map((r) => (
                    <span
                      key={r}
                      className="rounded-full bg-teal-50 px-2.5 py-1 font-medium text-teal-700"
                    >
                      {r}
                    </span>
                  ))}
                </div>
              </div>
            </div>

            {analysis.subject_research_divergence.length > 0 && (
              <div className="mt-4 rounded-lg border border-purple-200 bg-purple-50 p-3 text-xs text-purple-900">
                <p className="font-semibold">
                  Subject–Research Divergence Detected
                </p>
                <ul className="mt-1 list-disc pl-5 space-y-0.5">
                  {analysis.subject_research_divergence.map((d) => (
                    <li key={d.category_id}>
                      <strong>{d.category_name}:</strong> {d.note}{' '}
                      ({d.is_covered_by_fdp ? 'FDP covered' : 'Uncovered in FDP history'})
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 className="text-base font-semibold text-slate-900">
                Complete Taxonomy Coverage Breakdown (10 Categories)
              </h3>
              <p className="text-xs text-slate-500">
                Every category is classified as Directly Relevant, Partially Relevant, or Unrelated with explicit rule explanations.
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Category</th>
                    <th className="px-4 py-3">Relevance</th>
                    <th className="px-4 py-3">Coverage Status</th>
                    <th className="px-4 py-3">Transparent Rule Explanation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {analysis.category_breakdown.map((cat) => (
                    <tr key={cat.category_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900">
                          {cat.name}
                        </div>
                        <div className="text-xs text-slate-500">
                          Domain: {cat.parent_domain}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-block rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                            RELEVANCE_BADGE[cat.relevance]
                          }`}
                        >
                          {cat.relevance.replace('_', ' ')}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        {cat.coverage_status === 'covered' ? (
                          <span className="inline-block rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                            Covered ({cat.attended_fdps.length} FDP)
                          </span>
                        ) : cat.coverage_status === 'potential_gap_high' ? (
                          <span className="inline-block rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
                            Potential Gap (High)
                          </span>
                        ) : cat.coverage_status === 'potential_gap_moderate' ? (
                          <span className="inline-block rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                            Exploratory Opportunity
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">
                            Not Applicable
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {cat.explanation}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
