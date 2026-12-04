-- CA-303: expiring source previews. preview_id is a random opaque token.
-- evidence_json holds exact evidence references (document_id, source_revision,
-- page, chunk_id), not excerpt text; text is re-read from the stored chunk.

CREATE TABLE previews (
    preview_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    document_id TEXT,
    question TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    invalidated_at TEXT
);

CREATE INDEX previews_expires_at ON previews (expires_at);
CREATE INDEX previews_account ON previews (account_id);
