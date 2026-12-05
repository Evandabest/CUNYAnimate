import assert from 'node:assert/strict';
import { test } from 'node:test';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { createLocalIngestionClient, LocalIngestionError } from '../src/main/document-sync.mts';
import { createFixtureMaterialLibrary, createMaterialLibrary } from '../src/main/material-library.mts';

const account = { accountId: 'acct-1', scopeToken: 'scope-1' };

test('listIndexed reads the scoped course listing and rejects mismatched bodies', async () => {
  const calls = [];
  let body = { contract_version: '1.0.0', course_id: 'course-1', documents: [{ document_id: 'doc-1', source_revision: 'rev-1', page_count: 3 }] };
  const fetcher = async (url, init) => {
    calls.push({ url: String(url), method: init.method, scope: init.headers['X-Account-Scope'] });
    return new Response(JSON.stringify(body), { status: 200 });
  };
  const client = createLocalIngestionClient('http://127.0.0.1:8750', 'token', fetcher);
  assert.deepEqual(await client.listIndexed(account, 'course-1', AbortSignal.timeout(1000)), [{ documentId: 'doc-1', sourceRevision: 'rev-1' }]);
  assert.deepEqual(calls, [{ url: 'http://127.0.0.1:8750/v1/documents?course_id=course-1', method: 'GET', scope: 'scope-1' }]);

  body = { ...body, course_id: 'course-2' };
  await assert.rejects(client.listIndexed(account, 'course-1', AbortSignal.timeout(1000)), LocalIngestionError);
  body = { ...body, course_id: 'course-1', documents: [{ document_id: 7 }] };
  await assert.rejects(client.listIndexed(account, 'course-1', AbortSignal.timeout(1000)), LocalIngestionError);
});

test('syncMaterial maps sync outcomes to workspace results', async () => {
  const outcomes = [
    { outcome: 'indexed', source_revision: 'rev-2' },
    { outcome: 'unchanged', source_revision: 'rev-2' },
    { outcome: 'rejected', code: 'pdf_image_only', action: 'choose_another_pdf', message: 'This PDF has no selectable text.' },
    { outcome: 'canceled' },
  ];
  const library = createMaterialLibrary({
    async listIndexed() { throw new BrightspaceError('session_expired', 'Reconnect.'); },
    async syncMaterial(courseId, documentId) {
      assert.equal(courseId, 'course-1');
      assert.equal(documentId, 'doc-2');
      return { generation: 1, ...outcomes.shift() };
    },
  });
  assert.deepEqual(await library.syncMaterial('course-1', 'doc-2'), { ok: true, value: { documentId: 'doc-2', sourceRevision: 'rev-2' } });
  assert.deepEqual(await library.syncMaterial('course-1', 'doc-2'), { ok: true, value: { documentId: 'doc-2', sourceRevision: 'rev-2' } });
  assert.deepEqual(await library.syncMaterial('course-1', 'doc-2'),
    { ok: false, error: { code: 'pdf_image_only', message: 'This PDF has no selectable text.' } });
  assert.equal((await library.syncMaterial('course-1', 'doc-2')).error.code, 'canceled');
  assert.equal((await library.listIndexedMaterials('course-1')).error.code, 'session_expired');
});

test('without a local service the library reports it as unavailable', async () => {
  const library = createMaterialLibrary(undefined);
  assert.equal((await library.listIndexedMaterials('course-1')).error.code, 'preview_unavailable');
  assert.equal((await library.syncMaterial('course-1', 'doc-1')).error.code, 'preview_unavailable');
});

test('the fixture library indexes supported sample PDFs per course', async () => {
  const library = createFixtureMaterialLibrary();
  assert.deepEqual((await library.listIndexedMaterials('910001')).value, []);
  assert.equal((await library.syncMaterial('910001', '920001')).ok, true);
  assert.equal((await library.syncMaterial('910001', 'slides-pptx')).ok, false);
  assert.deepEqual((await library.listIndexedMaterials('910001')).value.map(item => item.documentId), ['920001']);
  assert.deepEqual((await library.listIndexedMaterials('other')).value, []);
});
