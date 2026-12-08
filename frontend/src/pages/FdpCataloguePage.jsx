import { useCallback, useEffect, useState } from 'react';
import { ConfirmModal } from '../components/ConfirmModal';
import { FdpFormModal } from '../components/FdpFormModal';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { useAuth } from '../context/AuthContext';
import {
  createFdp,
  deleteFdp,
  fetchCategories,
  fetchEmbeddingsStatus,
  fetchFdps,
  reindexEmbeddings,
  retryFdpVectorSync,
  updateFdp,
} from '../services/api';

export function FdpCataloguePage({ onNavigate, onDatasetChanged }) {
  const { isAdmin } = useAuth();
  const [fdps, setFdps] = useState([]);
  const [categories, setCategories] = useState([]);
  const [vectorStatus, setVectorStatus] = useState(null);
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [formOpen, setFormOpen] = useState(false);
  const [editingFdp, setEditingFdp] = useState(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const [reindexing, setReindexing] = useState(false);
  const [reindexMessage, setReindexMessage] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [fdpRes, catRes, vecRes] = await Promise.all([
        fetchFdps({ search, categoryId: categoryFilter }),
        fetchCategories(),
        fetchEmbeddingsStatus(),
      ]);
      setFdps(fdpRes.fdps || []);
      setCategories(catRes.categories || []);
      setVectorStatus(vecRes);
    } catch (err) {
      setError(err.message || 'Failed to load FDP catalogue.');
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSave = async (payload) => {
    setSaving(true);
    setFormError('');
    try {
      if (editingFdp) {
        await updateFdp(editingFdp.id, payload);
      } else {
        await createFdp(payload);
      }
      setFormOpen(false);
      setEditingFdp(null);
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setFormError(err.message || 'Failed to save FDP program.');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteFdp(deleteTarget.id);
      setDeleteTarget(null);
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Failed to delete FDP.');
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  };

  const handleReindex = async () => {
    setReindexing(true);
    setReindexMessage('');
    try {
      const res = await reindexEmbeddings(false);
      setReindexMessage(
        `Synced with ChromaDB: ${res.indexed_or_updated} indexed/updated, ${res.unchanged_skipped} unchanged, ${res.total_vectors_in_chroma} total vectors.`
      );
      const status = await fetchEmbeddingsStatus();
      setVectorStatus(status);
    } catch (err) {
      setError(err.message || 'Failed to re-index embeddings.');
    } finally {
      setReindexing(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">FDP Catalogue</h2>
          <p className="text-sm text-slate-600">
            Maintain available Faculty Development Programs and synchronize ChromaDB embeddings.
          </p>
        </div>
        {isAdmin && (
          <div className="flex flex-wrap gap-2">
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate('documents')}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Upload FDP Doc / Text
              </button>
            )}
            <button
              type="button"
              disabled={reindexing}
              onClick={handleReindex}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              {reindexing ? 'Indexing...' : 'Sync ChromaDB Embeddings'}
            </button>
            <button
              type="button"
              onClick={() => {
                setEditingFdp(null);
                setFormError('');
                setFormOpen(true);
              }}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              + Add FDP Program
            </button>
          </div>
        )}
      </div>

      {vectorStatus && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
          <div>
            <span className="font-semibold text-slate-800">Vector Index: </span>
            {vectorStatus.vector_database} ({vectorStatus.vector_count}
            {typeof vectorStatus.sql_fdp_count === 'number'
              ? ` / ${vectorStatus.sql_fdp_count} FDPs`
              : ' vectors'}
            ) · Model: <code>{vectorStatus.embedding_model}</code>
            {vectorStatus.is_synced === false && (
              <span className="ml-2 rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                Out of sync ({vectorStatus.missing_count} missing, {vectorStatus.orphan_count} orphan)
              </span>
            )}
          </div>
          {reindexMessage && (
            <span className="font-medium text-emerald-700">
              {reindexMessage}
            </span>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search title, topics, organizer, code..."
          className="min-w-[220px] flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        />
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Skill Categories</option>
          {categories.map((cat) => (
            <option key={cat.id} value={cat.id}>
              {cat.name}
            </option>
          ))}
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadData} />}

      {loading ? (
        <LoadingState message="Loading FDP catalogue..." />
      ) : fdps.length === 0 ? (
        <EmptyState
          title="No FDP programs found"
          description={
            isAdmin
              ? 'Adjust your search filter or add a new FDP program.'
              : 'No matching FDP programs are available in the shared catalogue yet. Please check back once an administrator publishes programs.'
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {fdps.map((fdp) => (
            <article
              key={fdp.id}
              className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-700">
                      {fdp.fdp_code}
                    </span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                      {fdp.mode} · {fdp.duration_hours} hrs
                    </span>
                    {fdp.is_synthetic ? (
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 border border-amber-200">
                        Synthetic Demo
                      </span>
                    ) : (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 border border-slate-200">
                        {(fdp.source_type || 'manual').replace('_', ' ')}
                      </span>
                    )}
                    {fdp.is_expired ? (
                      <span className="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                        Expired
                      </span>
                    ) : (
                      <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                        Upcoming
                      </span>
                    )}
                  </div>
                  <span className="text-xs text-slate-500">
                    {fdp.attendance_count} attended
                  </span>
                </div>

                <h3 className="mt-2.5 text-base font-semibold text-slate-900">
                  {fdp.title}
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  {fdp.organizer} · {fdp.start_date} to {fdp.end_date}
                </p>
                <p className="mt-2.5 text-sm text-slate-600 line-clamp-3">
                  {fdp.description}
                </p>

                <div className="mt-3 flex flex-wrap gap-1.5">
                  {fdp.categories.map((cat) => (
                    <span
                      key={cat.id}
                      className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 border border-emerald-200"
                    >
                      {cat.name}
                    </span>
                  ))}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  <span className="font-medium text-slate-700">Topics: </span>
                  {fdp.topics}
                </p>
                {(fdp.source_name || fdp.registration_url) && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                    {fdp.source_name && <span>Source: {fdp.source_name}</span>}
                    {fdp.registration_url && (
                      <a
                        href={fdp.registration_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-medium text-indigo-600 hover:underline"
                      >
                        Registration Link ↗
                      </a>
                    )}
                  </div>
                )}
                {fdp.vector_sync_status && fdp.vector_sync_status !== 'synced' && (
                  <div className="mt-2 flex items-center justify-between gap-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
                    <span>Vector Sync: {fdp.vector_sync_status}</span>
                    {isAdmin && (
                      <button
                        type="button"
                        onClick={async () => {
                          await retryFdpVectorSync(fdp.id);
                          await loadData();
                        }}
                        className="rounded bg-amber-600 px-2 py-0.5 font-semibold text-white hover:bg-amber-700"
                      >
                        Retry Sync
                      </button>
                    )}
                  </div>
                )}
              </div>

              {isAdmin && (
                <div className="mt-4 flex justify-end gap-2 border-t border-slate-100 pt-3">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingFdp(fdp);
                      setFormError('');
                      setFormOpen(true);
                    }}
                    className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(fdp)}
                    className="rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                  >
                    Delete
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}

      <FdpFormModal
        open={formOpen}
        initialFdp={editingFdp}
        categories={categories}
        busy={saving}
        error={formError}
        onSave={handleSave}
        onClose={() => {
          setFormOpen(false);
          setEditingFdp(null);
        }}
      />

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Delete FDP Program?"
        message={
          deleteTarget
            ? `This will remove "${deleteTarget.title}" (${deleteTarget.fdp_code}), its ChromaDB vector, and associated attendance logs.`
            : ''
        }
        busy={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
