const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:5000';

async function parseApiResponse(response) {
  let data = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await response.json();
  }
  if (!response.ok) {
    const message =
      (data && (data.message || data.error)) ||
      `Request failed with HTTP ${response.status}`;
    const err = new Error(message);
    err.status = response.status;
    err.payload = data;
    throw err;
  }
  return data;
}

async function apiRequest(path, options = {}) {
  const config = {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  };

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, config);
  } catch {
    throw new Error(
      `Unable to connect to backend API at ${API_BASE_URL}. Ensure the Flask server is running.`
    );
  }

  return parseApiResponse(response);
}

async function apiUpload(path, formData) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST',
      body: formData,
    });
  } catch {
    throw new Error(
      `Unable to connect to backend API at ${API_BASE_URL}. Ensure the Flask server is running.`
    );
  }
  return parseApiResponse(response);
}

export function fetchHealthStatus() {
  return apiRequest('/api/health');
}

export function fetchDashboard() {
  return apiRequest('/api/dashboard');
}

export function fetchCategories() {
  return apiRequest('/api/categories');
}

export function fetchSubjects() {
  return apiRequest('/api/subjects');
}

export function fetchResearchInterests() {
  return apiRequest('/api/research-interests');
}

export function fetchFaculty({ search = '', department = '' } = {}) {
  const params = new URLSearchParams();
  if (search.trim()) params.set('search', search.trim());
  if (department.trim()) params.set('department', department.trim());
  const qs = params.toString();
  return apiRequest(`/api/faculty${qs ? `?${qs}` : ''}`);
}

export function createFaculty(payload) {
  return apiRequest('/api/faculty', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateFaculty(id, payload) {
  return apiRequest(`/api/faculty/${id}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export function confirmMergeFacultyProfile(facultyId, payload) {
  return apiRequest(`/api/faculty/${facultyId}/confirm-merge`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteFaculty(id) {
  return apiRequest(`/api/faculty/${id}`, { method: 'DELETE' });
}

export function fetchFdps({ search = '', categoryId = '' } = {}) {
  const params = new URLSearchParams();
  if (search.trim()) params.set('search', search.trim());
  if (categoryId) params.set('category_id', String(categoryId));
  const qs = params.toString();
  return apiRequest(`/api/fdps${qs ? `?${qs}` : ''}`);
}

export function createFdp(payload) {
  return apiRequest('/api/fdps', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateFdp(id, payload) {
  return apiRequest(`/api/fdps/${id}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export function deleteFdp(id) {
  return apiRequest(`/api/fdps/${id}`, { method: 'DELETE' });
}

export function fetchAttendance({ facultyId = '', fdpId = '' } = {}) {
  const params = new URLSearchParams();
  if (facultyId) params.set('faculty_id', String(facultyId));
  if (fdpId) params.set('fdp_id', String(fdpId));
  const qs = params.toString();
  return apiRequest(`/api/attendance${qs ? `?${qs}` : ''}`);
}

export function createAttendance(payload) {
  return apiRequest('/api/attendance', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteAttendance(id) {
  return apiRequest(`/api/attendance/${id}`, { method: 'DELETE' });
}

export function fetchSkillGaps(facultyId) {
  return apiRequest(`/api/skill-gaps/${facultyId}`);
}

export function fetchRecommendations(
  facultyId,
  { topK = 5, useLlm = true, includeExpired = false } = {}
) {
  return apiRequest(`/api/recommendations/${facultyId}`, {
    method: 'POST',
    body: JSON.stringify({
      top_k: topK,
      use_llm: useLlm,
      include_expired: includeExpired,
    }),
  });
}

export function fetchEmbeddingsStatus() {
  return apiRequest('/api/embeddings/status');
}

export function reindexEmbeddings(force = false) {
  return apiRequest('/api/embeddings/reindex', {
    method: 'POST',
    body: JSON.stringify({ force }),
  });
}

export function extractFacultyDocument({
  file = null,
  text = '',
  sourceKind = '',
  targetFacultyId = '',
}) {
  if (file) {
    const fd = new FormData();
    fd.append('file', file);
    if (sourceKind) fd.append('source_kind', sourceKind);
    if (targetFacultyId) fd.append('target_faculty_id', String(targetFacultyId));
    return apiUpload('/api/documents/extract-faculty', fd);
  }
  return apiRequest('/api/documents/extract-faculty', {
    method: 'POST',
    body: JSON.stringify({
      text,
      ...(sourceKind ? { source_kind: sourceKind } : {}),
      ...(targetFacultyId ? { target_faculty_id: Number(targetFacultyId) } : {}),
    }),
  });
}

export function extractFdpDocument({ file = null, text = '' }) {
  if (file) {
    const fd = new FormData();
    fd.append('file', file);
    return apiUpload('/api/documents/extract-fdp', fd);
  }
  return apiRequest('/api/documents/extract-fdp', {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
}

export function importLinkedinUrl({ linkedinUrl, targetFacultyId = '' }) {
  return apiRequest('/api/documents/import-linkedin-url', {
    method: 'POST',
    body: JSON.stringify({
      linkedin_url: linkedinUrl,
      ...(targetFacultyId ? { target_faculty_id: Number(targetFacultyId) } : {}),
    }),
  });
}

export function previewDataset({ file, datasetType }) {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('dataset_type', datasetType);
  return apiUpload('/api/datasets/preview', fd);
}

export function importDataset({
  datasetType,
  rows,
  columnMapping,
  filename,
  fileFormat,
  dryRun = false,
}) {
  return apiRequest('/api/datasets/import', {
    method: 'POST',
    body: JSON.stringify({
      dataset_type: datasetType,
      rows,
      column_mapping: columnMapping,
      filename,
      file_format: fileFormat,
      dry_run: dryRun,
    }),
  });
}

export function fetchImportHistory() {
  return apiRequest('/api/datasets/history');
}

export function getImportErrorCsvUrl(importId) {
  return `${API_BASE_URL}/api/datasets/history/${importId}/errors.csv`;
}

export function getExportCsvUrl(datasetType, mode = 'spreadsheet_safe') {
  const qs = new URLSearchParams({ mode }).toString();
  return `${API_BASE_URL}/api/datasets/export/${datasetType}?${qs}`;
}

export function getTemplateCsvUrl(datasetType) {
  return `${API_BASE_URL}/api/datasets/template/${datasetType}`;
}

export function loadDemoDataset() {
  return apiRequest('/api/datasets/demo/load', { method: 'POST' });
}

export function clearDemoDataset() {
  return apiRequest('/api/datasets/demo/clear', { method: 'POST' });
}

export function retryFdpVectorSync(fdpId) {
  return apiRequest(`/api/fdps/${fdpId}/retry-sync`, { method: 'POST' });
}

export function fetchExternalPresets() {
  return apiRequest('/api/external-fdps/presets');
}

export function fetchExternalSources() {
  return apiRequest('/api/external-fdps/sources');
}

export function createExternalSource(payload) {
  return apiRequest('/api/external-fdps/sources', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateExternalSource(sourceId, payload) {
  return apiRequest(`/api/external-fdps/sources/${sourceId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export function collectFromExternalSource(sourceId, url = '') {
  return apiRequest(`/api/external-fdps/sources/${sourceId}/collect`, {
    method: 'POST',
    body: JSON.stringify(url ? { url } : {}),
  });
}

export function collectFromAdminUrl(payload) {
  return apiRequest('/api/external-fdps/collect-url', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function stageExternalUpload({
  file,
  sourceName = 'Uploaded Brochure / Schedule',
  sourceId = '',
  registrationUrl = '',
  originalSourceUrl = '',
}) {
  const fd = new FormData();
  fd.append('file', file);
  if (sourceName) fd.append('source_name', sourceName);
  if (sourceId) fd.append('source_id', String(sourceId));
  if (registrationUrl) fd.append('registration_url', registrationUrl);
  if (originalSourceUrl) fd.append('original_source_url', originalSourceUrl);
  return apiUpload('/api/external-fdps/stage-upload', fd);
}

export function fetchStagedFdps({ reviewStatus = '', extractionStatus = '' } = {}) {
  const params = new URLSearchParams();
  if (reviewStatus) params.set('review_status', reviewStatus);
  if (extractionStatus) params.set('extraction_status', extractionStatus);
  const qs = params.toString();
  return apiRequest(`/api/external-fdps/staging${qs ? `?${qs}` : ''}`);
}

export function updateStagedFdp(stagingId, payload) {
  return apiRequest(`/api/external-fdps/staging/${stagingId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export function approveStagedFdp(stagingId, overrides = {}) {
  return apiRequest(`/api/external-fdps/staging/${stagingId}/approve`, {
    method: 'POST',
    body: JSON.stringify(overrides),
  });
}

export function rejectStagedFdp(stagingId) {
  return apiRequest(`/api/external-fdps/staging/${stagingId}/reject`, {
    method: 'POST',
  });
}

export function retryStagedExtraction(stagingId) {
  return apiRequest(`/api/external-fdps/staging/${stagingId}/retry-extraction`, {
    method: 'POST',
  });
}

export function retryStagedVectorSync(stagingId) {
  return apiRequest(`/api/external-fdps/staging/${stagingId}/retry-sync`, {
    method: 'POST',
  });
}
