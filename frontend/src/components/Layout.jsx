import { useState } from 'react';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard', facultyLabel: 'My Dashboard', adminOnly: false },
  { id: 'import', label: 'Import Dataset', adminOnly: true },
  { id: 'documents', label: 'Upload Resume / Docs', facultyLabel: 'Upload Resume / LinkedIn', adminOnly: false },
  { id: 'faculty', label: 'Faculty', facultyLabel: 'My Profile', adminOnly: false },
  { id: 'fdps', label: 'FDP Catalogue', adminOnly: false },
  { id: 'external-queue', label: 'External FDP Queue', adminOnly: true },
  { id: 'attendance', label: 'Attendance', facultyLabel: 'My Attendance', adminOnly: false },
  { id: 'skill-gaps', label: 'Skill Gap Analysis', facultyLabel: 'My Skill Gaps', adminOnly: false },
  { id: 'recommendations', label: 'AI Recommendations', facultyLabel: 'My Recommendations', adminOnly: false },
  { id: 'about', label: 'About', adminOnly: false },
];

export function Layout({
  activePage,
  onNavigate,
  apiHealthy,
  groqConfigured,
  datasetStatus,
  user,
  onLogout,
  children,
}) {
  const [loggingOut, setLoggingOut] = useState(false);
  const isAdmin = user?.role === 'admin';
  const visibleNavItems = NAV_ITEMS.filter((item) => isAdmin || !item.adminOnly);

  const handleLogoutClick = async () => {
    if (!onLogout || loggingOut) return;
    setLoggingOut(true);
    try {
      await onLogout();
    } finally {
      setLoggingOut(false);
    }
  };

  const renderDatasetBadge = () => {
    if (!datasetStatus) return null;
    if (datasetStatus.is_empty) {
      return (
        <span className="rounded-full border border-slate-200 bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
          Empty Workspace (No Data Yet)
        </span>
      );
    }
    if (datasetStatus.demo_mode_active) {
      const hasReal =
        (datasetStatus.real_faculty || 0) > 0 ||
        (datasetStatus.real_fdps || 0) > 0;
      return (
        <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800">
          {hasReal ? 'Mixed: Real + Demo Data' : 'Demo Sample Data Active'}
        </span>
      );
    }
    return (
      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-700">
        Real Dataset Active
      </span>
    );
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">
                SG
              </span>
              <div>
                <h1 className="text-base font-bold tracking-tight text-slate-900 sm:text-lg">
                  Skill Gap &amp; FDP Recommender
                </h1>
                <p className="text-[11px] text-slate-500">
                  SQLite · Python Taxonomy · Hugging Face · ChromaDB · Groq RAG
                </p>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {renderDatasetBadge()}
            <span
              className={`rounded-full px-2.5 py-1 font-medium ${
                apiHealthy === true
                  ? 'border border-emerald-200 bg-emerald-50 text-emerald-700'
                  : apiHealthy === false
                  ? 'border border-rose-200 bg-rose-50 text-rose-700'
                  : 'border border-slate-200 bg-slate-100 text-slate-600'
              }`}
            >
              {apiHealthy === true
                ? 'Backend API Online'
                : apiHealthy === false
                ? 'Backend API Offline'
                : 'Checking Backend...'}
            </span>
            {apiHealthy === true && (
              <span
                className={`rounded-full px-2.5 py-1 font-medium ${
                  groqConfigured
                    ? 'border border-emerald-200 bg-emerald-50 text-emerald-700'
                    : 'border border-amber-200 bg-amber-50 text-amber-800'
                }`}
              >
                {groqConfigured
                  ? 'Groq LLM Ready'
                  : 'Groq Key Not Set · Fallback'}
              </span>
            )}

            {user && (
              <div className="ml-1 flex items-center gap-2 border-l border-slate-200 pl-3">
                <div className="text-right leading-tight">
                  <div className="font-semibold text-slate-800">{user.name}</div>
                  <span
                    className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                      isAdmin
                        ? 'bg-indigo-100 text-indigo-800'
                        : 'bg-emerald-100 text-emerald-800'
                    }`}
                  >
                    {user.role}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={loggingOut}
                  onClick={handleLogoutClick}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
                >
                  {loggingOut ? 'Signing Out...' : 'Logout'}
                </button>
              </div>
            )}
          </div>
        </div>

        <nav
          aria-label="Primary Navigation"
          className="border-t border-slate-100 bg-slate-50/70"
        >
          <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 py-2 sm:px-6">
            {visibleNavItems.map((item) => {
              const active = activePage === item.id;
              const label =
                !isAdmin && item.facultyLabel ? item.facultyLabel : item.label;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onNavigate(item.id)}
                  className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition sm:text-sm ${
                    active
                      ? 'bg-indigo-600 text-white shadow-xs'
                      : 'text-slate-600 hover:bg-white hover:text-slate-900'
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>
    </div>
  );
}
