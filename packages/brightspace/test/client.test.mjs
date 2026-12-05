import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';
import { BrightspaceClient, courseStatus } from '@cunyanimate/brightspace';

const fixture = JSON.parse(readFileSync(new URL(
  '../../../docs/implementation/wave-01-foundation/fixtures/ca-102/responses.json', import.meta.url,
)));
const byName = Object.fromEntries(fixture.scenarios.map(case_ => [case_.name, case_]));
const pages = byName['two-page-courses'];
const pdf = byName['course-with-pdf'];
const [toc, download] = pdf.exchanges;
const [document] = pdf.expected.documents;

const schemas = new Ajv2020({ strict: true });
addFormats(schemas);
for (const name of ['connection-state', 'service-error', 'source-metadata']) {
  schemas.addSchema(JSON.parse(readFileSync(new URL(`../../contracts/schemas/v1/${name}.schema.json`, import.meta.url))));
}

function assertContract(name, value) {
  const validate = schemas.getSchema(`https://cunyanimate.local/contracts/v1/${name}.schema.json`);
  assert.ok(validate(value), schemas.errorsText(validate.errors));
}

function assertErrorCode(code) {
  return error => {
    assert.equal(error.code, code);
    assertContract('service-error', { error: { code: error.code, message: error.message } });
    return true;
  };
}

function harness() {
  let saved = null;
  let pending = [];
  const browser = {
    async signIn() { return { synthetic: true }; },
    async open(snapshot) {
      assert.deepEqual(snapshot, { synthetic: true });
      return async (input, init) => {
        const url = new URL(input);
        assert.equal(url.origin, fixture.origin);
        assert.equal(init.method, 'GET');
        assert.equal(init.redirect, 'manual');
        if (url.pathname.endsWith('/users/whoami')) {
          return Response.json({ Identifier: 900001 });
        }
        const exchange = pending.shift();
        assert.ok(exchange, `Unexpected request for ${url.pathname}`);
        assert.equal(url.pathname, exchange.request.path);
        assert.deepEqual(Object.fromEntries(url.searchParams), exchange.request.query ?? {});
        if (exchange.stream) return exchange.stream();
        const { status, headers, body, bodyBase64 } = exchange.response;
        return new Response(bodyBase64 ? Buffer.from(bodyBase64, 'base64') : JSON.stringify(body), { status, headers });
      };
    },
  };
  const store = {
    async load() { return saved; },
    async save(value) { saved = value; },
    async clear() { saved = null; },
  };
  return {
    client: () => new BrightspaceClient({ origin: fixture.origin, browser, store }),
    queue(...exchanges) { pending.push(...exchanges); },
    assertDrained() { assert.equal(pending.length, 0); },
  };
}

async function connected(h) {
  const client = h.client();
  h.queue(...pages.exchanges);
  const result = await client.connect();
  assertContract('connection-state', result);
  assert.equal(result.state, 'connected');
  assert.match(result.account_id, /^[a-f0-9]{64}$/);
  h.assertDrained();
  return client;
}

test('restores account-bound state, loads all pages, and clears the session on logout', async () => {
  const h = harness();
  const client = await connected(h);
  h.queue(...pages.exchanges);
  const listed = await client.listCourses();
  assert.deepEqual(listed.map(({ status, ...course }) => course), pages.expected.courses);
  assert.ok(listed.every(course => course.status === 'current'));
  h.assertDrained();

  const restored = h.client();
  h.queue(...pages.exchanges);
  const state = await restored.restore();
  assertContract('connection-state', state);
  assert.equal(state.contract_version, '1.0.0');
  assert.equal(state.state, 'connected');
  assert.equal(state.account_id, client.getConnectionState().account_id);
  assert.ok(!Number.isNaN(Date.parse(state.updated_at)));
  await restored.disconnect();
  assertContract('connection-state', restored.getConnectionState());
  assert.equal(restored.getConnectionState().state, 'signed_out');
  await assert.rejects(restored.listCourses(), { code: 'session_expired' });
  assert.equal((await h.client().restore()).state, 'signed_out');
  h.assertDrained();
});

test('rejects repeated bookmarks without returning partial results', async () => {
  const h = harness();
  const client = await connected(h);
  const [first, second] = structuredClone(pages.exchanges);
  second.response.body.PagingInfo = first.response.body.PagingInfo;
  h.queue(first, second);
  await assert.rejects(client.listCourses(), { code: 'invalid_pagination' });
  h.assertDrained();
});

test('lists nested PDFs and returns v1 source metadata and bounded bytes', async () => {
  const h = harness();
  const client = await connected(h);
  h.queue(toc, toc, download);
  assert.deepEqual(await client.listDocuments(document.courseId), pdf.expected.documents);
  const result = await client.downloadDocument(document.courseId, document.documentId);
  const expected = pdf.expected.download;
  assertContract('source-metadata', result.metadata);
  assert.deepEqual(result.bytes, Buffer.from(download.response.bodyBase64, 'base64'));
  assert.deepEqual(result.metadata, {
    contract_version: '1.0.0', account_id: client.getConnectionState().account_id,
    course_id: expected.courseId, document_id: expected.documentId, title: document.title,
    source_link: expected.sourceUrl, source_revision: expected.sha256,
    size_bytes: expected.sizeBytes, revision_hint: expected.revisionHint,
  });
  h.assertDrained();
});

test('distinguishes an empty course, file denial, missing file, and session expiry', async () => {
  const h = harness();
  const client = await connected(h);
  const empty = byName['empty-course'];
  h.queue(...empty.exchanges);
  assert.deepEqual(await client.listDocuments(pages.expected.courses[1].courseId), empty.expected.documents);

  const denied = byName['denied-file'];
  h.queue(toc, ...denied.exchanges);
  await assert.rejects(client.downloadDocument(document.courseId, document.documentId), assertErrorCode(denied.expected.error.code));
  assert.equal(client.getConnectionState().state, 'connected');

  const missing = byName['missing-file'];
  const updatedToc = structuredClone(toc);
  updatedToc.response.body.Modules[0].Modules[0].Topics[0].TopicId = 920002;
  h.queue(updatedToc, ...missing.exchanges);
  await assert.rejects(client.downloadDocument(document.courseId, '920002'), assertErrorCode(missing.expected.error.code));

  const expired = byName['expired-session'];
  h.queue(...expired.exchanges);
  await assert.rejects(client.listCourses(), assertErrorCode(expired.expected.error.code));
  const state = client.getConnectionState();
  assertContract('connection-state', state);
  assert.equal(state.state, 'session_expired');
  assert.equal(state.error.code, expired.expected.error.code);

  const restored = h.client();
  h.queue(...expired.exchanges);
  await assert.rejects(restored.restore(), assertErrorCode(expired.expected.error.code));
  assert.equal(restored.getConnectionState().state, 'session_expired');
  h.assertDrained();
});

test('rejects an oversized PDF and cancels a stalled transfer', async () => {
  const limit = 50 * 1024 * 1024;
  const h = harness();
  const client = await connected(h);
  const oversized = structuredClone(download);
  oversized.response.headers['content-length'] = '52428801';
  h.queue(toc, oversized);
  await assert.rejects(client.downloadDocument(document.courseId, document.documentId, undefined, limit), { code: 'file_too_large' });

  h.queue(toc, download);
  await assert.rejects(
    client.downloadDocument(document.courseId, document.documentId, undefined, 20),
    { code: 'file_too_large' },
  );

  const chunk = new Uint8Array(1024 * 1024);
  let chunks = 0;
  let overflowCanceled = false;
  h.queue(toc, {
    request: download.request,
    stream: () => new Response(new ReadableStream({
      pull(controller) { chunks++; controller.enqueue(chunk); },
      cancel() { overflowCanceled = true; },
    }, { highWaterMark: 0 }), { headers: { 'content-type': 'application/pdf' } }),
  });
  await assert.rejects(client.downloadDocument(document.courseId, document.documentId, undefined, limit), { code: 'file_too_large' });
  assert.equal(chunks, 51);
  assert.equal(overflowCanceled, true);

  const abort = new AbortController();
  let reading;
  const started = new Promise(resolve => { reading = resolve; });
  let canceled = false;
  h.queue(toc, {
    request: download.request,
    stream: () => new Response(new ReadableStream({
      pull() { reading(); },
      cancel() { canceled = true; },
    })),
  });
  const pending = client.downloadDocument(document.courseId, document.documentId, abort.signal);
  await started;
  abort.abort();
  await assert.rejects(pending, { code: 'canceled' });
  assert.equal(canceled, true);
  h.assertDrained();
});

test('rejects non-PDF bytes and reports a broken stream', async () => {
  const h = harness();
  const client = await connected(h);
  const invalid = structuredClone(download);
  invalid.response.bodyBase64 = Buffer.from('Synthetic file with a .pdf title').toString('base64');
  h.queue(toc, invalid);
  await assert.rejects(client.downloadDocument(document.courseId, document.documentId), { code: 'invalid_pdf' });

  h.queue(toc, {
    request: download.request,
    stream: () => new Response(new ReadableStream({
      pull(controller) { controller.error(new Error('Synthetic connection loss')); },
    })),
  });
  await assert.rejects(client.downloadDocument(document.courseId, document.documentId), { code: 'download_interrupted' });
  h.assertDrained();
});

test('logout waits for a pending save and removes its session', async () => {
  let saved = null;
  let markSaving;
  let finishSaving;
  const saving = new Promise(resolve => { markSaving = resolve; });
  const finish = new Promise(resolve => { finishSaving = resolve; });
  const client = new BrightspaceClient({
    origin: fixture.origin,
    browser: {
      async signIn() { return { synthetic: true }; },
      async open() {
        return async (input) => new URL(input).pathname.endsWith('/users/whoami')
          ? Response.json({ Identifier: 900001 })
          : Response.json({ Items: [], PagingInfo: { HasMoreItems: false } });
      },
    },
    store: {
      async load() { return saved; },
      async save(snapshot) {
        markSaving();
        await finish;
        saved = snapshot;
      },
      async clear() { saved = null; },
    },
  });
  const connection = client.connect();
  const rejected = assert.rejects(connection, { code: 'canceled' });
  await saving;
  const disconnect = client.disconnect();
  assert.equal(client.getConnectionState().state, 'signed_out');
  finishSaving();
  await Promise.all([rejected, disconnect]);
  assert.equal(saved, null);
});

test('a connected session is touched on a timer and the timer stops on disconnect', async () => {
  // CA-705: keep Brightspace's idle timeout from ending a session while the app is open.
  let whoami = 0;
  const browser = {
    async signIn() { return { synthetic: true }; },
    async open() {
      return async (input) => {
        const url = new URL(input);
        if (url.pathname.endsWith('/users/whoami')) { whoami += 1; return Response.json({ Identifier: 900001 }); }
        return Response.json({ Items: [], PagingInfo: { HasMoreItems: false, Bookmark: '' } });
      };
    },
  };
  const store = { async load() { return null; }, async save() {}, async clear() {} };
  const client = new BrightspaceClient({ origin: fixture.origin, browser, store, keepAliveMs: 20 });
  await client.connect();
  const afterConnect = whoami;
  await new Promise(resolve => setTimeout(resolve, 75));
  assert.ok(whoami >= afterConnect + 2, `expected keep-alive requests, saw ${whoami - afterConnect}`);
  await client.disconnect();
  const afterDisconnect = whoami;
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(whoami, afterDisconnect);
});

test('rotated cookies reported by the session are saved', async () => {
  const saves = [];
  const browser = {
    async signIn() { return { cookies: ['a=1'] }; },
    async open(snapshot, refreshed) {
      return async (input) => {
        const url = new URL(input);
        if (url.pathname.endsWith('/users/whoami')) {
          refreshed({ cookies: ['a=2'] });
          return Response.json({ Identifier: 900001 });
        }
        return Response.json({ Items: [], PagingInfo: { HasMoreItems: false, Bookmark: '' } });
      };
    },
  };
  const store = { async load() { return null; }, async save(value) { saves.push(value); }, async clear() {} };
  const client = new BrightspaceClient({ origin: fixture.origin, browser, store, keepAliveMs: 0 });
  await client.connect();
  await new Promise(resolve => setTimeout(resolve, 5));
  // The sign-in is saved only once it is confirmed, and with the rotated cookies, never the stale ones.
  assert.deepEqual(saves.map(save => save.cookies[0]), ['a=2']);
  await client.disconnect();
});

test('courses are archived when inactive, ended, or from a past CUNY term', () => {
  const now = Date.parse('2026-12-04T12:00:00Z');
  assert.equal(courseStatus({ CanAccess: true }, 'Synthetic Automata', now), 'current');
  assert.equal(courseStatus({ IsActive: false }, '2026 FA CSC 30400', now), 'archived');
  assert.equal(courseStatus({ EndDate: '2026-05-30T00:00:00Z' }, 'Anything', now), 'archived');
  assert.equal(courseStatus({ EndDate: '2027-01-20T00:00:00Z' }, '2025 SP old name', now), 'current');
  assert.equal(courseStatus({}, '2026 FA [1] CSC 30400 D [19247] Intro to Theoretical Comp Sci', now), 'current');
  assert.equal(courseStatus({}, '2026 SU [1] MATH 20100', now), 'archived');
  assert.equal(courseStatus({}, '2025 FA [1] CSC 10300', now), 'archived');
  assert.equal(courseStatus({}, '2025 FA [1] CSC 10300', Date.parse('2026-01-10T00:00:00Z')), 'current');
});
