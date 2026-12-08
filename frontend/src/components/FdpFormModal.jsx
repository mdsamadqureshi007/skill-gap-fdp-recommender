import { useEffect, useState } from 'react';

const EMPTY_FDP = {
  fdp_code: '',
  title: '',
  description: '',
  primary_category_id: '',
  secondary_category_ids: [],
  organizer: '',
  start_date: '2026-06-01',
  end_date: '2026-06-05',
  duration_hours: 30,
  mode: 'Online',
  topics: '',
};

export function FdpFormModal({
  open,
  initialFdp,
  categories = [],
  busy = false,
  error = '',
  onSave,
  onClose,
}) {
  const [form, setForm] = useState(EMPTY_FDP);
  const [localError, setLocalError] = useState('');

  useEffect(() => {
    if (!open) return;
    setLocalError('');
    if (initialFdp) {
      const primaryId = initialFdp.primary_category_id;
      const secondaryIds = (initialFdp.categories || [])
        .map((c) => c.id)
        .filter((cid) => cid !== primaryId);
      setForm({
        fdp_code: initialFdp.fdp_code || '',
        title: initialFdp.title || '',
        description: initialFdp.description || '',
        primary_category_id: String(primaryId || ''),
        secondary_category_ids: secondaryIds,
        organizer: initialFdp.organizer || '',
        start_date: initialFdp.start_date || '2026-06-01',
        end_date: initialFdp.end_date || '2026-06-05',
        duration_hours: initialFdp.duration_hours || 30,
        mode: initialFdp.mode || 'Online',
        topics: initialFdp.topics || '',
      });
    } else {
      setForm({
        ...EMPTY_FDP,
        primary_category_id: categories[0] ? String(categories[0].id) : '',
      });
    }
  }, [open, initialFdp, categories]);

  if (!open) return null;

  const toggleSecondary = (catId) => {
    if (String(catId) === String(form.primary_category_id)) return;
    setForm((prev) => {
      const exists = prev.secondary_category_ids.includes(catId);
      return {
        ...prev,
        secondary_category_ids: exists
          ? prev.secondary_category_ids.filter((id) => id !== catId)
          : [...prev.secondary_category_ids, catId],
      };
    });
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (form.end_date < form.start_date) {
      setLocalError('End date cannot be earlier than start date.');
      return;
    }
    if (Number(form.duration_hours) <= 0) {
      setLocalError('Duration hours must be greater than zero.');
      return;
    }
    if (!form.primary_category_id) {
      setLocalError('Please select a primary skill category.');
      return;
    }
    setLocalError('');
    onSave({
      ...form,
      primary_category_id: Number(form.primary_category_id),
      secondary_category_ids: form.secondary_category_ids.filter(
        (id) => id !== Number(form.primary_category_id)
      ),
      duration_hours: Number(form.duration_hours),
    });
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 pb-3">
          <h2 className="text-lg font-semibold text-slate-900">
            {initialFdp ? 'Edit FDP Program' : 'Add FDP Program'}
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
                FDP Code *
              </label>
              <input
                type="text"
                required
                value={form.fdp_code}
                onChange={(e) => setForm({ ...form, fdp_code: e.target.value })}
                placeholder="e.g. FDP-2026-01"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Organizer *
              </label>
              <input
                type="text"
                required
                value={form.organizer}
                onChange={(e) => setForm({ ...form, organizer: e.target.value })}
                placeholder="e.g. AICTE-ATAL Academy"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Program Title *
              </label>
              <input
                type="text"
                required
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Primary Category *
              </label>
              <select
                required
                value={form.primary_category_id}
                onChange={(e) =>
                  setForm({ ...form, primary_category_id: e.target.value })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              >
                <option value="">Select category...</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">
                  Mode *
                </label>
                <select
                  value={form.mode}
                  onChange={(e) => setForm({ ...form, mode: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                >
                  <option value="Online">Online</option>
                  <option value="Offline">Offline</option>
                  <option value="Hybrid">Hybrid</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">
                  Hours *
                </label>
                <input
                  type="number"
                  min={1}
                  required
                  value={form.duration_hours}
                  onChange={(e) =>
                    setForm({ ...form, duration_hours: e.target.value })
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                Start Date *
              </label>
              <input
                type="date"
                required
                value={form.start_date}
                onChange={(e) =>
                  setForm({ ...form, start_date: e.target.value })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">
                End Date *
              </label>
              <input
                type="date"
                required
                value={form.end_date}
                onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Topics Covered (comma-separated) *
              </label>
              <input
                type="text"
                required
                value={form.topics}
                onChange={(e) => setForm({ ...form, topics: e.target.value })}
                placeholder="e.g. RAG, ChromaDB, Embeddings, Evaluation"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-700">
                Description *
              </label>
              <textarea
                rows={3}
                required
                value={form.description}
                onChange={(e) =>
                  setForm({ ...form, description: e.target.value })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Secondary Categories (optional)
            </label>
            <div className="mt-1.5 flex flex-wrap gap-1.5 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              {categories
                .filter((c) => String(c.id) !== String(form.primary_category_id))
                .map((cat) => {
                  const selected = form.secondary_category_ids.includes(cat.id);
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      onClick={() => toggleSecondary(cat.id)}
                      className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                        selected
                          ? 'bg-indigo-600 text-white'
                          : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                      }`}
                    >
                      {cat.name}
                    </button>
                  );
                })}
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
              {busy ? 'Saving...' : initialFdp ? 'Save Changes' : 'Add FDP'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
