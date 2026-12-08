import { useCallback, useEffect, useState } from 'react';
import { ConfirmModal } from '../components/ConfirmModal';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { useAuth } from '../context/AuthContext';
import {
  createAttendance,
  deleteAttendance,
  fetchAttendance,
  fetchFaculty,
  fetchFdps,
} from '../services/api';

export function AttendancePage({ onDatasetChanged, onNavigate }) {
  const { isAdmin } = useAuth();
  const [records, setRecords] = useState([]);
  const [facultyList, setFacultyList] = useState([]);
  const [fdps, setFdps] = useState([]);
  const [filterFacultyId, setFilterFacultyId] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [form, setForm] = useState({
    faculty_id: '',
    fdp_id: '',
    attended_date: '2026-06-15',
    completion_status: 'Completed',
    certificate_ref: '',
    notes: '',
  });
  const [submitting, setSubmitting] = useState(false);
  const [formFeedback, setFormFeedback] = useState({ type: '', text: '' });

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [attRes, facRes, fdpRes] = await Promise.all([
        fetchAttendance({ facultyId: filterFacultyId }),
        fetchFaculty(),
        fetchFdps(),
      ]);
      setRecords(attRes.attendance || []);
      const facs = facRes.faculty || [];
      const fdpItems = fdpRes.fdps || [];
      setFacultyList(facs);
      setFdps(fdpItems);
      setForm((prev) => {
        const hasValidFac = facs.some(
          (f) => String(f.id) === String(prev.faculty_id)
        );
        const hasValidFdp = fdpItems.some(
          (d) => String(d.id) === String(prev.fdp_id)
        );
        return {
          ...prev,
          faculty_id: hasValidFac
            ? prev.faculty_id
            : facs[0]
            ? String(facs[0].id)
            : '',
          fdp_id: hasValidFdp
            ? prev.fdp_id
            : fdpItems[0]
            ? String(fdpItems[0].id)
            : '',
        };
      });
    } catch (err) {
      setError(err.message || 'Failed to load attendance data.');
    } finally {
      setLoading(false);
    }
  }, [filterFacultyId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.faculty_id || !form.fdp_id) {
      setFormFeedback({
        type: 'error',
        text: 'Please select both a faculty member and an FDP program.',
      });
      return;
    }
    setSubmitting(true);
    setFormFeedback({ type: '', text: '' });
    try {
      await createAttendance({
        faculty_id: Number(form.faculty_id),
        fdp_id: Number(form.fdp_id),
        attended_date: form.attended_date,
        completion_status: form.completion_status,
        certificate_ref: form.certificate_ref.trim() || null,
        notes: form.notes.trim() || null,
      });
      setFormFeedback({
        type: 'success',
        text: 'FDP attendance recorded successfully.',
      });
      setForm((prev) => ({ ...prev, certificate_ref: '', notes: '' }));
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setFormFeedback({
        type: 'error',
        text: err.message || 'Could not record attendance.',
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteAttendance(deleteTarget.id);
      setDeleteTarget(null);
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Failed to delete attendance record.');
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          FDP Attendance Management
        </h2>
        <p className="text-sm text-slate-600">
          Record faculty FDP completions with automatic duplicate-entry prevention.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4"
      >
        <h3 className="text-base font-semibold text-slate-900">
          Record New Attendance
        </h3>

        {!loading && facultyList.length === 0 && (
          <div className="rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-xs text-indigo-900 flex flex-wrap items-center justify-between gap-2">
            <span>
              {isAdmin
                ? 'Add or import a faculty profile before recording FDP attendance.'
                : 'Create your faculty profile or upload your resume first so you can record your FDP attendance.'}
            </span>
            {onNavigate && !isAdmin && (
              <button
                type="button"
                onClick={() => onNavigate('faculty')}
                className="rounded-md bg-indigo-600 px-3 py-1 font-semibold text-white hover:bg-indigo-700"
              >
                Create My Profile
              </button>
            )}
          </div>
        )}
        {!loading && facultyList.length > 0 && fdps.length === 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            No FDP programs are available in the shared catalogue yet. Ask an administrator to add FDP programs before logging attendance.
          </div>
        )}

        {formFeedback.text && (
          <div
            className={`rounded-lg border px-3 py-2 text-xs font-medium ${
              formFeedback.type === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            {formFeedback.text}
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="block text-xs font-medium text-slate-700">
              Faculty Member *
            </label>
            <select
              required
              value={form.faculty_id}
              onChange={(e) => setForm({ ...form, faculty_id: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              {facultyList.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name} ({f.faculty_code})
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-2">
            <label className="block text-xs font-medium text-slate-700">
              FDP Program *
            </label>
            <select
              required
              value={form.fdp_id}
              onChange={(e) => setForm({ ...form, fdp_id: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              {fdps.map((fdp) => (
                <option key={fdp.id} value={fdp.id}>
                  {fdp.fdp_code} — {fdp.title}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Attended Date *
            </label>
            <input
              type="date"
              required
              value={form.attended_date}
              onChange={(e) =>
                setForm({ ...form, attended_date: e.target.value })
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Status *
            </label>
            <select
              value={form.completion_status}
              onChange={(e) =>
                setForm({ ...form, completion_status: e.target.value })
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              <option value="Completed">Completed</option>
              <option value="Certified">Certified</option>
              <option value="In Progress">In Progress</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Certificate Ref (optional)
            </label>
            <input
              type="text"
              value={form.certificate_ref}
              onChange={(e) =>
                setForm({ ...form, certificate_ref: e.target.value })
              }
              placeholder="e.g. CERT-2026-01"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div className="lg:col-span-2 flex items-end justify-end">
            <button
              type="submit"
              disabled={submitting || facultyList.length === 0 || fdps.length === 0}
              className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? 'Recording...' : 'Record Attendance'}
            </button>
          </div>
        </div>
      </form>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
        <span className="text-sm font-semibold text-slate-800">
          Attendance History ({records.length})
        </span>
        <select
          value={filterFacultyId}
          onChange={(e) => setFilterFacultyId(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Faculty Members</option>
          {facultyList.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadData} />}

      {loading ? (
        <LoadingState message="Loading attendance history..." />
      ) : records.length === 0 ? (
        <EmptyState
          title="No attendance records found"
          description="Record an FDP attendance entry using the form above."
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-xs">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">Faculty</th>
                <th className="px-4 py-3">FDP Program</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3">Status</th>
                {isAdmin && <th className="px-4 py-3 text-right">Action</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {records.map((rec) => (
                <tr key={rec.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-900">
                      {rec.faculty_name}
                    </div>
                    <div className="text-xs text-slate-500">
                      {rec.faculty_code} · {rec.department}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-800">
                      {rec.fdp_title}
                    </div>
                    <div className="text-xs text-slate-500">
                      {rec.fdp_code} · {rec.organizer}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">
                    {rec.primary_category_name}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">
                    {rec.attended_date}
                  </td>
                  <td className="px-4 py-3">
                    <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                      {rec.completion_status}
                    </span>
                  </td>
                  {isAdmin && (
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setDeleteTarget(rec)}
                        className="rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                      >
                        Remove
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Remove Attendance Record?"
        message={
          deleteTarget
            ? `Remove attendance for ${deleteTarget.faculty_name} in "${deleteTarget.fdp_title}"?`
            : ''
        }
        confirmLabel="Remove Record"
        busy={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
