import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  DisclaimerBanner,
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { fetchFaculty, fetchRecommendations } from '../services/api';

export function RecommendationsPage({
  selectedFacultyId,
  onSelectFacultyId,
  onNavigate,
}) {
  const { isAdmin } = useAuth();
  const [facultyList, setFacultyList] = useState([]);
  const [facultyLoaded, setFacultyLoaded] = useState(false);
  const [topK, setTopK] = useState(5);
  const [useLlm, setUseLlm] = useState(true);
  const [includeExpired, setIncludeExpired] = useState(false);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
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
          setResult(null);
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
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const runRecommendations = useCallback(async () => {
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
      const res = await fetchRecommendations(selectedFacultyId, {
        topK,
        useLlm,
        includeExpired,
      });
      setResult(res);
    } catch (err) {
      setError(err.message || 'Failed to generate FDP recommendations.');
    } finally {
      setLoading(false);
    }
  }, [facultyLoaded, facultyList, selectedFacultyId, topK, useLlm, includeExpired]);

  useEffect(() => {
    runRecommendations();
  }, [runRecommendations]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            AI-Powered Grounded FDP Recommendations
          </h2>
          <p className="text-sm text-slate-600">
            Hybrid pipeline: SQLite facts + Python gap analysis + all-MiniLM-L6-v2 + ChromaDB + Groq explanation.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="min-w-[240px] flex-1">
          <label className="block text-xs font-medium text-slate-700">
            Faculty Member
          </label>
          <select
            value={selectedFacultyId || ''}
            onChange={(e) => onSelectFacultyId(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
          >
            {facultyList.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name} ({f.faculty_code})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700">
            Max Results
          </label>
          <select
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
            className="mt-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
          >
            <option value={3}>Top 3</option>
            <option value={5}>Top 5</option>
            <option value={8}>Top 8</option>
          </select>
        </div>

        <label className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700">
          <input
            type="checkbox"
            checked={useLlm}
            onChange={(e) => setUseLlm(e.target.checked)}
            className="rounded border-slate-300 text-indigo-600"
          />
          Use Groq LLM Explanations
        </label>

        <label className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700">
          <input
            type="checkbox"
            checked={includeExpired}
            onChange={(e) => setIncludeExpired(e.target.checked)}
            className="rounded border-slate-300 text-indigo-600"
          />
          Include expired FDPs
        </label>

        <button
          type="button"
          disabled={loading || !selectedFacultyId}
          onClick={runRecommendations}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {loading ? 'Analyzing...' : 'Generate Recommendations'}
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={runRecommendations} />}

      {!loading && facultyList.length === 0 ? (
        <EmptyState
          title={isAdmin ? 'No faculty profiles available yet' : 'Complete your faculty profile first'}
          description={
            isAdmin
              ? 'Add or import your faculty profiles and FDP catalogue first to generate grounded recommendations.'
              : 'Upload your resume/LinkedIn PDF or create your faculty profile to receive personalized FDP recommendations from the shared catalogue.'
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
                  {isAdmin ? 'Add Faculty' : 'Create My Profile'}
                </button>
              </div>
            )
          }
        />
      ) : loading ? (
        <LoadingState message="Embedding profile query, searching ChromaDB, and generating grounded explanations..." />
      ) : result ? (
        <div className="space-y-5">
          <DisclaimerBanner text={result.disclaimer} />

          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-800">
                  Explanation Mode:
                </span>
                <span
                  className={`rounded-full px-2.5 py-0.5 font-semibold ${
                    result.explanation_mode === 'groq_llm_grounded'
                      ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                      : result.explanation_mode === 'none'
                      ? 'bg-slate-100 text-slate-700 border border-slate-200'
                      : 'bg-amber-50 text-amber-800 border border-amber-200'
                  }`}
                >
                  {result.explanation_mode === 'groq_llm_grounded'
                    ? 'Groq Cloud LLM (Validated)'
                    : result.explanation_mode === 'none'
                    ? 'No Matching FDP'
                    : 'Deterministic Python Fallback'}
                </span>
              </div>
              <span className="text-slate-500">{result.llm_status}</span>
            </div>
            <p className="text-slate-600">
              <span className="font-semibold text-slate-700">
                Constructed Retrieval Query:{' '}
              </span>
              {result.retrieval_query}
            </p>
            {result.excluded_expired_count > 0 && !result.include_expired && (
              <p className="text-amber-700">
                {result.excluded_expired_count} expired FDP(s) whose end date has passed were excluded from upcoming recommendations.
              </p>
            )}
            {result.vector_sync_warning && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <span className="font-semibold">Vector Index Notice: </span>
                {result.vector_sync_warning}
              </div>
            )}
          </div>

          {result.recommendations.length === 0 ? (
            <EmptyState
              title="No matching FDP program currently available"
              description={
                result.no_match_message ||
                'No catalogue FDP passed the relevance threshold for this profile.'
              }
            />
          ) : (
            <div className="space-y-4">
              {result.recommendations.map((rec) => (
                <article
                  key={rec.fdp_id}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 text-xs font-bold text-white">
                          #{rec.rank}
                        </span>
                        <span className="rounded bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-700">
                          {rec.fdp_code}
                        </span>
                        <span className="rounded bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                          {rec.primary_category}
                        </span>
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                          {rec.mode} · {rec.duration_hours} hrs
                        </span>
                        {rec.is_expired && (
                          <span className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700">
                            Expired
                          </span>
                        )}
                      </div>
                      <h3 className="mt-2 text-lg font-semibold text-slate-900">
                        {rec.title}
                      </h3>
                      <p className="text-xs text-slate-500">
                        Organizer: {rec.organizer} · Dates: {rec.start_date} to{' '}
                        {rec.end_date}
                      </p>
                    </div>

                    <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-right">
                      <div className="text-[11px] font-medium text-slate-500">
                        Hybrid Match Score
                      </div>
                      <div className="text-lg font-bold text-indigo-700">
                        {Math.round(rec.scores.hybrid_score * 100)}%
                      </div>
                      <div className="text-[11px] text-slate-500">
                        Semantic: {Math.round(rec.scores.semantic_similarity * 100)}% ·
                        Gap: {Math.round(rec.scores.gap_alignment_score * 100)}%
                      </div>
                    </div>
                  </div>

                  <p className="mt-3 text-sm text-slate-600">
                    {rec.description}
                  </p>

                  <div className="mt-4 rounded-lg border border-indigo-100 bg-indigo-50/60 p-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-semibold uppercase tracking-wide text-indigo-900">
                        Why This FDP Was Recommended
                      </p>
                      <span className="text-[11px] font-medium text-indigo-700">
                        Source:{' '}
                        {rec.explanation_source === 'groq'
                          ? 'Groq LLM (SQLite-verified)'
                          : 'Python Rule + Similarity Fallback'}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm leading-relaxed text-slate-800">
                      {rec.why_recommended}
                    </p>
                    {rec.alignment_highlights?.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {rec.alignment_highlights.map((hl, idx) => (
                          <span
                            key={idx}
                            className="rounded-full bg-white px-2.5 py-0.5 text-xs font-medium text-indigo-800 border border-indigo-200"
                          >
                            {hl}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
