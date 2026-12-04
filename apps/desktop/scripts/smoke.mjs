import { spawnSync } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import electron from 'electron';
import { pilotSelection } from '../src/main/brightspace-pilot.mts';

const brightspace = process.argv.includes('--brightspace');
const selection = process.argv.slice(2).filter(argument => argument !== '--brightspace');
if (brightspace && (selection.length !== 2 || !pilotSelection(selection))) {
  console.error('Provide the approved PDF selection using --course-id=<id> and --document-id=<id>.');
  process.exit(1);
}
const scenarios = [
  'ready', 'empty', 'course-error', 'document-error', 'slow-documents',
  'expired', 'denied', 'unavailable', 'submit-error', 'preview-empty', 'preview-stale',
];
const runs = brightspace
  ? [{ name: 'Brightspace', args: ['--brightspace-smoke', ...selection] }]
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
    if (result.error) {
      if (!brightspace) throw result.error;
      const reason = result.error.code === 'ETIMEDOUT' ? 'timed out' : 'could not start';
      throw new Error(`Brightspace smoke ${reason}.`);
    }
    if (result.status !== 0) throw new Error(`${name} smoke check failed.`);
  } finally {
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}
