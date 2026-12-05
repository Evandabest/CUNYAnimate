import { LocalIngestionError, type ActiveAccount, type createLocalIngestionClient } from './document-sync.mts';
import type { createSourceSession } from './source-session.mts';
import { workspaceFailure, type LessonLibraryAdapter, type LessonVideo } from '../shared/desktop.ts';

type LocalApi = ReturnType<typeof createLocalIngestionClient>;
type Sources = Pick<ReturnType<typeof createSourceSession>, 'runScoped'>;

const ID = /^[A-Za-z0-9_-]{1,128}$/;

function readLesson(item: Record<string, unknown>): LessonVideo {
  if (!item || typeof item.video_id !== 'string' || !ID.test(item.video_id) || typeof item.job_id !== 'string'
      || typeof item.course_id !== 'string' || typeof item.duration_seconds !== 'number'
      || !Number.isFinite(item.duration_seconds) || typeof item.created_at !== 'string' || !Array.isArray(item.sources)) {
    throw new LocalIngestionError('invalid_video_response');
  }
  const question = typeof item.question === 'string' ? item.question : '';
  const title = typeof item.title === 'string' && item.title.trim() ? item.title : question.trim() || 'Untitled lesson';
  return { videoId: item.video_id, jobId: item.job_id, courseId: item.course_id, durationSeconds: item.duration_seconds,
    createdAt: item.created_at, sourcePages: item.sources.length, title, question };
}

export function readLessons(value: unknown): LessonVideo[] {
  const body = value as { contract_version?: unknown; videos?: unknown } | null;
  if (body?.contract_version !== '1.0.0' || !Array.isArray(body.videos)) throw new LocalIngestionError('invalid_video_response');
  return body.videos.map(readLesson);
}

function failure(error: unknown) {
  const code = error instanceof LocalIngestionError ? error.code : 'lesson_library_failed';
  if (code === 'video_not_found') return workspaceFailure(code, 'That lesson is no longer in your library.');
  if (code === 'invalid_title') return workspaceFailure(code, 'Use a title of 1 to 120 characters.');
  if (code === 'local_service_unreachable') return workspaceFailure(code, 'The local service is not running.');
  if (code === 'canceled' || code === 'session_expired') return workspaceFailure(code, 'Sign in to Brightspace to see your lessons.');
  return workspaceFailure(code, 'Your lessons could not be loaded.');
}

export function createLessonLibrary(sources?: Sources, service?: LocalApi): LessonLibraryAdapter & {
  media(videoId: string, kind: 'video' | 'captions', range: string | null): Promise<Response>;
} {
  return {
    async listLessons() {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.listVideos(account, signal));
        return { ok: true as const, value: readLessons(result.value) };
      } catch (error) {
        return failure(error);
      }
    },
    async deleteLesson(videoId) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.deleteVideo(account, videoId, signal));
        return { ok: true as const, value: null };
      } catch (error) {
        return failure(error);
      }
    },
    async renameLesson(videoId, title) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.renameVideo(account, videoId, title, signal));
        return { ok: true as const, value: readLesson(result.value as Record<string, unknown>) };
      } catch (error) {
        return failure(error);
      }
    },
    async media(videoId, kind, range) {
      if (!sources || !service || !ID.test(videoId)) return new Response(null, { status: 404 });
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.media(account, videoId, kind, range, signal));
        const upstream = result.value;
        if (!upstream.ok && upstream.status !== 206) return new Response(null, { status: upstream.status === 416 ? 416 : 404 });
        const headers = new Headers({ 'Cache-Control': 'no-store' });
        for (const name of ['Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges']) {
          const value = upstream.headers.get(name);
          if (value) headers.set(name, value);
        }
        return new Response(upstream.body, { status: upstream.status, headers });
      } catch {
        return new Response(null, { status: 404 });
      }
    },
  };
}

export function createFixtureLessonLibrary(): ReturnType<typeof createLessonLibrary> {
  return {
    async listLessons() { return { ok: true, value: [] }; },
    async deleteLesson() { return workspaceFailure('video_not_found', 'That lesson is no longer in your library.'); },
    async renameLesson() { return workspaceFailure('video_not_found', 'That lesson is no longer in your library.'); },
    async media() { return new Response(null, { status: 404 }); },
  };
}
