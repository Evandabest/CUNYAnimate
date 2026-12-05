import assert from 'node:assert/strict';
import { mkdtemp, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createPdfLibrary } from '../src/main/pdf-library.mts';

const pdf = new TextEncoder().encode('%PDF-1.7 lecture');

function client(accountId = 'acct-1') {
  const calls = [];
  return {
    calls,
    getConnectionState: () => ({ account_id: accountId }),
    async downloadDocument(courseId, documentId) { calls.push([courseId, documentId]); return { bytes: pdf, metadata: {} }; },
  };
}

test('lecture PDFs download once and are served from the account cache (CA-711)', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'pdf-cache-'));
  try {
    const brightspace = client();
    const pdfs = createPdfLibrary(brightspace, join(dir, 'cache'));
    assert.deepEqual(await pdfs.bytes('101', 'doc-1'), pdf);
    assert.deepEqual(await pdfs.bytes('101', 'doc-1'), pdf);
    assert.deepEqual(brightspace.calls, [['101', 'doc-1']]);
    await assert.rejects(pdfs.bytes('../etc', 'doc-1'));
    await pdfs.clear();
    await assert.rejects(readdir(join(dir, 'cache')));
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('lecture PDFs need a signed-in account (CA-711)', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'pdf-cache-'));
  try {
    const pdfs = createPdfLibrary(client(null), join(dir, 'cache'));
    await assert.rejects(pdfs.bytes('101', 'doc-1'));
    await assert.rejects(createPdfLibrary(undefined, join(dir, 'cache')).bytes('101', 'doc-1'));
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
