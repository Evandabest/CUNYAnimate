import { spawnSync } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import electron from 'electron';

const brightspace = process.argv.includes('--brightspace');
const profile = await mkdtemp(join(tmpdir(), 'cunyanimate-smoke-'));
try {
  const result = spawnSync(electron, ['.', brightspace ? '--brightspace-smoke' : '--smoke'], {
    env: { ...process.env, CUNYANIMATE_SMOKE_PROFILE: profile },
    stdio: 'inherit',
    timeout: brightspace ? 10 * 60_000 : 30_000,
  });
  if (result.error) throw result.error;
  process.exitCode = result.status ?? 1;
} finally {
  await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
}
