-- CA-403: durable generation jobs, approved evidence snapshots, published videos.
-- Paths in videos are relative to the private media directory. Error columns
-- hold a stable code and a fixed safe message, never worker text or paths.

CREATE TABLE evidence_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    preview_id TEXT NOT NULL,
    approved_evidence_json TEXT NOT NULL,
    origin_links_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    preview_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES evidence_snapshots (snapshot_id),
    state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'completed', 'failed', 'canceled')),
    stage TEXT CHECK (stage IS NULL OR stage IN ('planning', 'synthesis', 'rendering', 'validation')),
    stage_detail TEXT CHECK (stage_detail IS NULL OR stage_detail IN
        ('planning', 'synthesis', 'timing', 'rendering', 'validation')),
    attempt INTEGER NOT NULL DEFAULT 1,
    parent_job_id TEXT REFERENCES jobs (job_id),
    error_code TEXT,
    error_message TEXT,
    cancel_reason TEXT,
    claim_token TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX jobs_account ON jobs (account_id);
CREATE INDEX jobs_state_created ON jobs (state, created_at);

CREATE TABLE job_stage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs (job_id),
    stage_detail TEXT NOT NULL,
    at TEXT NOT NULL
);

CREATE INDEX job_stage_log_job ON job_stage_log (job_id, id);

CREATE TABLE videos (
    video_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs (job_id),
    snapshot_id TEXT NOT NULL REFERENCES evidence_snapshots (snapshot_id),
    duration_seconds REAL NOT NULL,
    video_path TEXT NOT NULL,
    captions_path TEXT NOT NULL,
    source_path TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    deletion_state TEXT NOT NULL DEFAULT 'active' CHECK (deletion_state IN ('active', 'deleting')),
    created_at TEXT NOT NULL
);

CREATE INDEX videos_account ON videos (account_id, created_at);
