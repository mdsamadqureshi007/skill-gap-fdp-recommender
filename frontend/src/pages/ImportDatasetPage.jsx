import { useCallback, useEffect, useState } from 'react';
import { ConfirmModal } from '../components/ConfirmModal';
import { ErrorBanner, LoadingState } from '../components/StatusBanner';
import {
  clearDemoDataset,
  downloadCsvFile,
  fetchImportHistory,
  getExportCsvUrl,
  getImportErrorCsvUrl,
  getTemplateCsvUrl,
  importDataset,
  loadDemoDataset,
  previewDataset,
} from '../services/api';

const DATASET_OPTIONS = [
  {
    id: 'faculty',
    label: 'Faculty Profiles',
    desc: 'Faculty code, name, department, designation, subjects, research interests, qualifications',
  },
  {
    id: 'fdps',
    label: 'FDP Catalogue',
    desc: 'FDP code, title, description, primary category, organizer, dates, duration, topics',
  },
  {
    id: 'attendance',
    label: 'FDP Attendance Records',
    desc: 'Faculty code, FDP code, attended date, status, certificate reference',
  },
];

export function ImportDatasetPage({ onDatasetChanged }) {
  const [datasetType, setDatasetType] = useState('faculty');
  const [selectedFile, setSelectedFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [mapping, setMapping] = useState({});
  const [validationResult, setValidationResult] = useState(null);
  const [importResult, setImportResult] = useState(null);

  const [history, setHistory] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [exportMode, setExportMode] = useState('spreadsheet_safe');

  const [demoModal, setDemoModal] = useState(null); // 'load' | 'clear' | null
  const [demoMessage, setDemoMessage] = useState('');

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const res = await fetchImportHistory();
      setHistory(res.history || []);
    } catch (err) {
      setError(err.message || 'Failed to load import history.');
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handlePreview = async (e) => {
    e.preventDefault();
    if (!selectedFile) {
      setError('Please select a .csv or .xlsx file first.');
      return;
    }
    setBusy(true);
    setError('');
    setValidationResult(null);
    setImportResult(null);
    try {
      const res = await previewDataset({ file: selectedFile, datasetType });
      setPreview(res);
      setMapping(res.suggested_mapping || {});
    } catch (err) {
      setPreview(null);
      setError(err.message || 'Failed to parse uploaded spreadsheet.');
    } finally {
      setBusy(false);
    }
  };

  const handleDryRunValidate = async () => {
    if (!preview) return;
    setBusy(true);
    setError('');
    setImportResult(null);
    try {
      const res = await importDataset({
        datasetType: preview.dataset_type,
        rows: preview.rows,
        columnMapping: mapping,
        filename: preview.filename,
        fileFormat: preview.file_format,
        dryRun: true,
      });
      setValidationResult(res);
    } catch (err) {
      setError(err.message || 'Validation failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmImport = async () => {
    if (!preview) return;
    setBusy(true);
    setError('');
    try {
      const res = await importDataset({
        datasetType: preview.dataset_type,
        rows: preview.rows,
        columnMapping: mapping,
        filename: preview.filename,
        fileFormat: preview.file_format,
        dryRun: false,
      });
      setImportResult(res);
      setValidationResult(null);
      await loadHistory();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Import failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleDemoAction = async () => {
    setBusy(true);
    setError('');
    setDemoMessage('');
    try {
      if (demoModal === 'load') {
        const res = await loadDemoDataset();
        const vecStatus = res?.vector_sync?.status;
        if (vecStatus === 'deferred') {
          setDemoMessage(
            `Saved synthetic demo records (${res.counts.faculty} faculty, ${res.counts.fdps} FDPs, ${res.counts.attendance} attendance), but ChromaDB vector indexing was deferred. Retry Load Demo Data or Reindex to finish vector sync.`
          );
        } else {
          setDemoMessage(
            `Loaded & indexed synthetic demo dataset (${res.counts.faculty} faculty, ${res.counts.fdps} FDPs, ${res.counts.attendance} attendance records).`
          );
        }
      } else if (demoModal === 'clear') {
        const res = await clearDemoDataset();
        setDemoMessage(
          `Removed ${res.removed_synthetic_faculty} synthetic faculty and ${res.removed_synthetic_fdps} synthetic FDPs (SQLite backup created first; ${res.remaining_real_faculty} real faculty preserved).`
        );
      }
      setDemoModal(null);
      await loadHistory();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Demo dataset action failed.');
      setDemoModal(null);
    } finally {
      setBusy(false);
    }
  };

  const allTargetFields = preview
    ? [...preview.field_specs.required, ...preview.field_specs.optional]
    : [];
  const unmappedRequiredFields = preview
    ? preview.field_specs.required.filter((f) => !mapping[f])
    : [];

  const handleCsvDownload = async (path, fallbackFilename) => {
    setError('');
    try {
      await downloadCsvFile(path, fallbackFilename);
    } catch (err) {
      setError(err.message || 'Failed to download CSV file.');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          Dataset Import, Export &amp; Demo Mode
        </h2>
        <p className="text-sm text-slate-600">
          Import your real CSV/Excel faculty, FDP catalogue, or attendance spreadsheets with column mapping and duplicate checks.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}

      {demoMessage && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
          {demoMessage}
        </div>
      )}

      {/* Step 1: Upload & Preview */}
      <form
        onSubmit={handlePreview}
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-slate-900">
            1. Upload CSV or Excel (.xlsx) Spreadsheet
          </h3>
          <button
            type="button"
            onClick={() =>
              handleCsvDownload(
                getTemplateCsvUrl(datasetType),
                `${datasetType}_template.csv`
              )
            }
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            Download {datasetType.toUpperCase()} CSV Template
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {DATASET_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => {
                setDatasetType(opt.id);
                setPreview(null);
                setValidationResult(null);
                setImportResult(null);
              }}
              className={`rounded-xl border p-3.5 text-left transition ${
                datasetType === opt.id
                  ? 'border-indigo-600 bg-indigo-50/70'
                  : 'border-slate-200 bg-slate-50 hover:bg-white'
              }`}
            >
              <div className="text-sm font-semibold text-slate-900">
                {opt.label}
              </div>
              <p className="mt-1 text-xs text-slate-600">{opt.desc}</p>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <input
            type="file"
            accept=".csv,.xlsx"
            onChange={(e) => {
              setSelectedFile(e.target.files?.[0] || null);
              setPreview(null);
              setValidationResult(null);
              setImportResult(null);
            }}
            className="text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-slate-700 hover:file:bg-slate-200"
          />
          <button
            type="submit"
            disabled={busy || !selectedFile}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {busy ? 'Parsing...' : 'Preview & Map Columns'}
          </button>
        </div>
      </form>

      {/* Step 2: Column Mapping & Preview */}
      {preview && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold text-slate-900">
                2. Map Columns &amp; Preview ({preview.filename})
              </h3>
              <p className="text-xs text-slate-500">
                Detected {preview.total_rows} row(s) and {preview.columns.length}{' '}
                columns. Fields marked * are required.
              </p>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={handleDryRunValidate}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Validate Rows (Dry Run)
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={handleConfirmImport}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                Confirm &amp; Import to SQLite
              </button>
            </div>
          </div>

          {unmappedRequiredFields.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <span className="font-semibold">Unmapped required field(s): </span>
              {unmappedRequiredFields.join(', ')}. Map them below before importing (or ensure your CSV includes matching columns).
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {allTargetFields.map((field) => {
              const isRequired = preview.field_specs.required.includes(field);
              const isUnmappedReq = isRequired && !mapping[field];
              const handleCsvDownload = async (path, fallbackFilename) => {
    setError('');
    try {
      await downloadCsvFile(path, fallbackFilename);
    } catch (err) {
      setError(err.message || 'Failed to download CSV file.');
    }
  };

  return (
                <div
                  key={field}
                  className={`rounded-lg border p-2.5 ${
                    isUnmappedReq
                      ? 'border-amber-300 bg-amber-50/40'
                      : 'border-slate-200'
                  }`}
                >
                  <label className="block text-xs font-semibold text-slate-700">
                    {field} {isRequired && <span className="text-rose-600">*</span>}
                  </label>
                  <select
                    value={mapping[field] || ''}
                    onChange={(e) =>
                      setMapping({ ...mapping, [field]: e.target.value })
                    }
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  >
                    <option value="">-- Not Mapped --</option>
                    {preview.columns.map((col) => (
                      <option key={col} value={col}>
                        {col}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </div>

          {validationResult && (
            <div className="rounded-lg border border-sky-200 bg-sky-50 p-4 text-xs text-sky-900 space-y-2">
              <p className="font-semibold">
                Validation Preview: {validationResult.valid_count} valid ·{' '}
                {validationResult.skipped_duplicates} duplicate(s) ·{' '}
                {validationResult.failed_count} error(s) out of{' '}
                {validationResult.total_rows} rows.
              </p>
              {validationResult.errors.length > 0 && (
                <ul className="list-disc pl-5 space-y-0.5 text-rose-800">
                  {validationResult.errors.slice(0, 8).map((err, i) => (
                    <li key={i}>
                      Row {err.row} ({err.type}): {err.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {preview.preview_rows.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold text-slate-700">
                  <tr>
                    {preview.columns.map((col) => (
                      <th key={col} className="px-3 py-2">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {preview.preview_rows.map((r, i) => (
                    <tr key={i}>
                      {preview.columns.map((col) => (
                        <td key={col} className="px-3 py-2 text-slate-600">
                          {r[col] || '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {importResult && (
        <div
          className={`rounded-xl border p-4 text-sm space-y-2 ${
            importResult.failed_count > 0 && importResult.imported_count === 0
              ? 'border-rose-200 bg-rose-50 text-rose-900'
              : importResult.failed_count > 0
              ? 'border-amber-200 bg-amber-50 text-amber-900'
              : 'border-emerald-200 bg-emerald-50 text-emerald-900'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold">
              Import Finished: {importResult.imported_count} imported ·{' '}
              {importResult.skipped_duplicates} duplicates skipped ·{' '}
              {importResult.failed_count} failed
            </p>
            {importResult.import_id && importResult.errors.length > 0 && (
              <button
                type="button"
                onClick={() =>
                  handleCsvDownload(
                    getImportErrorCsvUrl(importResult.import_id),
                    `import_errors_${importResult.import_id}.csv`
                  )
                }
                className="rounded-md bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 border border-rose-200 hover:bg-rose-50"
              >
                Download Error Report (CSV)
              </button>
            )}
          </div>
          {importResult.errors?.length > 0 && (
            <ul className="list-disc pl-5 text-xs space-y-0.5">
              {importResult.errors.slice(0, 8).map((err, i) => (
                <li key={i}>
                  Row {err.row} ({err.type}): {err.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Export & Explicit Demo Mode */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
          <h3 className="text-base font-semibold text-slate-900">
            Export Existing Records (CSV)
          </h3>
          <p className="text-xs text-slate-600">
            Download your current SQLite records anytime for spreadsheet viewing or exact lossless backup/re-import.
          </p>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <label className="flex items-center gap-1.5 font-medium text-slate-700">
              <input
                type="radio"
                name="csvExportMode"
                value="spreadsheet_safe"
                checked={exportMode === 'spreadsheet_safe'}
                onChange={() => setExportMode('spreadsheet_safe')}
              />
              Spreadsheet-Safe (Excel)
            </label>
            <label className="flex items-center gap-1.5 font-medium text-slate-700">
              <input
                type="radio"
                name="csvExportMode"
                value="raw_roundtrip"
                checked={exportMode === 'raw_roundtrip'}
                onChange={() => setExportMode('raw_roundtrip')}
              />
              Exact Round-Trip (Re-Import)
            </label>
          </div>
          <p className="text-[11px] text-slate-500">
            {exportMode === 'spreadsheet_safe'
              ? 'Formula triggers (=, +, non-numeric -, @, tab) are apostrophe-guarded for Excel safety while preserving negative numbers.'
              : 'Exact verbatim strings are exported without adding apostrophes so re-importing preserves leading punctuation losslessly.'}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() =>
                handleCsvDownload(
                  getExportCsvUrl('faculty', exportMode),
                  'faculty_export.csv'
                )
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Export Faculty CSV
            </button>
            <button
              type="button"
              onClick={() =>
                handleCsvDownload(
                  getExportCsvUrl('fdps', exportMode),
                  'fdps_export.csv'
                )
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Export FDPs CSV
            </button>
            <button
              type="button"
              onClick={() =>
                handleCsvDownload(
                  getExportCsvUrl('attendance', exportMode),
                  'attendance_export.csv'
                )
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Export Attendance CSV
            </button>
          </div>
        </section>

        <section className="rounded-xl border border-amber-200 bg-amber-50/50 p-5 shadow-xs space-y-3">
          <h3 className="text-base font-semibold text-slate-900">
            Optional Sample / Demo Mode
          </h3>
          <p className="text-xs text-slate-600">
            Synthetic sample records are never loaded automatically. You can explicitly load them for demonstration or clear only synthetic records (with automatic database backup first).
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => setDemoModal('load')}
              className="rounded-lg border border-amber-300 bg-white px-3.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
            >
              Load Sample Demo Data
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setDemoModal('clear')}
              className="rounded-lg border border-rose-200 bg-white px-3.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
            >
              Remove Synthetic Demo Data
            </button>
          </div>
        </section>
      </div>

      {/* Import History */}
      <section className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden">
        <div className="border-b border-slate-200 px-5 py-4">
          <h3 className="text-base font-semibold text-slate-900">
            Dataset Import History
          </h3>
        </div>
        {loadingHistory ? (
          <LoadingState message="Loading import history..." />
        ) : history.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">
            No dataset imports recorded yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-3">Timestamp</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Filename</th>
                  <th className="px-4 py-3">Imported</th>
                  <th className="px-4 py-3">Duplicates</th>
                  <th className="px-4 py-3">Failed</th>
                  <th className="px-4 py-3 text-right">Error Report</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {history.map((h) => (
                  <tr key={h.id}>
                    <td className="px-4 py-2.5 text-slate-500">{h.created_at}</td>
                    <td className="px-4 py-2.5 font-medium text-slate-800">
                      {h.dataset_type}
                    </td>
                    <td className="px-4 py-2.5 text-slate-700">{h.filename}</td>
                    <td className="px-4 py-2.5 font-semibold text-emerald-700">
                      {h.imported_count} / {h.total_rows}
                    </td>
                    <td className="px-4 py-2.5 text-amber-700">
                      {h.skipped_duplicates}
                    </td>
                    <td className="px-4 py-2.5 text-rose-700">{h.failed_count}</td>
                    <td className="px-4 py-2.5 text-right">
                      {h.skipped_duplicates + h.failed_count > 0 ? (
                        <button
                          type="button"
                          onClick={() =>
                            handleCsvDownload(
                              getImportErrorCsvUrl(h.id),
                              `import_errors_${h.id}.csv`
                            )
                          }
                          className="text-indigo-600 font-medium hover:underline"
                        >
                          Download CSV
                        </button>
                      ) : (
                        <span className="text-slate-400">None</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmModal
        open={demoModal === 'load'}
        title="Load Synthetic Demo Dataset?"
        message="This will add 12 clearly-labeled synthetic faculty members, 24 synthetic FDPs, and 18 attendance records alongside any existing records."
        confirmLabel={busy ? 'Loading & Indexing...' : 'Load Demo Data'}
        busy={busy}
        onConfirm={handleDemoAction}
        onCancel={() => setDemoModal(null)}
      />

      <ConfirmModal
        open={demoModal === 'clear'}
        title="Remove Synthetic Demo Records?"
        message="A backup of your SQLite database will be created first. Only synthetic demo records (is_synthetic=1) will be removed; your real records will remain untouched."
        confirmLabel="Backup & Remove Synthetic Data"
        busy={busy}
        onConfirm={handleDemoAction}
        onCancel={() => setDemoModal(null)}
      />
    </div>
  );
}
