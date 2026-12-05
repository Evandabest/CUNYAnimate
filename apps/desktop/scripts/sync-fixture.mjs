import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { mkdir, mkdtemp, readFile, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { BrightspaceClient } from '@cunyanimate/brightspace';
import { createLocalIngestionClient, syncDocument } from '../src/main/document-sync.mts';
import { createSourceReview } from '../src/main/source-review.mts';
import { createSourceSession } from '../src/main/source-session.mts';
import { createLessonJobs } from '../src/main/lesson-jobs.mts';

const apiDir = fileURLToPath(new URL('../../../services/api/', import.meta.url));
const python = process.env.CUNYANIMATE_PYTHON
  ? resolve(process.env.CUNYANIMATE_PYTHON)
  : join(apiDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const fixture = JSON.parse(await readFile(new URL(
  '../../../docs/implementation/wave-01-foundation/fixtures/ca-102/responses.json', import.meta.url,
)));

function runPython(code, args = []) {
  return execFileSync(python, ['-c', code, ...args], {
    cwd: apiDir, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 20_000,
  });
}

async function run() {
  const [initial, updated, unreadable] = JSON.parse(runPython(`
import json
from base64 import b64encode
from tests.pdf_factory import make_pdf
pages = [["intro", "originalphrase"], ["intro", "replacementphrase"], [""]]
print(json.dumps([b64encode(make_pdf(page)).decode() for page in pages]))
`)).map(encoded => Buffer.from(encoded, 'base64'));
  let current = initial;
  let saved = null;
  const enrollment = fixture.scenarios.find(item => item.name === 'two-page-courses').exchanges[0].response.body;
  const source = fixture.scenarios.find(item => item.name === 'course-with-pdf');
  const [toc, file] = source.exchanges;
  const [{ courseId, documentId }] = source.expected.documents;
  const brightspace = new BrightspaceClient({
    origin: fixture.origin,
    browser: {
      async signIn() { return true; },
      async open() {
        return async input => {
          const { pathname } = new URL(input);
          if (pathname.endsWith('/users/whoami')) return Response.json({ Identifier: 900001 });
          if (pathname.endsWith('/enrollments/myenrollments/')) {
            return Response.json({ ...enrollment, PagingInfo: { HasMoreItems: false } });
          }
          if (pathname === toc.request.path) return Response.json(toc.response.body);
          if (pathname === file.request.path) return new Response(current, { headers: { 'Content-Type': 'application/pdf' } });
          return new Response(null, { status: 404 });
        };
      },
    },
    store: {
      async load() { return saved; },
      async save(snapshot) { saved = snapshot; },
      async clear() { saved = null; },
    },
  });
  const profile = await mkdtemp(join(tmpdir(), 'cunyanimate-sync-'));
  const token = randomUUID();
  let server;
  try {
    server = spawn(python, ['-c', `
import json
import os
from werkzeug.serving import make_server
from cunyanimate_api import AppConfig, create_app
from cunyanimate_api.config import default_app_data_dir
from cunyanimate_api.fake_worker import FakeWorker
from cunyanimate_api.jobs import WorkerCancelled, WorkerError

class DesktopFixtureWorker:
    def __init__(self):
        self.accounts = set()

    def run(self, context):
        account = context.snapshot["account_id"]
        if account not in self.accounts:
            self.accounts.add(account)
            context.progress("planning")
            if context.cancel.wait(10):
                raise WorkerCancelled()
            raise WorkerError("worker_failed")
        result = FakeWorker().run(context)
        path = context.workspace / result["artifacts"]["source_metadata"]["path"]
        manifest = json.loads(path.read_text(encoding="utf-8"))
        excerpt = context.snapshot["excerpts"][0]
        manifest.update(sample_rate=24000, sources={
            "source-1": {"document_id": excerpt["document_id"], "page": excerpt["page"]},
        })
        manifest["scenes"][0]["citation_ids"] = ["source-1"]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return result

config = AppConfig(local_token=os.environ["CUNYANIMATE_LOCAL_TOKEN"], app_data_dir=default_app_data_dir(), port=0, job_concurrency=1)
app = create_app(config, worker=DesktopFixtureWorker(), start_workers=True)
with make_server(config.host, config.port, app) as server:
    print(f"cunyanimate_api listening on {config.host}:{server.server_port}", flush=True)
    server.serve_forever()
`], {
      cwd: apiDir,
      env: {
        ...process.env, CUNYANIMATE_HOST: '127.0.0.1', CUNYANIMATE_PORT: '0',
        CUNYANIMATE_APP_DATA: profile, CUNYANIMATE_LOCAL_TOKEN: token,
      },
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    const output = createInterface({ input: server.stdout });
    let ready;
    try {
      [ready] = await Promise.race([
        once(output, 'line', { signal: AbortSignal.timeout(10_000) }),
        once(server, 'exit').then(() => { throw new Error('The fixture service stopped before it was ready.'); }),
      ]);
    } finally {
      output.close();
    }
    const port = /^cunyanimate_api listening on 127\.0\.0\.1:(\d+)$/.exec(ready)?.[1];
    assert.ok(port);
    const localApi = createLocalIngestionClient(`http://127.0.0.1:${port}`, token);
    const { account_id: accountId } = await brightspace.connect();
    assert.ok(accountId);
    const account = { accountId, scopeToken: randomUUID() };
    await localApi.activateScope(account);
    const options = { account, brightspace, localApi, courseId, documentId };

    const first = await syncDocument(options);
    const repeat = await syncDocument(options);
    current = updated;
    const change = await syncDocument(options);
    assert.equal(first.outcome, 'indexed');
    assert.equal(repeat.outcome, 'unchanged');
    assert.equal(change.outcome, 'updated');
    assert.equal(repeat.source_revision, first.source_revision);
    assert.notEqual(change.source_revision, first.source_revision);

    current = unreadable;
    const rejected = await syncDocument(options);
    assert.equal(rejected.outcome, 'rejected');
    assert.equal(rejected.code, 'pdf_image_only');
    assert.equal(rejected.action, 'choose_another_pdf');
    assert.deepEqual(await readdir(join(profile, 'tmp')), []);

    const hit = JSON.parse(runPython(`
import json
import sys
from pathlib import Path
from cunyanimate_api.ingest import search
db_path, account_id, course_id = sys.argv[1:]
assert search(Path(db_path), account_id, course_id, "originalphrase") == []
hits = search(Path(db_path), account_id, course_id, "replacementphrase")
assert len(hits) == 1
print(json.dumps({key: hits[0][key] for key in ("document_id", "source_revision", "page")}))
`, [join(profile, 'cunyanimate.db'), accountId, courseId]));
    assert.deepEqual(hit, { document_id: documentId, source_revision: change.source_revision, page: 2 });

    current = updated;
    const workspace = {
      async getConnectionState() { return brightspace.getConnectionState(); },
      async listDocuments(id) {
        return { ok: true, value: (await brightspace.listDocuments(id)).map(document => ({ ...document, supported: true })) };
      },
    };
    const sources = createSourceSession(brightspace, localApi);
    const { value: activeScope } = await sources.runScoped(async account => account.scopeToken);
    let opened;
    const review = createSourceReview(workspace, { origin: brightspace.origin, sources, localApi, async openSource(url) { opened = url; } });
    const question = { courseId, documentId, question: '  What about   replacementphrase?  ' };
    const response = await review.requestPreview(question);
    assert.equal(response.ok, true);
    assert.equal(response.value.question, 'What about replacementphrase?');
    assert.deepEqual(response.value.excerpts, [{
      documentId, sourceRevision: change.source_revision, title: 'lecture.pdf', page: 2, text: 'replacementphrase', hasSourceLink: true,
    }]);
    const { previewId } = response.value;
    assert.equal((await review.openPreviewSource(previewId, documentId)).ok, true);
    assert.equal(opened, source.expected.documents[0].sourceUrl);
    const jobs = createLessonJobs(sources, localApi);
    async function waitForJob(jobId, state) {
      const deadline = Date.now() + 5_000;
      do {
        const result = await jobs.getLessonJob(jobId);
        assert.equal(result.ok, true);
        if (result.value.state === state) return result.value;
        await delay(25);
      } while (Date.now() < deadline);
      assert.fail(`Lesson job did not reach ${state}.`);
    }
    const approval = await review.approvePreview(previewId);
    assert.equal(approval.ok, true);
    assert.equal(approval.value.previewId, previewId);
    const firstJob = approval.value.job;
    assert.equal((await review.approvePreview(previewId)).value.job.jobId, firstJob.jobId);
    assert.equal((await waitForJob(firstJob.jobId, 'running')).stage, 'planning');
    assert.equal((await jobs.cancelLessonJob(firstJob.jobId)).value.state, 'canceled');
    const retry = await jobs.retryLessonJob(firstJob.jobId);
    assert.equal(retry.ok, true);
    assert.notEqual(retry.value.jobId, firstJob.jobId);
    assert.equal((await waitForJob(retry.value.jobId, 'completed')).attempt, 2);
    await review.discardPreview(previewId);
    assert.equal((await review.approvePreview(previewId)).error.code, 'preview_refresh_required');

    const oldPreview = await review.requestPreview(question);
    current = initial;
    assert.equal((await review.approvePreview(oldPreview.value.previewId)).error.code, 'preview_refresh_required');
    current = updated;

    const mismatched = createSourceReview(workspace, { origin: brightspace.origin, sources, openSource: async () => {}, localApi: {
      ...localApi,
      async preview(...args) {
        const preview = await localApi.preview(...args);
        preview.excerpts[0].source_revision = 'a-different-revision';
        return preview;
      },
    } });
    assert.equal((await mismatched.requestPreview(question)).error.code, 'invalid_preview');
    console.log('Source preview and generation verified through Flask: exact revision, cancellation, retry, fixture completion, and stale approval rejection.');

    if (process.argv.includes('--desktop-jobs')) {
      const { default: electron } = await import('electron');
      const desktopProfile = join(profile, 'desktop-profile');
      await mkdir(desktopProfile);
      const env = { ...process.env, CUNYANIMATE_LOCAL_TOKEN: token, CUNYANIMATE_LOCAL_ORIGIN: `http://127.0.0.1:${port}`,
        CUNYANIMATE_SMOKE_PROFILE: desktopProfile, CUNYANIMATE_SMOKE_PDF: updated.toString('base64') };
      delete env.ELECTRON_RUN_AS_NODE;
      execFileSync(electron, ['.', '--browsing-smoke=jobs'], { env, stdio: 'inherit', timeout: 30_000 });
    }

    for (const result of [first, repeat, change]) {
      console.log(`${result.outcome} ${result.course_id}/${result.document_id} revision ${result.source_revision}`);
    }
    console.log(`rejected ${courseId}/${documentId} (${rejected.code})`);
    console.log(`Search verified ${hit.document_id} revision ${hit.source_revision} page ${hit.page}.`);

    await sources.clearCache();
    await assert.rejects(sources.runScoped((account, signal) =>
      localApi.preview(account, courseId, documentId, 'replacementphrase', signal)), { code: 'insufficient_evidence' });
    console.log('Clearing the source cache removed indexed evidence.');
    const { value: logoutScope } = await sources.runScoped(async account => account.scopeToken);
    assert.notEqual(logoutScope, activeScope);
    assert.equal(saved, true);
    await sources.retire('sign_out');
    await brightspace.disconnect();
    assert.equal(saved, null);
    const stale = await fetch(`http://127.0.0.1:${port}/v1/previews`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'X-Account-Scope': logoutScope, 'Content-Type': 'application/json' },
      body: JSON.stringify({ contract_version: '1.0.0', course_id: courseId, question: 'replacementphrase' }),
    });
    assert.equal(stale.status, 403);
    assert.equal((await stale.json()).error.code, 'account_scope_inactive');
    console.log('Revoked local scope rejected.');
  } finally {
    if (server && server.exitCode === null && server.signalCode === null) {
      const exit = once(server, 'exit');
      if (server.kill()) await exit;
    }
    await brightspace.disconnect();
    await rm(profile, { recursive: true, force: true });
  }
}

try {
  await run();
} catch (error) {
  const step = error?.code === 'ENOENT' ? 'service Python not found'
    : error?.code === 'ERR_ASSERTION' ? 'unexpected fixture result'
      : 'could not run the fixture service or PDF check';
  console.error(`Document sync fixture failed (${step}). See CA-302 for setup.`);
  process.exitCode = 1;
}
