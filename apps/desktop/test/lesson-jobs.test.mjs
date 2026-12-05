import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readLessonJob } from '../src/main/lesson-jobs.mts';

const job = { contract_version: '1.0.0', job_id: 'job-1', state: 'running', stage: 'rendering', attempt: 1, updated_at: '2026-12-05T00:00:00Z' };

test('job progress is read, clamped, and optional (CA-707)', () => {
  assert.equal(readLessonJob({ ...job, progress: 0.42 }).progress, 0.42);
  assert.equal(readLessonJob({ ...job, progress: 3 }).progress, 1);
  assert.equal(readLessonJob({ ...job, progress: 'half' }).progress, undefined);
  assert.equal('progress' in readLessonJob(job), false);
});
