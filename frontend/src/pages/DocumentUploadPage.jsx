import { useEffect, useState } from 'react';
import { ErrorBanner } from '../components/StatusBanner';
import { useAuth } from '../context/AuthContext';
import {
  confirmMergeFacultyProfile,
  createFaculty,
  createFdp,
  extractFacultyDocument,
  extractFdpDocument,
  fetchCategories,
  fetchFaculty,
  importLinkedinUrl,
} from '../services/api';

function listToCsv(items) {
  return Array.isArray(items) ? items.join(', ') : '';
}

function csvToList(text) {
  return String(text || '')
    .split(/[,;\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function DocumentUploadPage({ onSaved }) {
  const { user, isAdmin, refreshSession } = useAuth();
  const [docKind, setDocKind] = useState('faculty'); // 'faculty' | 'linkedin_pdf' | 'linkedin_url' | 'fdp'
  const [inputMode, setInputMode] = useState('file'); // 'file' | 'text'
  const [file, setFile] = useState(null);
  const [pastedText, setPastedText] = useState('');
  const [linkedinUrlInput, setLinkedinUrlInput] = useState('');

  const [categories, setCategories] = useState([]);
  const [facultyList, setFacultyList] = useState([]);
  const [targetFacultyId, setTargetFacultyId] = useState('');
  const [selectedMergeFields, setSelectedMergeFields] = useState({});
  const [mergeEdits, setMergeEdits] = useState({});

  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [saveSuccess, setSaveSuccess] = useState('');

  const [previewMeta, setPreviewMeta] = useState(null);
  const [facultyDraft, setFacultyDraft] = useState(null);
  const [fdpDraft, setFdpDraft] = useState(null);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    fetchCategories()
      .then((res) => setCategories(res.categories || []))
      .catch(() => {});
    fetchFaculty()
      .then((res) => setFacultyList(res.faculty || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!isAdmin && user?.faculty_id) {
      setTargetFacultyId(String(user.faculty_id));
    }
  }, [isAdmin, user?.faculty_id]);

  const resetPreview = () => {
    setPreviewMeta(null);
    setFacultyDraft(null);
    setFdpDraft(null);
    setSelectedMergeFields({});
    setMergeEdits({});
    setConfirmed(false);
    setSaveSuccess('');
  };

  const handleExtract = async (e) => {
    e.preventDefault();
    setError('');
    setSaveSuccess('');
    resetPreview();

    if (docKind !== 'linkedin_url') {
      if (inputMode === 'file' && !file) {
        setError('Please select a PDF, DOCX, DOC, or TXT file.');
        return;
      }
      if (inputMode === 'text' && pastedText.trim().length < 15) {
        setError('Please paste at least 15 characters of text to extract.');
        return;
      }
    } else if (!linkedinUrlInput.trim()) {
      setError('Please enter a valid LinkedIn profile URL (e.g. https://www.linkedin.com/in/username).');
      return;
    }

    setExtracting(true);
    try {
      const args = inputMode === 'file' ? { file } : { text: pastedText };
      if (docKind === 'faculty' || docKind === 'linkedin_pdf' || docKind === 'linkedin_url') {
        const res =
          docKind === 'linkedin_url'
            ? await importLinkedinUrl({
                linkedinUrl: linkedinUrlInput.trim(),
                targetFacultyId,
              })
            : await extractFacultyDocument({
                ...args,
                sourceKind: docKind === 'linkedin_pdf' ? 'linkedin_pdf' : '',
                targetFacultyId,
              });
        setPreviewMeta(res);
        const ex = res.extracted;
        if (Array.isArray(res.field_comparison)) {
          const initSel = {};
          const initEdits = {};
          res.field_comparison.forEach((row) => {
            initSel[row.field] = Boolean(
              row.has_extracted && (!row.current_value || (Array.isArray(row.current_value) && row.current_value.length === 0))
            );
            initEdits[row.field] = Array.isArray(row.extracted_value)
              ? listToCsv(row.extracted_value)
              : row.extracted_value || '';
          });
          setSelectedMergeFields(initSel);
          setMergeEdits(initEdits);
        } else {
          const generatedCode = `FAC-${Date.now().toString().slice(-5)}`;
          setFacultyDraft({
            faculty_code: generatedCode,
            name: ex.name || (!isAdmin ? user?.name || '' : ''),
            email: ex.email || (!isAdmin ? user?.email || '' : ''),
            linkedin_url: ex.linkedin_url || '',
            department: ex.department || '',
            designation: ex.designation || 'Assistant Professor',
            qualifications: ex.qualifications || '',
            subjects_text: listToCsv(ex.subjects_taught),
            research_text: listToCsv(ex.research_interests),
            skills_summary: listToCsv(ex.technical_skills),
            experience_summary: ex.experience_summary || '',
            publications_summary: ex.publications_summary || '',
            previous_fdps_attended: ex.previous_fdps_attended || [],
          });
        }
      } else {
        const res = await extractFdpDocument(args);
        setPreviewMeta(res);
        const ex = res.extracted;
        setFdpDraft({
          fdp_code: `FDP-${Date.now().toString().slice(-5)}`,
          title: ex.title || '',
          description: ex.description || '',
          primary_category_id: ex.primary_category_id
            ? String(ex.primary_category_id)
            : categories[0]
            ? String(categories[0].id)
            : '',
          organizer: ex.organizer || '',
          start_date: ex.start_date || '',
          end_date: ex.end_date || '',
          duration_hours: ex.duration_hours || 30,
          mode: ex.mode || 'Online',
          topics_text: listToCsv(ex.topics),
        });
      }
    } catch (err) {
      setError(err.message || 'Document extraction failed.');
    } finally {
      setExtracting(false);
    }
  };

  const handleSaveFaculty = async (e) => {
    e.preventDefault();
    if (!confirmed) {
      setError('Please check the confirmation box after verifying all extracted fields.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const res = await createFaculty({
        faculty_code: facultyDraft.faculty_code.trim(),
        name: facultyDraft.name.trim(),
        email: facultyDraft.email.trim() || null,
        linkedin_url: (facultyDraft.linkedin_url || '').trim() || null,
        department: facultyDraft.department.trim(),
        designation: facultyDraft.designation.trim(),
        qualifications: facultyDraft.qualifications.trim() || null,
        skills_summary: facultyDraft.skills_summary.trim() || null,
        experience_summary: facultyDraft.experience_summary.trim() || null,
        publications_summary: facultyDraft.publications_summary.trim() || null,
        subjects: csvToList(facultyDraft.subjects_text),
        research_interests: csvToList(facultyDraft.research_text),
        source_type: previewMeta.source_type,
        source_filename: previewMeta.source_filename,
        is_synthetic: false,
      });
      setSaveSuccess(
        `Verified faculty profile saved: ${res.faculty.name} (${res.faculty.faculty_code}).`
      );
      setFacultyDraft(null);
      setPreviewMeta(null);
      setConfirmed(false);
      await refreshSession();
      if (onSaved) onSaved('faculty');
      fetchFaculty().then((r) => setFacultyList(r.faculty || [])).catch(() => {});
    } catch (err) {
      setError(err.message || 'Failed to save faculty profile.');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmMerge = async (e) => {
    e.preventDefault();
    if (!confirmed) {
      setError('Please check the confirmation box before updating the existing faculty profile.');
      return;
    }
    const chosenFields = Object.entries(selectedMergeFields)
      .filter(([, checked]) => Boolean(checked))
      .map(([field]) => field);
    if (chosenFields.length === 0) {
      setError('Select at least one extracted field to update, or click Discard.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const valuesPayload = {};
      chosenFields.forEach((field) => {
        if (field === 'subjects' || field === 'research_interests') {
          valuesPayload[field] = csvToList(mergeEdits[field] || '');
        } else {
          valuesPayload[field] = (mergeEdits[field] || '').trim() || null;
        }
      });
      const res = await confirmMergeFacultyProfile(previewMeta.target_faculty.id, {
        confirmed: true,
        selected_fields: chosenFields,
        values: valuesPayload,
        source_type: previewMeta.source_type,
        source_filename: previewMeta.source_filename,
      });
      setSaveSuccess(
        `Updated ${res.updated_fields.join(', ')} on ${res.faculty.name}. Unselected existing fields were preserved.`
      );
      resetPreview();
      await refreshSession();
      if (onSaved) onSaved('faculty');
      fetchFaculty().then((r) => setFacultyList(r.faculty || [])).catch(() => {});
    } catch (err) {
      setError(err.message || 'Failed to merge selected profile fields.');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveFdp = async (e) => {
    e.preventDefault();
    if (!confirmed) {
      setError('Please check the confirmation box after verifying all extracted FDP fields.');
      return;
    }
    if (fdpDraft.end_date < fdpDraft.start_date) {
      setError('End date cannot be earlier than start date.');
      return;
    }
    if (!fdpDraft.primary_category_id) {
      setError('Please select a primary skill category.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const res = await createFdp({
        fdp_code: fdpDraft.fdp_code.trim(),
        title: fdpDraft.title.trim(),
        description: fdpDraft.description.trim(),
        primary_category_id: Number(fdpDraft.primary_category_id),
        organizer: fdpDraft.organizer.trim(),
        start_date: fdpDraft.start_date,
        end_date: fdpDraft.end_date,
        duration_hours: Number(fdpDraft.duration_hours),
        mode: fdpDraft.mode,
        topics: fdpDraft.topics_text.trim(),
        source_type: previewMeta.source_type,
        source_filename: previewMeta.source_filename,
        is_synthetic: false,
      });
      setSaveSuccess(
        `Verified FDP saved & synced to ChromaDB: ${res.fdp.title} (${res.fdp.fdp_code}).`
      );
      setFdpDraft(null);
      setPreviewMeta(null);
      setConfirmed(false);
      if (onSaved) onSaved('fdps');
    } catch (err) {
      setError(err.message || 'Failed to save FDP program.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          Upload Faculty Resume or FDP Document
        </h2>
        <p className="text-sm text-slate-600">
          Upload a PDF, DOCX, DOC, or TXT file (or paste text). AI extracts structured fields for your review — nothing is saved until you verify and confirm.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}

      {saveSuccess && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          {saveSuccess}
        </div>
      )}

      <form
        onSubmit={handleExtract}
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4"
      >
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => {
              setDocKind('faculty');
              resetPreview();
            }}
            className={`rounded-lg px-4 py-2 text-xs font-semibold ${
              docKind === 'faculty'
                ? 'bg-indigo-600 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Faculty Resume / Profile Text
          </button>
          <button
            type="button"
            onClick={() => {
              setDocKind('linkedin_pdf');
              setInputMode('file');
              resetPreview();
            }}
            className={`rounded-lg px-4 py-2 text-xs font-semibold ${
              docKind === 'linkedin_pdf'
                ? 'bg-sky-700 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            LinkedIn Profile PDF (Owner Download)
          </button>
          <button
            type="button"
            onClick={() => {
              setDocKind('linkedin_url');
              resetPreview();
            }}
            className={`rounded-lg px-4 py-2 text-xs font-semibold ${
              docKind === 'linkedin_url'
                ? 'bg-sky-800 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Import from LinkedIn URL
          </button>
          {isAdmin && (
            <button
              type="button"
              onClick={() => {
                setDocKind('fdp');
                resetPreview();
              }}
              className={`rounded-lg px-4 py-2 text-xs font-semibold ${
                docKind === 'fdp'
                  ? 'bg-indigo-600 text-white'
                  : 'border border-slate-300 bg-white text-slate-700'
              }`}
            >
              FDP Brochure / Document / Text
            </button>
          )}
        </div>

        {(docKind === 'faculty' || docKind === 'linkedin_pdf' || docKind === 'linkedin_url') && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2">
            {docKind === 'linkedin_pdf' && (
              <p className="text-xs text-sky-900">
                Upload a LinkedIn profile PDF exported by the profile owner (LinkedIn → Resources / More → Save to PDF). No automated scraping or login bypass is ever performed.
              </p>
            )}
            {docKind === 'linkedin_url' && (
              <p className="text-xs text-sky-900">
                Validate a LinkedIn profile URL cleanly. LinkedIn pages are never scraped; if permitted API retrieval is unavailable, you can save the validated URL directly or upload the owner-downloaded LinkedIn PDF.
              </p>
            )}
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs font-semibold text-slate-700">
                Destination:
              </label>
              <select
                value={targetFacultyId}
                onChange={(e) => {
                  setTargetFacultyId(e.target.value);
                  resetPreview();
                }}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
              >
                {(isAdmin || !user?.faculty_id) && (
                  <option value="">Create New Faculty Profile</option>
                )}
                {facultyList.map((f) => (
                  <option key={f.id} value={f.id}>
                    Merge into Existing: {f.name} ({f.faculty_code})
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {docKind === 'linkedin_url' ? (
          <div className="space-y-2">
            <label className="block text-xs font-semibold text-slate-700">
              LinkedIn Profile URL *
            </label>
            <input
              type="url"
              value={linkedinUrlInput}
              onChange={(e) => setLinkedinUrlInput(e.target.value)}
              placeholder="https://www.linkedin.com/in/username"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        ) : (
          <>
            <div className="flex gap-4 text-xs font-medium text-slate-700">
              <label className="flex items-center gap-1.5">
                <input
                  type="radio"
                  checked={inputMode === 'file'}
                  onChange={() => setInputMode('file')}
                />
                Upload Document (.pdf, .docx, .doc, .txt)
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="radio"
                  checked={inputMode === 'text'}
                  onChange={() => setInputMode('text')}
                />
                Paste Text Directly
              </label>
            </div>

            {inputMode === 'file' ? (
              <div className="space-y-1.5">
                <input
                  type="file"
                  accept=".pdf,.docx,.doc,.txt"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  className="text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-slate-700 hover:file:bg-slate-200"
                />
                <p className="text-[11px] text-slate-500">
                  Max 10 MB. Uploaded files are processed in a temporary directory and deleted immediately after extraction. Scanned image-only PDFs are detected automatically.
                </p>
              </div>
            ) : (
              <textarea
                rows={6}
                value={pastedText}
                onChange={(e) => setPastedText(e.target.value)}
                placeholder={
                  docKind === 'faculty'
                    ? 'Paste faculty resume, bio, subjects taught, qualifications, research interests, and skills...'
                    : 'Paste FDP brochure text, title, organizer, dates, duration, topics, and overview...'
                }
                className="w-full rounded-lg border border-slate-300 p-3 text-sm focus:border-indigo-500 focus:outline-none"
              />
            )}
          </>
        )}

        <button
          type="submit"
          disabled={extracting}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {extracting
            ? 'Checking...'
            : docKind === 'linkedin_url'
            ? 'Validate URL & Preview'
            : 'Extract & Preview Fields'}
        </button>
      </form>

      {/* Warnings & Human Verification Form */}
      {previewMeta && (
        <div className="rounded-xl border border-indigo-200 bg-white p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
            <div>
              <h3 className="text-base font-semibold text-slate-900">
                Verify Extracted Information Before Saving
              </h3>
              <p className="text-xs text-slate-600">{previewMeta.status_message}</p>
            </div>
            <span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 border border-amber-200">
              Not Saved Yet — Review Required
            </span>
          </div>

          <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
            {previewMeta.disclaimer}
          </div>

          {previewMeta.extraction_warnings?.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <p className="font-semibold">Extraction Warnings:</p>
              <ul className="mt-1 list-disc pl-5 space-y-0.5">
                {previewMeta.extraction_warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {previewMeta.duplicate_matches?.length > 0 && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
              <p className="font-semibold">Potential Duplicate Faculty Found:</p>
              <ul className="mt-1 list-disc pl-5">
                {previewMeta.duplicate_matches.map((d) => (
                  <li key={d.id}>
                    {d.name} ({d.faculty_code}) — {d.department} (matched on{' '}
                    {d.match_reason})
                  </li>
                ))}
              </ul>
            </div>
          )}

          {previewMeta.fallback_instructions && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 space-y-2">
              <p className="font-semibold">
                {previewMeta.retrieval_status === 'oidc_basic_identity_only'
                  ? 'Partial Profile Only (LinkedIn OpenID Connect):'
                  : 'Automatic Profile Retrieval Unavailable — PDF Fallback Recommended:'}
              </p>
              <p>{previewMeta.fallback_instructions}</p>
              <button
                type="button"
                onClick={() => {
                  setDocKind('linkedin_pdf');
                  setInputMode('file');
                  resetPreview();
                }}
                className="rounded bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800"
              >
                Upload LinkedIn Profile PDF Instead →
              </button>
            </div>
          )}

          {(docKind === 'faculty' || docKind === 'linkedin_pdf' || docKind === 'linkedin_url') &&
            previewMeta.field_comparison &&
            previewMeta.target_faculty && (
              <form onSubmit={handleConfirmMerge} className="space-y-4">
                <div className="rounded-lg border border-indigo-200 bg-indigo-50/50 p-3 text-xs text-indigo-900">
                  Side-by-side update for{' '}
                  <strong>
                    {previewMeta.target_faculty.name} ({previewMeta.target_faculty.faculty_code})
                  </strong>
                  . Only checked fields will be updated; all unchecked existing fields remain preserved.
                </div>

                <div className="overflow-x-auto rounded-lg border border-slate-200">
                  <table className="min-w-full divide-y divide-slate-200 text-xs">
                    <thead className="bg-slate-50 text-left font-semibold text-slate-700">
                      <tr>
                        <th className="px-3 py-2">Update?</th>
                        <th className="px-3 py-2">Field</th>
                        <th className="px-3 py-2">Current Saved Value</th>
                        <th className="px-3 py-2">Extracted Value (Editable)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {previewMeta.field_comparison.map((row) => (
                        <tr key={row.field}>
                          <td className="px-3 py-2 align-top">
                            <input
                              type="checkbox"
                              checked={Boolean(selectedMergeFields[row.field])}
                              onChange={(e) =>
                                setSelectedMergeFields({
                                  ...selectedMergeFields,
                                  [row.field]: e.target.checked,
                                })
                              }
                            />
                          </td>
                          <td className="px-3 py-2 align-top font-semibold text-slate-800">
                            {row.label}
                          </td>
                          <td className="px-3 py-2 align-top text-slate-600">
                            {Array.isArray(row.current_value)
                              ? row.current_value.join(', ') || '—'
                              : row.current_value || '—'}
                          </td>
                          <td className="px-3 py-2 align-top">
                            <input
                              type="text"
                              value={mergeEdits[row.field] ?? ''}
                              onChange={(e) =>
                                setMergeEdits({
                                  ...mergeEdits,
                                  [row.field]: e.target.value,
                                })
                              }
                              placeholder="No extracted value"
                              className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <label className="flex items-center gap-2 text-xs font-medium text-slate-800">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  I confirm updating ONLY the checked fields above and preserving all unchecked existing data.
                </label>

                <div className="flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={resetPreview}
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700"
                  >
                    Discard
                  </button>
                  <button
                    type="submit"
                    disabled={saving || !confirmed}
                    className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    {saving ? 'Updating...' : 'Apply Confirmed Updates'}
                  </button>
                </div>
              </form>
            )}

          {(docKind === 'faculty' || docKind === 'linkedin_pdf' || docKind === 'linkedin_url') && facultyDraft && (
            <form onSubmit={handleSaveFaculty} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Faculty Code *
                  </label>
                  <input
                    type="text"
                    required
                    value={facultyDraft.faculty_code}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        faculty_code: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Full Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={facultyDraft.name}
                    onChange={(e) =>
                      setFacultyDraft({ ...facultyDraft, name: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Email
                  </label>
                  <input
                    type="email"
                    value={facultyDraft.email}
                    onChange={(e) =>
                      setFacultyDraft({ ...facultyDraft, email: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    LinkedIn URL
                  </label>
                  <input
                    type="url"
                    value={facultyDraft.linkedin_url || ''}
                    onChange={(e) =>
                      setFacultyDraft({ ...facultyDraft, linkedin_url: e.target.value })
                    }
                    placeholder="https://www.linkedin.com/in/username"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Department *
                  </label>
                  <input
                    type="text"
                    required
                    value={facultyDraft.department}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        department: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Designation *
                  </label>
                  <input
                    type="text"
                    required
                    value={facultyDraft.designation}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        designation: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Qualifications
                  </label>
                  <input
                    type="text"
                    value={facultyDraft.qualifications}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        qualifications: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Subjects Taught (comma-separated)
                  </label>
                  <input
                    type="text"
                    value={facultyDraft.subjects_text}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        subjects_text: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Research Interests (comma-separated)
                  </label>
                  <input
                    type="text"
                    value={facultyDraft.research_text}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        research_text: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Technical Skills
                  </label>
                  <input
                    type="text"
                    value={facultyDraft.skills_summary}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        skills_summary: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Experience &amp; Projects
                  </label>
                  <textarea
                    rows={2}
                    value={facultyDraft.experience_summary}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        experience_summary: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Publications
                  </label>
                  <textarea
                    rows={2}
                    value={facultyDraft.publications_summary}
                    onChange={(e) =>
                      setFacultyDraft({
                        ...facultyDraft,
                        publications_summary: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              {facultyDraft.previous_fdps_attended?.length > 0 && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                  <p className="font-semibold">
                    FDPs Explicitly Mentioned in Document (record via Attendance page after matching catalogue FDPs):
                  </p>
                  <ul className="mt-1 list-disc pl-5">
                    {facultyDraft.previous_fdps_attended.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}

              <label className="flex items-center gap-2 text-xs font-medium text-slate-800">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                I have reviewed and verified all extracted fields above before saving to SQLite.
              </label>

              <div className="flex justify-end gap-3">
                <button
                  type="button"
                  onClick={resetPreview}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700"
                >
                  Discard
                </button>
                <button
                  type="submit"
                  disabled={saving || !confirmed}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {saving ? 'Saving...' : 'Confirm & Save Faculty Profile'}
                </button>
              </div>
            </form>
          )}

          {docKind === 'fdp' && fdpDraft && (
            <form onSubmit={handleSaveFdp} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    FDP Code *
                  </label>
                  <input
                    type="text"
                    required
                    value={fdpDraft.fdp_code}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, fdp_code: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Organizer *
                  </label>
                  <input
                    type="text"
                    required
                    value={fdpDraft.organizer}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, organizer: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    FDP Title *
                  </label>
                  <input
                    type="text"
                    required
                    value={fdpDraft.title}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, title: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Primary Skill Category *
                  </label>
                  <select
                    required
                    value={fdpDraft.primary_category_id}
                    onChange={(e) =>
                      setFdpDraft({
                        ...fdpDraft,
                        primary_category_id: e.target.value,
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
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
                      value={fdpDraft.mode}
                      onChange={(e) =>
                        setFdpDraft({ ...fdpDraft, mode: e.target.value })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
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
                      value={fdpDraft.duration_hours}
                      onChange={(e) =>
                        setFdpDraft({
                          ...fdpDraft,
                          duration_hours: e.target.value,
                        })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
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
                    value={fdpDraft.start_date}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, start_date: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    End Date *
                  </label>
                  <input
                    type="date"
                    required
                    value={fdpDraft.end_date}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, end_date: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Topics Covered *
                  </label>
                  <input
                    type="text"
                    required
                    value={fdpDraft.topics_text}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, topics_text: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Description *
                  </label>
                  <textarea
                    rows={3}
                    required
                    value={fdpDraft.description}
                    onChange={(e) =>
                      setFdpDraft({ ...fdpDraft, description: e.target.value })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 text-xs font-medium text-slate-800">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                I have reviewed and verified all extracted FDP fields before saving to SQLite and ChromaDB.
              </label>

              <div className="flex justify-end gap-3">
                <button
                  type="button"
                  onClick={resetPreview}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700"
                >
                  Discard
                </button>
                <button
                  type="submit"
                  disabled={saving || !confirmed}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {saving ? 'Saving...' : 'Confirm & Save FDP Program'}
                </button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
