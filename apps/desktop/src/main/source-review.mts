import { randomUUID } from 'node:crypto';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { LocalIngestionError, type createLocalIngestionClient } from './document-sync.mts';
import { lessonJobFailure, readLessonJob } from './lesson-jobs.mts';
import type { createSourceSession } from './source-session.mts';
import { workspaceFailure, type CourseDocument, type CourseQuestion, type CourseWorkspaceAdapter, type LessonJob, type SourcePreview, type SourceReviewAdapter } from '../shared/desktop.ts';

type LocalApi = ReturnType<typeof createLocalIngestionClient>;
type ReviewedPreview = { accountId: string; courseId: string; preview: SourcePreview; links: Map<string, string>;
  generation?: number; approving?: boolean; job?: LessonJob };

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new LocalIngestionError('invalid_preview');
  return value as Record<string, unknown>;
}

function previewError(error: unknown) {
  const code = error instanceof LocalIngestionError || error instanceof BrightspaceError ? error.code : 'local_service_unreachable';
  switch (code) {
    case 'insufficient_evidence': return workspaceFailure(code, 'No matching passages were found. Refine your question or select a lecture PDF to sync.');
    case 'invalid_request': return workspaceFailure(code, 'Enter a question with a specific course term, then review sources again.');
    case 'invalid_preview': return workspaceFailure(code, 'The local service returned sources that did not match your selection. Review sources again.');
    case 'canceled': return workspaceFailure(code, 'Source review was canceled.');
    case 'session_expired': return workspaceFailure(code, 'Sign in to Brightspace again to review sources.');
    default: return workspaceFailure(code, 'Could not load source evidence. Check the local service and try again.');
  }
}

function sourceUrl(value: string | null, origin: string) {
  if (!value) return;
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' && url.origin === origin && !url.username && !url.password) return url.origin + url.pathname;
  } catch { /* An invalid source has no link in the review. */ }
}

function mapPreview(value: unknown, accountId: string, request: CourseQuestion, materials: CourseDocument[],
  origin: string, revision: string | undefined): ReviewedPreview {
  const body = record(value);
  if (body.contract_version !== '1.0.0' || body.account_id !== accountId || body.course_id !== request.courseId
      || typeof body.preview_id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(body.preview_id)
      || typeof body.expires_at !== 'string' || !(Date.parse(body.expires_at) > Date.now())
      || typeof body.question !== 'string' || body.question !== request.question.replace(/\s+/gu, ' ').trim()
      || !Array.isArray(body.excerpts) || !body.excerpts.length) throw new LocalIngestionError('invalid_preview');

  const links = new Map<string, string>();
  const excerpts = body.excerpts.map((value) => {
    const item = record(value);
    const material = materials.find((document) => document.documentId === item.document_id);
    if (!material || typeof item.source_revision !== 'string' || !item.source_revision
        || (request.documentId !== undefined && (material.documentId !== request.documentId || item.source_revision !== revision))
        || typeof item.page !== 'number' || !Number.isSafeInteger(item.page) || item.page < 1
        || typeof item.text !== 'string' || !item.text.trim()) throw new LocalIngestionError('invalid_preview');
    const link = sourceUrl(material.sourceUrl, origin);
    if (link) links.set(material.documentId, link);
    return { documentId: material.documentId, sourceRevision: item.source_revision, title: material.title, page: item.page, text: item.text, hasSourceLink: !!link };
  });
  return { accountId, courseId: request.courseId, links, preview: { previewId: body.preview_id, question: body.question, expiresAt: body.expires_at, excerpts } };
}

function evidenceReferences(preview: SourcePreview) {
  return preview.excerpts.map(({ documentId, sourceRevision }) => ({ document_id: documentId, source_revision: sourceRevision }));
}

export function createSourceReview(workspace: CourseWorkspaceAdapter, options: {
  origin?: string;
  sources?: ReturnType<typeof createSourceSession>;
  localApi?: LocalApi;
  fixture?: string;
  openSource: (href: string) => Promise<unknown>;
}): SourceReviewAdapter & { invalidate: () => void } {
  const { origin, sources, localApi, fixture, openSource } = options;
  let current: ReviewedPreview | undefined;
  let sequence = 0;
  let staleFixture = fixture === 'preview-stale';
  const refreshRequired = () => workspaceFailure('preview_refresh_required', 'These sources are no longer current. Review sources again.');

  function sourceCheckFailure(result: { outcome: string; code?: string; message?: string }) {
    if (result.code === 'session_expired') return previewError(new BrightspaceError('session_expired', ''));
    if (result.outcome === 'canceled' || ['access_denied', 'document_unavailable', 'resource_unavailable', 'preview_refresh_required'].includes(result.code ?? '')) {
      return refreshRequired();
    }
    return workspaceFailure(result.code ?? 'source_check_failed', result.message ?? 'Could not verify the source material. Try again.');
  }

  async function authorize(previewId: string) {
    const active = current;
    if (!active || active.preview.previewId !== previewId || Date.parse(active.preview.expiresAt) <= Date.now()) return;
    const state = await workspace.getConnectionState();
    if (current === active && state.state === 'connected' && state.account_id === active.accountId
        && (active.generation === undefined || sources?.isCurrent(active.generation))) return active;
  }

  return {
    invalidate() {
      ++sequence;
      current = undefined;
    },
    async discardPreview(previewId) {
      if (current?.preview.previewId === previewId) current = undefined;
      return { ok: true, value: null };
    },
    async requestPreview(request) {
      const attempt = ++sequence;
      current = undefined;
      const state = await workspace.getConnectionState();
      const accountId = state.account_id;
      if (state.state !== 'connected' || !accountId) return workspaceFailure('session_expired', 'Connect to review sources.');
      if (fixture === undefined && (!origin || !sources || !localApi)) {
        return workspaceFailure('preview_unavailable', 'Start the configured local CUNYAnimate service to review sources.');
      }

      const generation = sources?.generation();
      try {
        if (fixture !== undefined) {
          const submitted = await workspace.submitQuestion(request);
          if (!submitted.ok) return submitted;
        }
        const result = await workspace.listDocuments(request.courseId);
        if (!result.ok) return result;
        const materials = result.value.filter((document) => document.supported && document.courseId === request.courseId);
        const selected = request.documentId ? materials.find((document) => document.documentId === request.documentId) : materials[0];
        if (!selected) return workspaceFailure('document_unavailable', 'Select a course and an available lecture PDF.');

        let review: ReviewedPreview;
        if (origin && sources && localApi) {
          if (attempt !== sequence || generation !== sources.generation()) return refreshRequired();
          let revision: string | undefined;
          if (request.documentId) {
            const synced = await sources.syncMaterial(request.courseId, request.documentId);
            if (synced.outcome === 'canceled') return workspaceFailure('canceled', 'Source review was canceled.');
            if (synced.outcome === 'rejected') return workspaceFailure(synced.code, synced.message);
            revision = synced.source_revision;
          }
          const result = await sources.runScoped((account, signal) =>
            localApi.preview(account, request.courseId, request.documentId, request.question, signal), { generation });
          review = mapPreview(result.value, accountId, request, materials, origin, revision);
          review.generation = result.generation;
          if (!request.documentId) {
            const checked = await sources.checkSources(review.courseId, evidenceReferences(review.preview));
            if (!checked.valid) return sourceCheckFailure(checked.result);
          }
        } else {
          if (fixture === 'preview-empty') return previewError(new LocalIngestionError('insufficient_evidence'));
          const revision = 'fixture-revision';
          review = mapPreview({
            contract_version: '1.0.0', account_id: accountId, course_id: request.courseId,
            preview_id: randomUUID(), expires_at: new Date(Date.now() + 300_000).toISOString(),
            question: request.question.replace(/\s+/gu, ' ').trim(),
            excerpts: [{ document_id: selected.documentId, source_revision: revision, page: 3, text: 'This sample excerpt illustrates how a stack or a list changes through a worked example.' }],
          }, accountId, request, materials, 'https://brightspace.example.invalid', revision);
        }

        const latest = await workspace.getConnectionState();
        if (attempt !== sequence || latest.state !== 'connected' || latest.account_id !== accountId
            || (review.generation !== undefined && !sources?.isCurrent(review.generation))) return refreshRequired();
        current = review;
        return { ok: true, value: review.preview };
      } catch (error) {
        return previewError(error);
      }
    },
    async approvePreview(previewId) {
      const active = await authorize(previewId);
      if (!active) return refreshRequired();
      if (staleFixture) {
        staleFixture = false;
        current = undefined;
        return refreshRequired();
      }
      if (fixture !== undefined) return { ok: true, value: { previewId } };
      if (!sources || !localApi) return workspaceFailure('generation_unavailable', 'The local job service is not available.');
      if (active.job) return { ok: true, value: { previewId, job: active.job } };
      if (active.approving) return workspaceFailure('job_request_pending', 'A lesson request is already being submitted.');

      active.approving = true;
      try {
        const checked = await sources.checkSources(active.courseId, evidenceReferences(active.preview));
        if (!checked.valid) return sourceCheckFailure(checked.result);
        const result = await sources.runScoped((account, signal) => {
          if (current !== active || !sources.isCurrent(checked.generation) || Date.parse(active.preview.expiresAt) <= Date.now()) {
            throw new LocalIngestionError('preview_refresh_required');
          }
          return localApi.createJob(account, previewId, active.courseId, signal);
        }, { generation: active.generation });
        active.job = readLessonJob(result.value);
        return { ok: true, value: { previewId, job: active.job } };
      } catch (error) {
        return lessonJobFailure(error);
      } finally {
        active.approving = false;
      }
    },
    async openPreviewSource(previewId, documentId) {
      const active = await authorize(previewId);
      const link = active?.links.get(documentId);
      if (!link) return workspaceFailure('source_link_unavailable', 'This Brightspace source link is unavailable.');
      try {
        await openSource(link);
        return { ok: true, value: null };
      } catch {
        return workspaceFailure('source_link_unavailable', 'Could not open this Brightspace source link.');
      }
    },
  };
}
