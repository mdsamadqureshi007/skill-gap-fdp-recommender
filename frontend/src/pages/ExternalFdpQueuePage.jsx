import { useCallback, useEffect, useState } from 'react';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import {
  approveStagedFdp,
  collectFromAdminUrl,
  collectFromExternalSource,
  createExternalSource,
  fetchCategories,
  fetchExternalPresets,
  fetchExternalSources,
  fetchStagedFdps,
  rejectStagedFdp,
  retryStagedExtraction,
  retryStagedVectorSync,
  stageExternalUpload,
  updateExternalSource,
  updateStagedFdp,
} from '../services/api';

export function ExternalFdpQueuePage({ onDatasetChanged }) {
  const [presets, setPresets] = useState([]);
  const [sources, setSources] = useState([]);
  const [stagedItems, setStagedItems] = useState([]);
  const [categories, setCategories] = useState([]);

  const [reviewFilter, setReviewFilter] = useState('pending_review');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Add Source Form
  const [newSource, setNewSource] = useState({
    name: '',
    source_kind: 'public_webpage',
    base_url: '',
    feed_url: '',
    auto_extract_permitted: false,
    permission_note: '',
  });

  // Quick URL Collect Form
  const [quickUrl, setQuickUrl] = useState('');
  const [quickSourceName, setQuickSourceName] = useState('Administrator Public URL');
  const [quickPermitted, setQuickPermitted] = useState(false);

  // Brochure / CSV Upload Form
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadSourceName, setUploadSourceName] = useState('AICTE ATAL / Official Brochure');
  const [uploadRegUrl, setUploadRegUrl] = useState('');

  // Inline Edit Drawer State
  const [editingId, setEditingId] = useState(null);
  const [editDraft, setEditDraft] = useState({});

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [presetRes, srcRes, stgRes, catRes] = await Promise.all([
        fetchExternalPresets(),
        fetchExternalSources(),
        fetchStagedFdps({ reviewStatus: reviewFilter }),
        fetchCategories(),
      ]);
      setPresets(presetRes.presets || []);
      setSources(srcRes.sources || []);
      setStagedItems(stgRes.items || []);
      setCategories(catRes.categories || []);
    } catch (err) {
      setError(err.message || 'Failed to load external FDP queue.');
    } finally {
      setLoading(false);
    }
  }, [reviewFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleAddSource = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await createExternalSource(newSource);
      setNewSource({
        name: '',
        source_kind: 'public_webpage',
        base_url: '',
        feed_url: '',
        auto_extract_permitted: false,
        permission_note: '',
      });
      setNotice('External FDP source added.');
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to add external source.');
    } finally {
      setBusy(false);
    }
  };

  const handleAddPreset = async (preset) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await createExternalSource({
        ...preset,
        is_enabled: true,
      });
      setNotice(`Added source preset: ${preset.name}.`);
      await loadAll();
    } catch (err) {
      setError(err.message || 'Could not add preset source.');
    } finally {
      setBusy(false);
    }
  };

  const handleToggleSourceFlag = async (src, field) => {
    setBusy(true);
    setError('');
    try {
      await updateExternalSource(src.id, { [field]: !src[field] });
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to update source settings.');
    } finally {
      setBusy(false);
    }
  };

  const handleCollectSource = async (src) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await collectFromExternalSource(src.id);
      if (res.failed) {
        setError(`Source extraction failed: ${res.error}`);
      } else {
        setNotice(
          `Extracted ${res.staged.length} candidate(s) from ${src.name} into review queue.`
        );
      }
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to collect from external source.');
    } finally {
      setBusy(false);
    }
  };

  const handleQuickUrlCollect = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await collectFromAdminUrl({
        url: quickUrl,
        source_name: quickSourceName,
        auto_extract_permitted: quickPermitted,
      });
      if (res.failed) {
        setError(`URL extraction failed: ${res.error}`);
      } else {
        setNotice(`Staged ${res.staged.length} candidate(s) for admin review.`);
        setQuickUrl('');
      }
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to collect from URL.');
    } finally {
      setBusy(false);
    }
  };

  const handleFileStage = async (e) => {
    e.preventDefault();
    if (!uploadFile) {
      setError('Select a PDF, DOCX, TXT, CSV, or XLSX file to stage.');
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await stageExternalUpload({
        file: uploadFile,
        sourceName: uploadSourceName,
        registrationUrl: uploadRegUrl,
      });
      setNotice(`Staged ${res.count} candidate FDP(s) into review queue.`);
      setUploadFile(null);
      setUploadRegUrl('');
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to stage uploaded brochure or CSV.');
    } finally {
      setBusy(false);
    }
  };

  const openEditor = (item) => {
    setEditingId(item.id);
    setEditDraft({
      title: item.title || '',
      organizer: item.organizer || '',
      description: item.description || '',
      topics: item.topics || '',
      primary_category_id: item.primary_category_id || (categories[0]?.id ?? ''),
      start_date: item.start_date || '',
      end_date: item.end_date || '',
      duration_hours: item.duration_hours || '',
      mode: item.mode || 'Online',
      registration_url: item.registration_url || '',
      original_source_url: item.original_source_url || '',
    });
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await updateStagedFdp(editingId, {
        ...editDraft,
        primary_category_id: editDraft.primary_category_id
          ? Number(editDraft.primary_category_id)
          : null,
        duration_hours: editDraft.duration_hours
          ? Number(editDraft.duration_hours)
          : null,
      });
      setEditingId(null);
      setNotice('Staged FDP updated cleanly.');
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to save edits.');
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async (item) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await approveStagedFdp(item.id);
      if (res.vector_sync === 'failed') {
        setNotice(
          `Approved FDP '${res.fdp.title}' saved to SQLite, but ChromaDB vector sync failed. Use Retry Vector Sync once resolved.`
        );
      } else {
        setNotice(
          `Approved FDP '${res.fdp.title}' (${res.fdp.fdp_code}) published and indexed into ChromaDB.`
        );
      }
      await loadAll();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Approval failed — fill missing required fields first.');
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async (item) => {
    setBusy(true);
    setError('');
    try {
      await rejectStagedFdp(item.id);
      setNotice(`Rejected staged FDP #${item.id}. It will never enter the catalogue or ChromaDB.`);
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to reject staged FDP.');
    } finally {
      setBusy(false);
    }
  };

  const handleRetryExtraction = async (item) => {
    setBusy(true);
    setError('');
    try {
      const res = await retryStagedExtraction(item.id);
      if (res.item.extraction_status === 'failed') {
        setError(`Retry failed: ${res.item.extraction_error}`);
      } else {
        setNotice(`Extraction retry succeeded for item #${item.id}.`);
      }
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to retry extraction.');
    } finally {
      setBusy(false);
    }
  };

  const handleRetrySync = async (item) => {
    setBusy(true);
    setError('');
    try {
      const res = await retryStagedVectorSync(item.id);
      if (res.vector_sync === 'synced') {
        setNotice(`Vector synchronized cleanly for '${res.fdp.title}'.`);
      } else {
        setError(`Vector sync retry failed: ${res.fdp.vector_sync_error || 'Check logs.'}`);
      }
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to retry vector sync.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          External FDP Collection &amp; Admin Review Queue
        </h2>
        <p className="text-sm text-slate-600">
          Manage curated FDP portals, stage candidate announcements or uploaded brochures/CSVs, detect duplicates, and approve verified FDPs into the catalogue and ChromaDB.
        </p>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadAll} />}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
          {notice}
        </div>
      )}

      {/* Source Management & Ingestion Controls */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Configured Sources + Presets */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-slate-900">
              1. External FDP Sources
            </h3>
            <span className="text-xs text-slate-500">{sources.length} configured</span>
          </div>

          {presets.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Quick-Add Institutional Presets
              </p>
              <div className="flex flex-wrap gap-1.5">
                {presets.map((p) => (
                  <button
                    key={p.name}
                    type="button"
                    disabled={busy || sources.some((s) => s.name === p.name)}
                    onClick={() => handleAddPreset(p)}
                    className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
                  >
                    + {p.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          <form onSubmit={handleAddSource} className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              type="text"
              required
              value={newSource.name}
              onChange={(e) => setNewSource({ ...newSource, name: e.target.value })}
              placeholder="Source Name (e.g. IIT FDP Cell)"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <select
              value={newSource.source_kind}
              onChange={(e) => setNewSource({ ...newSource, source_kind: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            >
              <option value="public_webpage">Permitted Public Webpage</option>
              <option value="official_api">Official JSON API</option>
              <option value="rss_feed">RSS / Atom Feed</option>
              <option value="manual_upload">Manual Brochure / CSV Upload</option>
              <option value="admin_url">Admin Public URL</option>
            </select>
            <input
              type="url"
              value={newSource.base_url}
              onChange={(e) => setNewSource({ ...newSource, base_url: e.target.value })}
              placeholder="Base / Feed HTTPS URL (optional)"
              className="sm:col-span-2 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <label className="sm:col-span-2 flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={newSource.auto_extract_permitted}
                onChange={(e) =>
                  setNewSource({ ...newSource, auto_extract_permitted: e.target.checked })
                }
              />
              Administrator confirms site terms explicitly permit automated extraction
            </label>
            <button
              type="submit"
              disabled={busy}
              className="sm:col-span-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              Add External Source
            </button>
          </form>

          {sources.length > 0 && (
            <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
              {sources.map((src) => (
                <div
                  key={src.id}
                  className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{src.name}</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded bg-white px-2 py-0.5 text-[10px] border border-slate-200">
                        {src.source_kind}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleToggleSourceFlag(src, 'is_enabled')}
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                          src.is_enabled
                            ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                            : 'bg-slate-200 text-slate-700'
                        }`}
                      >
                        {src.is_enabled ? 'Enabled' : 'Disabled'}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          handleToggleSourceFlag(src, 'auto_extract_permitted')
                        }
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                          src.auto_extract_permitted
                            ? 'bg-sky-50 text-sky-700 border border-sky-200'
                            : 'bg-amber-50 text-amber-800 border border-amber-200'
                        }`}
                      >
                        {src.auto_extract_permitted ? 'Permitted' : 'Manual Only'}
                      </button>
                    </div>
                  </div>
                  {src.permission_note && (
                    <p className="text-[11px] text-slate-600">{src.permission_note}</p>
                  )}
                  {src.last_error && (
                    <p className="text-[11px] text-rose-700">Last error: {src.last_error}</p>
                  )}
                  {(src.base_url || src.feed_url) && (
                    <div className="flex items-center justify-between gap-2 pt-1">
                      <span className="truncate text-[11px] text-slate-500">
                        {src.feed_url || src.base_url}
                      </span>
                      <button
                        type="button"
                        disabled={busy || !src.is_enabled}
                        onClick={() => handleCollectSource(src)}
                        className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-40"
                      >
                        Collect to Staging
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Direct URL + Brochure / CSV Upload into Staging */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-5">
          <form onSubmit={handleFileStage} className="space-y-3">
            <h3 className="text-base font-semibold text-slate-900">
              2. Upload Brochure PDF / Schedule CSV into Staging
            </h3>
            <p className="text-xs text-slate-600">
              Recommended for AICTE ATAL, NPTEL, and UGC HRDC portals: downloaded PDFs, DOCX, TXT, CSV, or XLSX files are staged for admin verification first.
            </p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={uploadSourceName}
                onChange={(e) => setUploadSourceName(e.target.value)}
                placeholder="Source Name (e.g. AICTE ATAL)"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
              <input
                type="url"
                value={uploadRegUrl}
                onChange={(e) => setUploadRegUrl(e.target.value)}
                placeholder="Registration URL (optional)"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
            </div>
            <input
              type="file"
              accept=".pdf,.docx,.txt,.csv,.xlsx"
              onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
              className="text-xs text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:font-semibold"
            />
            <button
              type="submit"
              disabled={busy}
              className="block rounded-lg bg-slate-800 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
            >
              Stage Uploaded File for Review
            </button>
          </form>

          <hr className="border-slate-200" />

          <form onSubmit={handleQuickUrlCollect} className="space-y-2.5">
            <h3 className="text-sm font-semibold text-slate-900">
              Submit Permitted Public FDP URL
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="url"
                required
                value={quickUrl}
                onChange={(e) => setQuickUrl(e.target.value)}
                placeholder="https://university.edu/fdp-announcement"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
              <input
                type="text"
                value={quickSourceName}
                onChange={(e) => setQuickSourceName(e.target.value)}
                placeholder="Source Label"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={quickPermitted}
                onChange={(e) => setQuickPermitted(e.target.checked)}
              />
              Confirm public webpage permits extraction (SSRF &amp; robots.txt enforced)
            </label>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              Fetch &amp; Stage Public URL
            </button>
          </form>
        </section>
      </div>

      {/* Inline Staging Edit Modal / Panel */}
      {editingId && (
        <form
          onSubmit={handleSaveEdit}
          className="rounded-xl border border-indigo-200 bg-white p-5 shadow-md space-y-3"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-slate-900">
              Edit Staged FDP #{editingId} Before Approval
            </h3>
            <button
              type="button"
              onClick={() => setEditingId(null)}
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              Close
            </button>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
            <input
              type="text"
              value={editDraft.title}
              onChange={(e) => setEditDraft({ ...editDraft, title: e.target.value })}
              placeholder="FDP Title *"
              className="sm:col-span-2 rounded-lg border border-slate-300 px-3 py-2"
            />
            <input
              type="text"
              value={editDraft.organizer}
              onChange={(e) => setEditDraft({ ...editDraft, organizer: e.target.value })}
              placeholder="Organizer *"
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
            <select
              value={editDraft.primary_category_id}
              onChange={(e) =>
                setEditDraft({ ...editDraft, primary_category_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2"
            >
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <input
              type="date"
              value={editDraft.start_date}
              onChange={(e) => setEditDraft({ ...editDraft, start_date: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
            <input
              type="date"
              value={editDraft.end_date}
              onChange={(e) => setEditDraft({ ...editDraft, end_date: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
            <input
              type="number"
              min="1"
              value={editDraft.duration_hours}
              onChange={(e) =>
                setEditDraft({ ...editDraft, duration_hours: e.target.value })
              }
              placeholder="Duration Hours *"
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
            <select
              value={editDraft.mode}
              onChange={(e) => setEditDraft({ ...editDraft, mode: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2"
            >
              <option value="Online">Online</option>
              <option value="Offline">Offline</option>
              <option value="Hybrid">Hybrid</option>
            </select>
            <input
              type="text"
              value={editDraft.topics}
              onChange={(e) => setEditDraft({ ...editDraft, topics: e.target.value })}
              placeholder="Topics covered *"
              className="sm:col-span-2 rounded-lg border border-slate-300 px-3 py-2"
            />
            <textarea
              rows={2}
              value={editDraft.description}
              onChange={(e) =>
                setEditDraft({ ...editDraft, description: e.target.value })
              }
              placeholder="Description *"
              className="sm:col-span-2 rounded-lg border border-slate-300 px-3 py-2"
            />
            <input
              type="url"
              value={editDraft.registration_url}
              onChange={(e) =>
                setEditDraft({ ...editDraft, registration_url: e.target.value })
              }
              placeholder="Registration URL (https://...)"
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
            <input
              type="url"
              value={editDraft.original_source_url}
              onChange={(e) =>
                setEditDraft({ ...editDraft, original_source_url: e.target.value })
              }
              placeholder="Original Source URL (https://...)"
              className="rounded-lg border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditingId(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              Save Staged Changes
            </button>
          </div>
        </form>
      )}

      {/* Staging Review Queue */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold text-slate-900">
            3. Staging &amp; Approval Queue
          </h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {[
              { id: 'pending_review', label: 'Pending Review' },
              { id: 'approved', label: 'Approved' },
              { id: 'rejected', label: 'Rejected' },
              { id: '', label: 'All Items' },
            ].map((tab) => (
              <button
                key={tab.label}
                type="button"
                onClick={() => setReviewFilter(tab.id)}
                className={`rounded-lg px-3 py-1.5 font-medium ${
                  reviewFilter === tab.id
                    ? 'bg-indigo-600 text-white'
                    : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <LoadingState message="Loading staging queue..." />
        ) : stagedItems.length === 0 ? (
          <EmptyState
            title="No staged external FDP items in this view"
            description="Collect from a permitted external source or upload a brochure/CSV above."
          />
        ) : (
          <div className="space-y-3">
            {stagedItems.map((item) => (
              <article
                key={item.id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-2.5"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                        #{item.id} · {item.source_name}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                          item.extraction_status === 'successful'
                            ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                            : item.extraction_status === 'failed'
                            ? 'bg-rose-50 text-rose-700 border border-rose-200'
                            : 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        Extraction: {item.extraction_status}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                          item.review_status === 'approved'
                            ? 'bg-emerald-100 text-emerald-800'
                            : item.review_status === 'rejected'
                            ? 'bg-rose-100 text-rose-800'
                            : 'bg-amber-50 text-amber-800 border border-amber-200'
                        }`}
                      >
                        Review: {item.review_status}
                      </span>
                      {item.is_expired && (
                        <span className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                          Expired
                        </span>
                      )}
                      {item.vector_sync_status === 'failed' && (
                        <span className="rounded border border-amber-300 bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                          Vector Sync Failed
                        </span>
                      )}
                    </div>
                    <h4 className="mt-1.5 text-sm font-semibold text-slate-900">
                      {item.title || '(Untitled External FDP)'}
                    </h4>
                    <p className="text-xs text-slate-600">
                      Organizer: {item.organizer || 'Missing'} · Dates:{' '}
                      {item.start_date || '?'} to {item.end_date || '?'} · Hours:{' '}
                      {item.duration_hours || '?'} · Mode: {item.mode || 'Unset'}
                    </p>
                  </div>
                  <div className="text-right text-[11px] text-slate-500">
                    <div>Extracted: {item.extracted_at}</div>
                    <div>Last Verified: {item.last_verified_at || '—'}</div>
                  </div>
                </div>

                {item.description && (
                  <p className="text-xs text-slate-700">{item.description}</p>
                )}

                {item.extraction_error && (
                  <div className="rounded border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-800">
                    Extraction Error: {item.extraction_error}
                  </div>
                )}

                {item.duplicate_status !== 'none' && (
                  <div className="rounded border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs text-amber-900">
                    <strong>Duplicate Warning:</strong> {item.duplicate_reason}
                  </div>
                )}

                {item.missing_required_fields?.length > 0 && item.review_status === 'pending_review' && (
                  <p className="text-xs text-amber-700">
                    Missing required fields (edit before approving):{' '}
                    {item.missing_required_fields.join(', ')}
                  </p>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
                  <div className="flex flex-wrap gap-3 text-slate-600">
                    {item.original_source_url && (
                      <a
                        href={item.original_source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-indigo-600 hover:underline"
                      >
                        Source URL ↗
                      </a>
                    )}
                    {item.registration_url && (
                      <a
                        href={item.registration_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-emerald-700 hover:underline"
                      >
                        Registration URL ↗
                      </a>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {item.extraction_status === 'failed' && item.review_status !== 'approved' && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleRetryExtraction(item)}
                        className="rounded border border-amber-300 bg-white px-2.5 py-1 font-medium text-amber-800 hover:bg-amber-50"
                      >
                        Retry Extraction
                      </button>
                    )}
                    {item.review_status === 'pending_review' && (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => openEditor(item)}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          disabled={busy || item.missing_required_fields?.length > 0 || item.extraction_status === 'failed'}
                          onClick={() => handleApprove(item)}
                          className="rounded bg-emerald-600 px-3 py-1 font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                        >
                          Approve &amp; Index
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleReject(item)}
                          className="rounded border border-rose-200 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
                        >
                          Reject
                        </button>
                      </>
                    )}
                    {item.review_status === 'approved' && item.vector_sync_status !== 'synced' && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleRetrySync(item)}
                        className="rounded bg-amber-600 px-3 py-1 font-semibold text-white hover:bg-amber-700"
                      >
                        Retry Vector Sync
                      </button>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
