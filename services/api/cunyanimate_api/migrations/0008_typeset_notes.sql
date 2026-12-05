-- CA-716: notes keep their typeset PDF (compiled from LaTeX on this device) when there is one.
ALTER TABLE study_materials ADD COLUMN pdf BLOB;
