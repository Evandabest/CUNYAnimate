-- CA-203: PDF documents, revisions, chunks and the FTS5 index.
-- Uniqueness: one document row per (account, course, document); one revision
-- row per (document row, source_revision). Together this scopes every revision
-- by account, course, document and revision.

CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source_link TEXT NOT NULL,
    active_revision_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (account_id, course_id, document_id)
);

CREATE TABLE revisions (
    id INTEGER PRIMARY KEY,
    document_pk INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_revision TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    page_count INTEGER NOT NULL,
    chunk_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (document_pk, source_revision)
);

CREATE TABLE chunks (
    id INTEGER PRIMARY KEY,
    revision_pk INTEGER NOT NULL REFERENCES revisions(id) ON DELETE CASCADE,
    page INTEGER NOT NULL CHECK (page >= 1),
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    text TEXT NOT NULL,
    UNIQUE (revision_pk, page, chunk_index)
);

-- External-content FTS5 table: its rowid IS chunks.id, so every full-text row
-- maps to exactly one source chunk. Triggers keep the two in step.
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    text,
    content='chunks',
    content_rowid='id'
);

CREATE TRIGGER chunks_fts_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;

CREATE TRIGGER chunks_fts_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
