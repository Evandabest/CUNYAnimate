-- CA-712: notes and a quiz kept per lesson; they go with the lesson.
CREATE TABLE study_materials (
    video_id TEXT NOT NULL REFERENCES videos (video_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('notes', 'quiz')),
    body_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (video_id, kind)
);
