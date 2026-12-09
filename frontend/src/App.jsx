import { useCallback, useEffect, useState } from 'react';
import { Analytics } from '@vercel/analytics/react';
import { Layout } from './components/Layout';
import { useAuth } from './context/AuthContext';
import { AboutPage } from './pages/AboutPage';
import { AttendancePage } from './pages/AttendancePage';
import { DashboardPage } from './pages/DashboardPage';
import { DocumentUploadPage } from './pages/DocumentUploadPage';
import { ExternalFdpQueuePage } from './pages/ExternalFdpQueuePage';
import { FacultyPage } from './pages/FacultyPage';
import { FdpCataloguePage } from './pages/FdpCataloguePage';
import { ImportDatasetPage } from './pages/ImportDatasetPage';
import { LoginPage } from './pages/LoginPage';
import { RecommendationsPage } from './pages/RecommendationsPage';
import { RegisterPage } from './pages/RegisterPage';
import { SkillGapPage } from './pages/SkillGapPage';
import { fetchDashboard, fetchHealthStatus } from './services/api';

const ADMIN_ONLY_PAGES = new Set(['import', 'external-queue']);

function App() {
  const { user, isAuthenticated, isAdmin, authLoading, logout, refreshSession } = useAuth();
  const [authView, setAuthView] = useState('login'); // 'login' | 'register'
  const [activePage, setActivePage] = useState('dashboard');
  const [selectedFacultyId, setSelectedFacultyId] = useState(null);
  const [apiHealthy, setApiHealthy] = useState(null);
  const [groqConfigured, setGroqConfigured] = useState(null);
  const [datasetStatus, setDatasetStatus] = useState(null);

  const refreshDatasetStatus = useCallback(() => {
    if (!isAuthenticated) {
      setDatasetStatus(null);
      return;
    }
    fetchDashboard()
      .then((res) => setDatasetStatus(res?.totals || null))
      .catch(() => {});
  }, [isAuthenticated]);

  useEffect(() => {
    fetchHealthStatus()
      .then((data) => {
        setApiHealthy(true);
        setGroqConfigured(Boolean(data?.groq_configured));
      })
      .catch(() => {
        setApiHealthy(false);
        setGroqConfigured(null);
      });
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setDatasetStatus(null);
      setSelectedFacultyId(null);
      setActivePage('dashboard');
      return;
    }
    if (!isAdmin && user?.faculty_id) {
      setSelectedFacultyId((prev) => prev || user.faculty_id);
    }
    refreshDatasetStatus();
  }, [isAuthenticated, isAdmin, user?.faculty_id, refreshDatasetStatus]);

  const handleNavigate = (pageId) => {
    if (!isAdmin && ADMIN_ONLY_PAGES.has(pageId)) {
      setActivePage('dashboard');
      return;
    }
    setActivePage(pageId);
  };

  const handleInspectFaculty = (facultyId, targetPage) => {
    setSelectedFacultyId(facultyId);
    handleNavigate(targetPage);
  };

  const handleLogout = async () => {
    await logout();
    setAuthView('login');
    setActivePage('dashboard');
    setSelectedFacultyId(null);
    setDatasetStatus(null);
  };

  if (authLoading) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-5 text-sm font-medium text-slate-600 shadow-xs">
          Verifying session...
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <>
        {authView === 'register' ? (
          <RegisterPage onSwitchToLogin={() => setAuthView('login')} />
        ) : (
          <LoginPage
            apiHealthy={apiHealthy}
            onSwitchToRegister={() => setAuthView('register')}
          />
        )}
        <Analytics />
      </>
    );
  }

  const resolvedPage =
    !isAdmin && ADMIN_ONLY_PAGES.has(activePage) ? 'dashboard' : activePage;

  return (
    <>
      <Layout
        activePage={resolvedPage}
        onNavigate={handleNavigate}
        apiHealthy={apiHealthy}
        groqConfigured={groqConfigured}
        datasetStatus={datasetStatus}
        user={user}
        onLogout={handleLogout}
      >
        {resolvedPage === 'dashboard' && (
          <DashboardPage
            onInspectFaculty={handleInspectFaculty}
            onNavigate={handleNavigate}
            onDatasetChanged={refreshDatasetStatus}
          />
        )}
        {resolvedPage === 'import' && isAdmin && (
          <ImportDatasetPage onDatasetChanged={refreshDatasetStatus} />
        )}
        {resolvedPage === 'documents' && (
          <DocumentUploadPage
            onSaved={async () => {
              await refreshSession();
              refreshDatasetStatus();
            }}
          />
        )}
        {resolvedPage === 'faculty' && (
          <FacultyPage
            onInspectFaculty={handleInspectFaculty}
            onNavigate={handleNavigate}
            onDatasetChanged={async () => {
              await refreshSession();
              refreshDatasetStatus();
            }}
          />
        )}
        {resolvedPage === 'fdps' && (
          <FdpCataloguePage
            onNavigate={handleNavigate}
            onDatasetChanged={refreshDatasetStatus}
          />
        )}
        {resolvedPage === 'external-queue' && isAdmin && (
          <ExternalFdpQueuePage onDatasetChanged={refreshDatasetStatus} />
        )}
        {resolvedPage === 'attendance' && (
          <AttendancePage
            onDatasetChanged={refreshDatasetStatus}
            onNavigate={handleNavigate}
          />
        )}
        {resolvedPage === 'skill-gaps' && (
          <SkillGapPage
            selectedFacultyId={selectedFacultyId}
            onSelectFacultyId={setSelectedFacultyId}
            onGoToRecommendations={(fid) =>
              handleInspectFaculty(fid, 'recommendations')
            }
            onNavigate={handleNavigate}
          />
        )}
        {resolvedPage === 'recommendations' && (
          <RecommendationsPage
            selectedFacultyId={selectedFacultyId}
            onSelectFacultyId={setSelectedFacultyId}
            onNavigate={handleNavigate}
          />
        )}
        {resolvedPage === 'about' && <AboutPage />}
      </Layout>
      <Analytics />
    </>
  );
}

export default App;
