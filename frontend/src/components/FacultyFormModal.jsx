import { useEffect, useState } from 'react';

const EMPTY_FORM = {
  faculty_code: '',
  name: '',
  email: '',
  department: 'CSE',
  designation: 'Assistant Professor',
  linkedin_url: '',
  qualifications: '',
  skills_summary: '',
  experience_summary: '',
  publications_summary: '',
  subjects: [],
  research_interests: [],
};

export function FacultyFormModal({
  open,
  initialFaculty,
  defaultName = '',
  defaultEmail = '',
  availableSubjects = [],
  availableInterests = [],
  busy = false,
  error = '',
  onSave,
  onClose,
}) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [customSubject, setCustomSubject] = useState('');
  const [customInterest, setCustomInterest] = useState('');
  const [localError, setLocalError] = useState('');

  useEffect(() => {
    if (!open) return;
    setLocalError('');
    setCustomSubject('');
    setCustomInterest('');
    if (initialFaculty) {
      setForm({
        faculty_code: initialFaculty.faculty_code || '',
        name: initialFaculty.name || '',
        email: initialFaculty.email || '',
        department: initialFaculty.department || 'CSE',
        designation: initialFaculty.designation || 'Assistant Professor',
        linkedin_url: initialFaculty.linkedin_url || '',
        qualifications: initialFaculty.qualifications || '',
        skills_summary: initialFaculty.skills_summary || '',
        experience_summary: initialFaculty.experience_summary || '',
        publications_summary: initialFaculty.publications_summary || '',
        subjects: (initialFaculty.subjects || []).map((s) => s.name),
        research_interests: (initialFaculty.research_interests || []).map(
          (r) => r.name
        ),
      });
    } else {
      setForm({
        ...EMPTY_FORM,
        name: defaultName || '',
        email: defaultEmail || '',
      });
    }
  }, [open, initialFaculty, defaultName, defaultEmail]);

  if (!open) return null;

  const toggleItem = (field, value) => {
    setForm((prev) => {
      const exists = prev[field].some(
        (item) => item.toLowerCase() === value.toLowerCase()
      );
      return {
        ...prev,
        [field]: exists
          ? prev[field].filter((item) => item.toLowerCase() !== value.toLowerCase())
          : [...prev[field], value],
      };
    });
  };

  const addCustomItem = (field, rawValue, setter) => {
    const cleaned = rawValue.trim();
    if (!cleaned) return;
    setForm((prev) => {
      const exists = prev[field].some(
        (item) => item.toLowerCase() === cleaned.toLowerCase()
      );
      if (exists) return prev;
      return { ...prev, [field]: [...prev[field], cleaned] };
    });
    setter('');
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!form.faculty_code.trim() || !form.name.trim() || !form.department.trim()) {
      setLocalError('Faculty Code, Name, and Department are required.');
      return;
    }
    const trimmedLinkedIn = (form.linkedin_url || '').trim();
    if (
      trimmedLinkedIn &&
      !/^(https?:\/\/)?([a-z0-9-]+\.)?linkedin\.com\/in\/[A-Za-z0-9._%-]+/i.test(
        trimmedLinkedIn
      )
    ) {
      setLocalError(
        'LinkedIn URL must point to a valid profile (e.g. https://www.linkedin.com/in/username).'
      );
      return;
    }
    setLocalError('');
    onSave({
      ...form,
      faculty_code: form.faculty_code.trim(),
      name: form.name.trim(),
      email: form.email.trim() || null,
      linkedin_url: trimmedLinkedIn || null,
      department: form.department.trim(),
      designation: form.designation.trim(),
    });
  };

  const subjectNames = Array.from(
    new Set([...availableSubjects.map((s) => s.name), ...form.subjects])
  );
  const interestNames = Array.from(
    new Set([...availableInterests.map((r) => r.name), ...form.research_interests])
  );

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 pb-3">
          <h2 className="text-lg font-semibold text-slate-900">
            {initialFaculty ? 'Edit Faculty Profile' : 'Add Faculty Member'}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-sm text-slate-500 hover:text-slate-800"
          >
            Close
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {(localError || error) && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {localError || error}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Faculty Code *
              </label>
              <input
                type="text"
                required
                value={form.faculty_code}
                onChange={(e) =>
                  setForm({ ...form, faculty_code: e.target.value })
                }
                placeholder="e.g. FAC-101"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Full Name *
              </label>
              <input
                type="text"
                required
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g. Dr. Aditi Sharma"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Email
              </label>
              <input
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="faculty@college.edu"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Department *
              </label>
              <input
                type="text"
                required
                value={form.department}
                onChange={(e) =>
                  setForm({ ...form, department: e.target.value })
                }
                placeholder="CSE, IT, AI & DS, ECE..."
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Designation *
              </label>
              <select
                value={form.designation}
                onChange={(e) =>
                  setForm({ ...form, designation: e.target.value })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              >
                <option value="Professor">Professor</option>
                <option value="Associate Professor">Associate Professor</option>
                <option value="Assistant Professor">Assistant Professor</option>
                <option value="Lecturer">Lecturer</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                LinkedIn Profile URL (Optional)
              </label>
              <input
                type="url"
                value={form.linkedin_url}
                onChange={(e) =>
                  setForm({ ...form, linkedin_url: e.target.value })
                }
                placeholder="https://www.linkedin.com/in/username"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Qualifications
              </label>
              <input
                type="text"
                value={form.qualifications}
                onChange={(e) =>
                  setForm({ ...form, qualifications: e.target.value })
                }
                placeholder="e.g. Ph.D. CSE, M.Tech AI"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Technical Skills
              </label>
              <input
                type="text"
                value={form.skills_summary}
                onChange={(e) =>
                  setForm({ ...form, skills_summary: e.target.value })
                }
                placeholder="e.g. Python, PyTorch, SQL, Cloud Architecture"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Experience &amp; Projects
              </label>
              <textarea
                rows={2}
                value={form.experience_summary}
                onChange={(e) =>
                  setForm({ ...form, experience_summary: e.target.value })
                }
                placeholder="Teaching experience, industry projects, labs..."
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Publications (optional)
              </label>
              <textarea
                rows={2}
                value={form.publications_summary}
                onChange={(e) =>
                  setForm({ ...form, publications_summary: e.target.value })
                }
                placeholder="Journal/conference papers if available..."
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Subjects Taught ({form.subjects.length} selected)
            </label>
            <div className="mt-1.5 flex max-h-32 flex-wrap gap-1.5 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              {subjectNames.map((subj) => {
                const selected = form.subjects.includes(subj);
                return (
                  <button
                    key={subj}
                    type="button"
                    onClick={() => toggleItem('subjects', subj)}
                    className={`rounded-full px-2.5 py-1 text-xs font-medium transition ${
                      selected
                        ? 'bg-indigo-600 text-white'
                        : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {subj}
                  </button>
                );
              })}
            </div>
            <div className="mt-2 flex gap-2">
              <input
                type="text"
                value={customSubject}
                onChange={(e) => setCustomSubject(e.target.value)}
                placeholder="Add custom subject name..."
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={() =>
                  addCustomItem('subjects', customSubject, setCustomSubject)
                }
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                + Add Subject
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Research Interests ({form.research_interests.length} selected)
            </label>
            <div className="mt-1.5 flex max-h-32 flex-wrap gap-1.5 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              {interestNames.map((interest) => {
                const selected = form.research_interests.includes(interest);
                return (
                  <button
                    key={interest}
                    type="button"
                    onClick={() => toggleItem('research_interests', interest)}
                    className={`rounded-full px-2.5 py-1 text-xs font-medium transition ${
                      selected
                        ? 'bg-teal-600 text-white'
                        : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {interest}
                  </button>
                );
              })}
            </div>
            <div className="mt-2 flex gap-2">
              <input
                type="text"
                value={customInterest}
                onChange={(e) => setCustomInterest(e.target.value)}
                placeholder="Add custom research interest..."
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={() =>
                  addCustomItem(
                    'research_interests',
                    customInterest,
                    setCustomInterest
                  )
                }
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                + Add Interest
              </button>
            </div>
          </div>

          <div className="flex justify-end gap-3 border-t border-slate-200 pt-4">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy
                ? 'Saving...'
                : initialFaculty
                ? 'Save Changes'
                : 'Create Faculty'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
