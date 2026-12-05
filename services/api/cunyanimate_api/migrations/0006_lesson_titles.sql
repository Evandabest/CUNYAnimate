-- CA-708: lessons keep the question that made them and a student-editable title.
ALTER TABLE videos ADD COLUMN question TEXT;
ALTER TABLE videos ADD COLUMN title TEXT;

UPDATE videos SET question = (
    SELECT json_extract(s.approved_evidence_json, '$.question')
    FROM evidence_snapshots s WHERE s.snapshot_id = videos.snapshot_id
) WHERE question IS NULL;
