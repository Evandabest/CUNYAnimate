import { spawnSync } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import electron from 'electron';

const scenarios = ['ready', 'empty', 'course-error', 'document-error', 'slow-documents', 'expired', 'denied', 'unavailable', 'submit-error'];
for (const scenario of scenarios) {
  const profile = await mkdtemp(join(tmpdir(), 'cunyanimate-smoke-'));
  try {
    const result = spawnSync(electron, ['.', '--smoke', `--workspace-fixture=${scenario}`], {
      env: { ...process.env, CUNYANIMATE_SMOKE_PROFILE: profile },
      stdio: 'inherit',
      timeout: 30_000,
    });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`Desktop smoke scenario ${scenario} failed.`);
  } finally {
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
