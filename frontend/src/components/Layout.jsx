const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'import', label: 'Import Dataset' },
  { id: 'documents', label: 'Upload Resume / Docs' },
  { id: 'faculty', label: 'Faculty' },
  { id: 'fdps', label: 'FDP Catalogue' },
  { id: 'external-queue', label: 'External FDP Queue' },
  { id: 'attendance', label: 'Attendance' },
  { id: 'skill-gaps', label: 'Skill Gap Analysis' },
  { id: 'recommendations', label: 'AI Recommendations' },
  { id: 'about', label: 'About' },
];

export function Layout({
  activePage,
  onNavigate,
  apiHealthy,
  groqConfigured,
  datasetStatus,
  children,
}) {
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
          </div>
        </div>

        <nav
          aria-label="Primary Navigation"
          className="border-t border-slate-100 bg-slate-50/70"
        >
          <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 py-2 sm:px-6">
            {NAV_ITEMS.map((item) => {
              const active = activePage === item.id;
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
                  {item.label}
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
