import { BrightspaceError } from '@cunyanimate/brightspace';
import { LocalIngestionError } from './document-sync.mts';
import type { createSourceSession } from './source-session.mts';
import { workspaceFailure, type IndexedMaterial, type MaterialLibraryAdapter, type WorkspaceResult } from '../shared/desktop.ts';

type Sources = Pick<ReturnType<typeof createSourceSession>, 'listIndexed' | 'syncMaterial'>;

const messages: Record<string, string> = {
  session_expired: 'Sign in to Brightspace again to continue.',
  canceled: 'The Brightspace connection changed.',
  local_service_unreachable: 'The local service is unavailable. Try again when it is running.',
  account_scope_inactive: 'The local service lost this session. Try again.',
  source_cache_busy: 'Cached materials are being cleared. Try again in a moment.',
};

function failure(error: unknown): WorkspaceResult<never> {
  const code = error instanceof LocalIngestionError || error instanceof BrightspaceError ? error.code : 'material_sync_failed';
  return workspaceFailure(code, Object.hasOwn(messages, code) ? messages[code] : 'Could not reach the local material index. Try again.');
}

/** Downloads lecture PDFs into the on-device index so course-wide questions can search them. */
export function createMaterialLibrary(sources?: Sources): MaterialLibraryAdapter {
  if (!sources) {
    const unavailable = () => Promise.resolve(workspaceFailure('preview_unavailable',
      'Start the configured local CUNYAnimate service to download lecture materials.'));
    return { listIndexedMaterials: unavailable, syncMaterial: unavailable };
  }
  return {
    async listIndexedMaterials(courseId) {
      try {
        return { ok: true, value: (await sources.listIndexed(courseId)).value };
      } catch (error) {
        return failure(error);
      }
    },
    async syncMaterial(courseId, documentId) {
      try {
        const result = await sources.syncMaterial(courseId, documentId);
        if (result.outcome === 'canceled') return workspaceFailure('canceled', messages.canceled);
        if (result.outcome === 'rejected') return workspaceFailure(result.code, result.message);
        return { ok: true, value: { documentId, sourceRevision: result.source_revision } };
      } catch (error) {
        return failure(error);
      }
    },
  };
}

/** In-memory stand-in for fixture mode: every supported sample PDF indexes after a short delay. */
export function createFixtureMaterialLibrary(): MaterialLibraryAdapter {
  const indexed = new Map<string, IndexedMaterial[]>();
  return {
    async listIndexedMaterials(courseId) {
      return { ok: true, value: [...(indexed.get(courseId) ?? [])] };
    },
    async syncMaterial(courseId, documentId) {
      await new Promise(resolve => setTimeout(resolve, 120));
      if (documentId === 'slides-pptx') return workspaceFailure('unsupported_format', 'Only PDF lecture materials can be indexed.');
      const material = { documentId, sourceRevision: 'fixture-revision' };
      const list = (indexed.get(courseId) ?? []).filter(item => item.documentId !== documentId);
      indexed.set(courseId, [...list, material]);
      return { ok: true, value: material };
    },
  };
}
