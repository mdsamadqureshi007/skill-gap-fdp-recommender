-- Normalized SQLite3 Schema for Skill Gap and FDP Recommender
-- Foreign key enforcement is enabled per connection via PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS skill_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    parent_domain TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS faculty (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    email TEXT UNIQUE,
    department TEXT NOT NULL,
    designation TEXT NOT NULL,
    linkedin_url TEXT,
    qualifications TEXT,
    skills_summary TEXT,
    experience_summary TEXT,
    publications_summary TEXT,
    source_type TEXT NOT NULL DEFAULT 'manual',
    source_filename TEXT,
    registration_url TEXT,
    source_name TEXT,
    source_url TEXT,
    external_source_id TEXT,
    extracted_at TEXT,
    last_verified_at TEXT,
    vector_sync_status TEXT NOT NULL DEFAULT 'synced' CHECK (vector_sync_status IN ('synced', 'pending', 'failed')),
    vector_sync_error TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0 CHECK (is_synthetic IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    department TEXT NOT NULL DEFAULT 'General',
    category_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (category_id) REFERENCES skill_categories(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS faculty_subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    assigned_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (faculty_id, subject_id),
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS research_interests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    category_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (category_id) REFERENCES skill_categories(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS faculty_research_interests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_id INTEGER NOT NULL,
    research_interest_id INTEGER NOT NULL,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (faculty_id, research_interest_id),
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE CASCADE,
    FOREIGN KEY (research_interest_id) REFERENCES research_interests(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS fdps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fdp_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    primary_category_id INTEGER NOT NULL,
    organizer TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    duration_hours INTEGER NOT NULL CHECK (duration_hours > 0),
    mode TEXT NOT NULL DEFAULT 'Online' CHECK (mode IN ('Online', 'Offline', 'Hybrid')),
    topics TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'manual',
    source_filename TEXT,
    registration_url TEXT,
    source_name TEXT,
    source_url TEXT,
    external_source_id TEXT,
    extracted_at TEXT,
    last_verified_at TEXT,
    vector_sync_status TEXT NOT NULL DEFAULT 'synced' CHECK (vector_sync_status IN ('synced', 'pending', 'failed')),
    vector_sync_error TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0 CHECK (is_synthetic IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (primary_category_id) REFERENCES skill_categories(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS fdp_skill_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fdp_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    relevance_weight REAL NOT NULL DEFAULT 1.0 CHECK (relevance_weight > 0.0 AND relevance_weight <= 1.0),
    UNIQUE (fdp_id, category_id),
    FOREIGN KEY (fdp_id) REFERENCES fdps(id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES skill_categories(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_id INTEGER NOT NULL,
    fdp_id INTEGER NOT NULL,
    attended_date TEXT NOT NULL,
    completion_status TEXT NOT NULL DEFAULT 'Completed' CHECK (completion_status IN ('Completed', 'In Progress', 'Certified')),
    certificate_ref TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (faculty_id, fdp_id),
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE CASCADE,
    FOREIGN KEY (fdp_id) REFERENCES fdps(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS import_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_type TEXT NOT NULL CHECK (dataset_type IN ('faculty', 'fdps', 'attendance', 'demo_sample')),
    filename TEXT NOT NULL,
    file_format TEXT NOT NULL,
    total_rows INTEGER NOT NULL DEFAULT 0,
    imported_count INTEGER NOT NULL DEFAULT 0,
    skipped_duplicates INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    error_report_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS faculty_profile_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    faculty_id INTEGER NOT NULL,
    updated_fields_json TEXT NOT NULL DEFAULT '[]',
    source_type TEXT NOT NULL DEFAULT 'manual',
    source_filename TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS external_fdp_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('official_api', 'rss_feed', 'public_webpage', 'manual_upload', 'admin_url')),
    base_url TEXT,
    feed_url TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    auto_extract_permitted INTEGER NOT NULL DEFAULT 0 CHECK (auto_extract_permitted IN (0, 1)),
    permission_note TEXT,
    last_checked_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'never_run',
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS external_fdp_staging (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER,
    external_source_item_id TEXT,
    source_name TEXT NOT NULL,
    original_source_url TEXT,
    registration_url TEXT,
    title TEXT,
    organizer TEXT,
    description TEXT,
    topics TEXT,
    primary_category_id INTEGER,
    suggested_categories_json TEXT NOT NULL DEFAULT '[]',
    start_date TEXT,
    end_date TEXT,
    duration_hours INTEGER,
    mode TEXT CHECK (mode IS NULL OR mode IN ('Online', 'Offline', 'Hybrid')),
    extraction_method TEXT NOT NULL DEFAULT 'manual_upload',
    extraction_status TEXT NOT NULL DEFAULT 'pending' CHECK (extraction_status IN ('pending', 'successful', 'failed')),
    review_status TEXT NOT NULL DEFAULT 'pending_review' CHECK (review_status IN ('pending_review', 'approved', 'rejected')),
    vector_sync_status TEXT NOT NULL DEFAULT 'not_indexed' CHECK (vector_sync_status IN ('not_indexed', 'synced', 'pending', 'failed')),
    vector_sync_error TEXT,
    extraction_error TEXT,
    duplicate_of_fdp_id INTEGER,
    duplicate_staging_id INTEGER,
    duplicate_status TEXT NOT NULL DEFAULT 'none' CHECK (duplicate_status IN ('none', 'catalogue_duplicate', 'staging_pending_duplicate', 'staging_rejected_duplicate')),
    duplicate_reason TEXT,
    raw_payload_json TEXT NOT NULL DEFAULT '{}',
    extracted_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_verified_at TEXT,
    reviewed_at TEXT,
    approved_fdp_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (source_id) REFERENCES external_fdp_sources(id) ON DELETE SET NULL,
    FOREIGN KEY (primary_category_id) REFERENCES skill_categories(id) ON DELETE SET NULL,
    FOREIGN KEY (duplicate_of_fdp_id) REFERENCES fdps(id) ON DELETE SET NULL,
    FOREIGN KEY (approved_fdp_id) REFERENCES fdps(id) ON DELETE SET NULL
);

-- Indexes for common joins and filters
CREATE INDEX IF NOT EXISTS idx_faculty_department ON faculty(department);
CREATE INDEX IF NOT EXISTS idx_import_history_created ON import_history(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_subjects_category ON subjects(category_id);
CREATE INDEX IF NOT EXISTS idx_faculty_subjects_faculty ON faculty_subjects(faculty_id);
CREATE INDEX IF NOT EXISTS idx_faculty_subjects_subject ON faculty_subjects(subject_id);
CREATE INDEX IF NOT EXISTS idx_research_category ON research_interests(category_id);
CREATE INDEX IF NOT EXISTS idx_faculty_research_faculty ON faculty_research_interests(faculty_id);
CREATE INDEX IF NOT EXISTS idx_faculty_research_interest ON faculty_research_interests(research_interest_id);
CREATE INDEX IF NOT EXISTS idx_fdps_primary_category ON fdps(primary_category_id);
CREATE INDEX IF NOT EXISTS idx_fdps_start_date ON fdps(start_date);
CREATE INDEX IF NOT EXISTS idx_fdp_categories_fdp ON fdp_skill_categories(fdp_id);
CREATE INDEX IF NOT EXISTS idx_fdp_categories_category ON fdp_skill_categories(category_id);
CREATE INDEX IF NOT EXISTS idx_attendance_faculty ON attendance(faculty_id);
CREATE INDEX IF NOT EXISTS idx_attendance_fdp ON attendance(fdp_id);
CREATE INDEX IF NOT EXISTS idx_faculty_updates_faculty ON faculty_profile_updates(faculty_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_external_staging_status ON external_fdp_staging(review_status, extraction_status);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'faculty' CHECK (role IN ('admin', 'faculty')),
    faculty_id INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_login_at TEXT,
    FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS auth_revoked_tokens (
    jti TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_faculty_id ON users(faculty_id);
CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON auth_revoked_tokens(expires_at);
