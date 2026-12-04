import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { createLocalIngestionClient, syncDocument } from '../src/main/document-sync.mts';

const origin = 'http://127.0.0.1:8750';
const account = { accountId: 'fixture-account', scopeToken: 'fixture-scope' };
const courseId = '00091';
const documentId = '00037';
const bytes = Buffer.from('%PDF-1.4 fixture bytes');
const revision = createHash('sha256').update(bytes).digest('hex');
const metadata = {
  contract_version: '1.0.0', account_id: account.accountId, course_id: courseId, document_id: documentId,
  title: 'Synthetic PDF', source_link: 'https://brightspace.example.test/fixture.pdf',
  source_revision: revision, revision_hint: 'fixture-etag', size_bytes: bytes.length,
};
const indexed = {
  contract_version: '1.0.0', course_id: courseId, document_id: documentId, source_revision: revision,
  content_hash: revision, outcome: 'indexed', page_count: 1, chunk_count: 1,
};

function setup(fetcher, { download, lifetime = new AbortController() } = {}) {
  const localApi = createLocalIngestionClient(origin, 'fixture-local-token', fetcher);
  const brightspace = {
    getSessionSignal(id) {
      assert.equal(id, account.accountId);
      return lifetime.signal;
    },
    downloadDocument: download ?? (async () => ({ bytes, metadata })),
  };
  return { account, courseId, documentId, brightspace, localApi };
}

test('only sends the v1 source fields and PDF bytes with local credentials', async () => {
  const options = setup(async (url, init) => {
    const request = new Request(url, init);
    assert.equal(request.url, origin + '/v1/documents');
    assert.equal(request.method, 'POST');
    assert.equal(request.redirect, 'error');
    assert.equal(request.headers.get('authorization'), 'Bearer fixture-local-token');
    assert.equal(request.headers.get('x-account-scope'), 'fixture-scope');
    assert.equal(request.headers.get('cookie'), null);
    const parts = await request.formData();
    assert.deepEqual([...parts.keys()], ['metadata', 'file']);
    assert.deepEqual(JSON.parse(parts.get('metadata')), metadata);
    const pdf = parts.get('file');
    assert.equal(pdf.type, 'application/pdf');
    assert.equal(pdf.name, 'document.pdf');
    assert.deepEqual(Buffer.from(await pdf.arrayBuffer()), bytes);
    return Response.json(indexed);
  }, {
    async download(course, document, signal, limit) {
      assert.equal(course, courseId);
      assert.equal(document, documentId);
      assert.equal(signal.aborted, false);
      assert.equal(limit, 25 * 1024 * 1024);
      return { bytes, metadata: { ...metadata, cookie: 'fixture-brightspace-cookie', token: 'fixture-brightspace-token' } };
    },
  });
  assert.deepEqual(await syncDocument(options), indexed);
});

test('preserves the stored revision for unchanged bytes and rejects a mismatched response', async () => {
  const stored = { ...indexed, outcome: 'unchanged', source_revision: 'stored-revision' };
  assert.deepEqual(await syncDocument(setup(async () => Response.json(stored))), stored);
  const wrong = await syncDocument(setup(async () => Response.json({ ...indexed, course_id: 'different-course' })));
  assert.equal(wrong.code, 'invalid_ingestion_response');
  assert.equal(wrong.action, 'retry');
});

test('maps failed downloads and blocks uploads from the wrong account or over the size limit', async () => {
  let uploads = 0;
  const fetcher = async () => { uploads++; throw new Error('Unexpected upload'); };
  for (const [code, action] of [
    ['session_expired', 'reconnect'], ['download_interrupted', 'retry'], ['file_too_large', 'choose_another_pdf'],
  ]) {
    const result = await syncDocument(setup(fetcher, {
      async download() { throw new BrightspaceError(code, 'Fixture content to keep out of the result'); },
    }));
    assert.equal(result.outcome, 'rejected');
    assert.equal(result.code, code);
    assert.equal(result.action, action);
    assert.doesNotMatch(result.message, /Fixture content/);
  }
  const mismatch = await syncDocument(setup(fetcher, {
    async download() { return { bytes, metadata: { ...metadata, account_id: 'other-account' } }; },
  }));
  assert.equal(mismatch.code, 'source_mismatch');
  const oversized = await syncDocument({ ...setup(fetcher), maxPdfBytes: bytes.length - 1 });
  assert.equal(oversized.code, 'file_too_large');
  assert.equal(uploads, 0);
});

test('maps authorization, upload interruption and ingestion rejection to safe recovery actions', async () => {
  for (const [status, code, action] of [
    [401, 'unauthorized', 'restart_service'], [403, 'account_scope_inactive', 'reconnect'],
    [422, 'pdf_image_only', 'choose_another_pdf'], [409, 'revision_conflict', 'refresh_materials'],
  ]) {
    const result = await syncDocument(setup(async () =>
      Response.json({ error: { code, message: 'A title or path that must stay private' } }, { status })));
    assert.equal(result.outcome, 'rejected');
    assert.equal(result.code, code);
    assert.equal(result.action, action);
    assert.doesNotMatch(result.message, /title or path/);
  }
  const interrupted = await syncDocument(setup(async () => { throw new Error('fixture connection dropped'); }));
  assert.equal(interrupted.action, 'retry');
  assert.equal(interrupted.code, 'local_service_unreachable');
});

test('cancels an active download or upload and ignores a late success after logout', async () => {
  const cancel = new AbortController();
  const canceledDownload = syncDocument({
    ...setup(async () => assert.fail('Canceled PDF reached Flask'), {
      async download(_course, _document, signal) {
        cancel.abort();
        assert.equal(signal.aborted, true);
        signal.throwIfAborted();
      },
    }),
    signal: cancel.signal,
  });
  assert.deepEqual(await canceledDownload, { outcome: 'canceled' });

  const lifetime = new AbortController();
  const canceledUpload = await syncDocument(setup(async (_url, { signal }) => {
    lifetime.abort();
    assert.equal(signal.aborted, true);
    return Response.json(indexed);
  }, { lifetime }));
  assert.deepEqual(canceledUpload, { outcome: 'canceled' });
});

test('refuses to send a service credential off loopback', () => {
  for (const endpoint of ['https://127.0.0.1:8750', 'http://example.test', origin + '/unexpected']) {
    assert.throws(() => createLocalIngestionClient(endpoint, 'fixture-local-token'), /loopback/);
  }
});
