import { useCallback, useEffect, useState } from 'react';
import { Layout } from './components/Layout';
import { AboutPage } from './pages/AboutPage';
import { AttendancePage } from './pages/AttendancePage';
import { DashboardPage } from './pages/DashboardPage';
import { DocumentUploadPage } from './pages/DocumentUploadPage';
import { ExternalFdpQueuePage } from './pages/ExternalFdpQueuePage';
import { FacultyPage } from './pages/FacultyPage';
import { FdpCataloguePage } from './pages/FdpCataloguePage';
import { ImportDatasetPage } from './pages/ImportDatasetPage';
import { RecommendationsPage } from './pages/RecommendationsPage';
import { SkillGapPage } from './pages/SkillGapPage';
import { fetchDashboard, fetchHealthStatus } from './services/api';

function App() {
  const [activePage, setActivePage] = useState('dashboard');
  const [selectedFacultyId, setSelectedFacultyId] = useState(null);
  const [apiHealthy, setApiHealthy] = useState(null);
  const [groqConfigured, setGroqConfigured] = useState(null);
  const [datasetStatus, setDatasetStatus] = useState(null);

  const refreshDatasetStatus = useCallback(() => {
    fetchDashboard()
      .then((res) => setDatasetStatus(res?.totals || null))
      .catch(() => {});
  }, []);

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
    refreshDatasetStatus();
  }, [refreshDatasetStatus]);

  const handleInspectFaculty = (facultyId, targetPage) => {
    setSelectedFacultyId(facultyId);
    setActivePage(targetPage);
  };

  return (
    <Layout
      activePage={activePage}
      onNavigate={setActivePage}
      apiHealthy={apiHealthy}
      groqConfigured={groqConfigured}
      datasetStatus={datasetStatus}
    >
      {activePage === 'dashboard' && (
        <DashboardPage
          onInspectFaculty={handleInspectFaculty}
          onNavigate={setActivePage}
          onDatasetChanged={refreshDatasetStatus}
        />
      )}
      {activePage === 'import' && (
        <ImportDatasetPage onDatasetChanged={refreshDatasetStatus} />
      )}
      {activePage === 'documents' && (
        <DocumentUploadPage
          onSaved={() => {
            refreshDatasetStatus();
          }}
        />
      )}
      {activePage === 'faculty' && (
        <FacultyPage
          onInspectFaculty={handleInspectFaculty}
          onNavigate={setActivePage}
          onDatasetChanged={refreshDatasetStatus}
        />
      )}
      {activePage === 'fdps' && (
        <FdpCataloguePage
          onNavigate={setActivePage}
          onDatasetChanged={refreshDatasetStatus}
        />
      )}
      {activePage === 'external-queue' && (
        <ExternalFdpQueuePage onDatasetChanged={refreshDatasetStatus} />
      )}
      {activePage === 'attendance' && (
        <AttendancePage onDatasetChanged={refreshDatasetStatus} />
      )}
      {activePage === 'skill-gaps' && (
        <SkillGapPage
          selectedFacultyId={selectedFacultyId}
          onSelectFacultyId={setSelectedFacultyId}
          onGoToRecommendations={(fid) =>
            handleInspectFaculty(fid, 'recommendations')
          }
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'recommendations' && (
        <RecommendationsPage
          selectedFacultyId={selectedFacultyId}
          onSelectFacultyId={setSelectedFacultyId}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'about' && <AboutPage />}
    </Layout>
  );
}

export default App;
