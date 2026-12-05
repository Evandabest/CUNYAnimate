import { createHash } from 'node:crypto';
import { mkdir, readFile, rename, rm, stat, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import type { BrightspaceClient } from '@cunyanimate/brightspace';

type Client = Pick<BrightspaceClient<unknown>, 'getConnectionState' | 'downloadDocument'>;

const ID = /^[A-Za-z0-9_-]{1,128}$/;
const MAX_AGE_MS = 24 * 60 * 60 * 1000;

/**
 * CA-711: lecture PDFs for the in-app viewer. Bytes come from the signed-in Brightspace client
 * (which checks the document belongs to the course) and are cached per account in app data.
 */
export function createPdfLibrary(client: Client | undefined, cacheDir: string, now = () => Date.now()) {
  const inflight = new Map<string, Promise<Uint8Array>>();

  function file(accountId: string, courseId: string, documentId: string) {
    const key = createHash('sha256').update(`${accountId}\n${courseId}\n${documentId}`).digest('hex');
    return join(cacheDir, `${key}.pdf`);
  }

  async function load(courseId: string, documentId: string): Promise<Uint8Array> {
    const accountId = client?.getConnectionState().account_id;
    if (!client || !accountId) throw new Error('not connected');
    const path = file(accountId, courseId, documentId);
    const fresh = await stat(path).then(info => now() - info.mtimeMs < MAX_AGE_MS).catch(() => false);
    if (fresh) return readFile(path);
    const pending = inflight.get(path) ?? (async () => {
      const { bytes } = await client.downloadDocument(courseId, documentId);
      await mkdir(cacheDir, { recursive: true, mode: 0o700 });
      const temporary = `${path}.${process.pid}.${now()}.tmp`;
      await writeFile(temporary, bytes, { mode: 0o600 });
      await rename(temporary, path);
      return bytes;
    })().finally(() => inflight.delete(path));
    inflight.set(path, pending);
    return pending;
  }

  return {
    async bytes(courseId: string, documentId: string): Promise<Uint8Array> {
      if (!ID.test(courseId) || !ID.test(documentId)) throw new Error('invalid id');
      return new Uint8Array(await load(courseId, documentId));
    },
    async clear() {
      await rm(cacheDir, { recursive: true, force: true });
    },
  };
}
