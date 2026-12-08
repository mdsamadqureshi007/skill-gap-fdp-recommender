import { useCallback, useEffect, useState } from 'react';
import { ConfirmModal } from '../components/ConfirmModal';
import { FacultyFormModal } from '../components/FacultyFormModal';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
} from '../components/StatusBanner';
import { useAuth } from '../context/AuthContext';
import {
  createFaculty,
  deleteFaculty,
  fetchFaculty,
  fetchResearchInterests,
  fetchSubjects,
  updateFaculty,
} from '../services/api';

export function FacultyPage({
  onInspectFaculty,
  onNavigate,
  onDatasetChanged,
}) {
  const { user, isAdmin, refreshSession } = useAuth();
  const [facultyList, setFacultyList] = useState([]);
  const [allDepartments, setAllDepartments] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [interests, setInterests] = useState([]);
  const [search, setSearch] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [formOpen, setFormOpen] = useState(false);
  const [editingFaculty, setEditingFaculty] = useState(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [facRes, subjRes, intRes] = await Promise.all([
        fetchFaculty({ search, department: departmentFilter }),
        fetchSubjects(),
        fetchResearchInterests(),
      ]);
      const items = facRes.faculty || [];
      setFacultyList(items);
      if (!departmentFilter && !search) {
        setAllDepartments(
          Array.from(new Set(items.map((f) => f.department))).sort()
        );
      }
      setSubjects(subjRes.subjects || []);
      setInterests(intRes.research_interests || []);
    } catch (err) {
      setError(err.message || 'Failed to load faculty profiles.');
    } finally {
      setLoading(false);
    }
  }, [search, departmentFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSave = async (payload) => {
    setSaving(true);
    setFormError('');
    try {
      if (editingFaculty) {
        await updateFaculty(editingFaculty.id, payload);
      } else {
        await createFaculty(payload);
      }
      setFormOpen(false);
      setEditingFaculty(null);
      await refreshSession();
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setFormError(err.message || 'Failed to save faculty profile.');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteFaculty(deleteTarget.id);
      setDeleteTarget(null);
      await loadData();
      if (onDatasetChanged) onDatasetChanged();
    } catch (err) {
      setError(err.message || 'Failed to delete faculty member.');
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  };

  const departments =
    allDepartments.length > 0
      ? allDepartments
      : Array.from(new Set(facultyList.map((f) => f.department))).sort();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Faculty Management
          </h2>
          <p className="text-sm text-slate-600">
            Manage faculty profiles, subjects taught, and research interests.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {onNavigate && (
            <button
              type="button"
              onClick={() => onNavigate('documents')}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
            >
              Upload Resume / Text
            </button>
          )}
          {(isAdmin || !user?.faculty_id) && (
            <button
              type="button"
              onClick={() => {
                setEditingFaculty(null);
                setFormError('');
                setFormOpen(true);
              }}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              {isAdmin ? '+ Add Faculty' : '+ Create My Profile'}
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search by name, code, or department..."
          className="min-w-[220px] flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        />
        <select
          value={departmentFilter}
          onChange={(e) => setDepartmentFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Departments</option>
          {departments.map((dept) => (
            <option key={dept} value={dept}>
              {dept}
            </option>
          ))}
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadData} />}

      {loading ? (
        <LoadingState message="Loading faculty profiles..." />
      ) : facultyList.length === 0 ? (
        <EmptyState
          title={isAdmin ? 'No faculty members found' : 'No faculty profile linked yet'}
          description={
            isAdmin
              ? 'Try clearing your filters or add a new faculty profile.'
              : 'Create your faculty profile manually or upload your resume / LinkedIn PDF to get personalized skill-gap analysis and FDP recommendations.'
          }
          action={
            !isAdmin && (
              <div className="flex flex-wrap justify-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setEditingFaculty(null);
                    setFormError('');
                    setFormOpen(true);
                  }}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  + Create My Profile
                </button>
                {onNavigate && (
                  <button
                    type="button"
                    onClick={() => onNavigate('documents')}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                  >
                    Upload Resume / LinkedIn
                  </button>
                )}
              </div>
            )
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {facultyList.map((fac) => (
            <article
              key={fac.id}
              className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-semibold text-slate-900">
                        {fac.name}
                      </h3>
                      {fac.is_synthetic ? (
                        <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 border border-amber-200">
                          Synthetic Demo
                        </span>
                      ) : (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 border border-slate-200">
                          {(fac.source_type || 'manual').replace('_', ' ')}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500">
                      {fac.faculty_code} · {fac.designation} · {fac.department}
                    </p>
                    {fac.qualifications && (
                      <p className="mt-0.5 text-xs text-slate-600">
                        {fac.qualifications}
                      </p>
                    )}
                    {fac.linkedin_url && (
                      <a
                        href={fac.linkedin_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-1 inline-flex items-center gap-1 rounded border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 hover:bg-sky-100"
                      >
                        LinkedIn Profile ↗
                      </a>
                    )}
                  </div>
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                    {fac.attendance_count} FDPs
                  </span>
                </div>

                <div className="mt-4 space-y-2.5 text-xs">
                  <div>
                    <p className="font-semibold text-slate-700">
                      Subjects Taught
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {fac.subjects.length === 0 ? (
                        <span className="text-slate-400">None recorded</span>
                      ) : (
                        fac.subjects.map((s) => (
                          <span
                            key={s.id}
                            className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-medium text-indigo-700"
                          >
                            {s.name}
                          </span>
                        ))
                      )}
                    </div>
                  </div>

                  <div>
                    <p className="font-semibold text-slate-700">
                      Research Interests
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {fac.research_interests.length === 0 ? (
                        <span className="text-slate-400">None recorded</span>
                      ) : (
                        fac.research_interests.map((r) => (
                          <span
                            key={r.id}
                            className="rounded-full bg-teal-50 px-2.5 py-0.5 font-medium text-teal-700"
                          >
                            {r.name}
                          </span>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              </div>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => onInspectFaculty(fac.id, 'skill-gaps')}
                    className="text-xs font-medium text-indigo-600 hover:text-indigo-800"
                  >
                    Analyze Gaps →
                  </button>
                  <button
                    type="button"
                    onClick={() => onInspectFaculty(fac.id, 'recommendations')}
                    className="text-xs font-medium text-emerald-700 hover:text-emerald-900"
                  >
                    AI Recommendations →
                  </button>
                </div>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingFaculty(fac);
                      setFormError('');
                      setFormOpen(true);
                    }}
                    className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Edit
                  </button>
                  {isAdmin && (
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(fac)}
                      className="rounded-md border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                    >
                      Delete
                    </button>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <FacultyFormModal
        open={formOpen}
        initialFaculty={editingFaculty}
        defaultName={!isAdmin ? user?.name || '' : ''}
        defaultEmail={!isAdmin ? user?.email || '' : ''}
        availableSubjects={subjects}
        availableInterests={interests}
        busy={saving}
        error={formError}
        onSave={handleSave}
        onClose={() => {
          setFormOpen(false);
          setEditingFaculty(null);
        }}
      />

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Delete Faculty Profile?"
        message={
          deleteTarget
            ? `This will permanently remove ${deleteTarget.name} (${deleteTarget.faculty_code}) and their recorded FDP attendance links.`
            : ''
        }
        busy={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
