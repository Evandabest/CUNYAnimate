import { spawnSync } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import electron from 'electron';

const brightspace = process.argv.includes('--brightspace');
const scenarios = [
  'ready', 'empty', 'course-error', 'document-error', 'slow-documents',
  'expired', 'denied', 'unavailable', 'submit-error', 'preview-empty', 'preview-stale',
];
const runs = brightspace
  ? [{ name: 'Brightspace', args: ['--brightspace-smoke'] }]
  : [
      ...scenarios.map((scenario) => ({ name: `Desktop workspace (${scenario})`, args: ['--smoke', `--workspace-fixture=${scenario}`] })),
      ...['connection', 'restore'].map((scenario) => ({ name: `Brightspace browsing (${scenario})`, args: [`--browsing-smoke=${scenario}`] })),
    ];

for (const { name, args } of runs) {
  const profile = await mkdtemp(join(tmpdir(), 'cunyanimate-smoke-'));
  try {
    const result = spawnSync(electron, ['.', ...args], {
      env: { ...process.env, CUNYANIMATE_SMOKE_PROFILE: profile },
      stdio: 'inherit',
      timeout: brightspace ? 10 * 60_000 : 30_000,
    });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`${name} smoke check failed.`);
  } finally {
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
