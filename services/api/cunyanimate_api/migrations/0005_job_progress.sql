-- CA-707: overall job progress from 0 to 1, written by the job manager from the
-- worker's stage and its progress within that stage. NULL for jobs from earlier versions.
ALTER TABLE jobs ADD COLUMN progress REAL;
