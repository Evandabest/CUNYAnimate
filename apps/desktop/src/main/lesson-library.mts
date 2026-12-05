import { LocalIngestionError, type ActiveAccount, type createLocalIngestionClient } from './document-sync.mts';
import type { createSourceSession } from './source-session.mts';
import { workspaceFailure, type Cited, type LessonDetail, type LessonLibraryAdapter, type LessonScene, type LessonStudy, type LessonVideo, type StudyKind } from '../shared/desktop.ts';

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

type Link = { documentId: string; page: number; link: string | null };

function readScenes(value: unknown): { scenes: LessonScene[]; links: Link[] } {
  const links: Link[] = [];
  if (!Array.isArray(value)) return { scenes: [], links };
  const scenes = value.map((item: Record<string, unknown>) => {
    const start = Number(item?.start_seconds);
    const end = Number(item?.end_seconds);
    if (typeof item?.id !== 'string' || !Number.isFinite(start) || !Number.isFinite(end) || !Array.isArray(item.sources)) {
      throw new LocalIngestionError('invalid_video_response');
    }
    return {
      id: item.id, startSeconds: start, endSeconds: end,
      sources: item.sources.map((source: Record<string, unknown>) => {
        if (typeof source?.document_id !== 'string' || !ID.test(source.document_id) || !Number.isSafeInteger(source.page)) {
          throw new LocalIngestionError('invalid_video_response');
        }
        const link = typeof source.origin_link === 'string' ? source.origin_link : null;
        links.push({ documentId: source.document_id, page: source.page as number, link });
        return { documentId: source.document_id, page: source.page as number, hasLink: !!link };
      }),
    };
  });
  return { scenes, links };
}

function text(value: unknown) {
  if (typeof value !== 'string' || !value.trim()) throw new LocalIngestionError('invalid_video_response');
  return value;
}

function cited(value: Record<string, unknown>): Cited {
  if (typeof value?.document_id !== 'string' || !ID.test(value.document_id) || !Number.isSafeInteger(value.page)) {
    throw new LocalIngestionError('invalid_video_response');
  }
  return { documentId: value.document_id, page: value.page as number };
}

function list(value: unknown) {
  if (!Array.isArray(value) || value.length === 0) throw new LocalIngestionError('invalid_video_response');
  return value as Record<string, unknown>[];
}

/** CA-712: maps a stored notes or quiz body, checking every field the window shows. */
export function readStudy(kind: StudyKind, value: unknown): LessonStudy {
  const body = value as Record<string, unknown>;
  const content = body?.content as Record<string, unknown>;
  if (body?.kind !== kind || typeof body.created_at !== 'string' || typeof content !== 'object' || !content) {
    throw new LocalIngestionError('invalid_video_response');
  }
  const hasPdf = body.has_pdf === true;
  if (kind === 'notes') {
    const example = content.worked_example as Record<string, unknown>;
    return { kind, createdAt: body.created_at, hasPdf, content: {
      latex: typeof content.latex === 'string' && content.latex.length <= 100_000 ? content.latex : null,
      title: text(content.title), summary: text(content.summary),
      keyPoints: list(content.key_points).map(point => ({ text: text(point.text), ...cited(point) })),
      workedExample: { problem: text(example?.problem), steps: list(example?.steps).map(text), answer: text(example?.answer), ...cited(example) },
    } };
  }
  return { kind, createdAt: body.created_at, hasPdf, content: { questions: list(content.questions).map(question => {
    const choices = list(question.choices).map(text);
    const answer = question.answer_index;
    if (!Number.isSafeInteger(answer) || (answer as number) < 0 || (answer as number) >= choices.length) {
      throw new LocalIngestionError('invalid_video_response');
    }
    return { prompt: text(question.prompt), choices, answerIndex: answer as number, explanation: text(question.explanation), ...cited(question) };
  }) } };
}

const STUDY_MESSAGES: Record<string, string> = {
  study_unavailable: 'Notes and quizzes need the OpenAI settings in the local service.',
  study_in_progress: 'Already writing this. It will appear in a moment.',
  study_timeout: 'Writing took too long. Try again.',
  study_throttled: 'The writing service is busy. Try again in a minute.',
  study_credentials: 'The writing service is not set up. Check the OpenAI settings.',
  study_invalid: 'The result did not match the lesson\'s sources. Try again.',
  study_refused: 'The writing service declined this lesson.',
  study_failed: 'Could not write this. Try again.',
};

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

export function createLessonLibrary(sources?: Sources, service?: LocalApi, options: {
  /** Opens a Brightspace page; only links on this origin are opened. */
  openExternal?: (url: string) => Promise<void>;
  origin?: string;
  readPdf?: (courseId: string, documentId: string) => Promise<Uint8Array>;
} = {}): LessonLibraryAdapter & {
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
    async getLesson(videoId) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.getVideo(account, videoId, signal));
        const body = result.value as Record<string, unknown>;
        const detail: LessonDetail = { ...readLesson(body), scenes: readScenes(body.scenes).scenes };
        return { ok: true as const, value: detail };
      } catch (error) {
        return failure(error);
      }
    },
    async openLessonSource(videoId, documentId) {
      if (!sources || !service || !options.openExternal || !options.origin) {
        return workspaceFailure('source_link_unavailable', 'This source has no Brightspace link.');
      }
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.getVideo(account, videoId, signal));
        const link = readScenes((result.value as Record<string, unknown>).scenes).links.find(item => item.documentId === documentId)?.link;
        const url = link ? new URL(link, options.origin) : null;
        if (!url || url.origin !== new URL(options.origin).origin || url.protocol !== 'https:') {
          return workspaceFailure('source_link_unavailable', 'This source has no Brightspace link.');
        }
        await options.openExternal(url.href);
        return { ok: true as const, value: null };
      } catch (error) {
        return failure(error);
      }
    },
    async getStudy(videoId, kind) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.getStudy(account, videoId, kind, signal));
        return { ok: true as const, value: readStudy(kind, result.value) };
      } catch (error) {
        if (error instanceof LocalIngestionError && error.code === 'study_not_written') return { ok: true as const, value: null };
        return failure(error);
      }
    },
    async writeStudy(videoId, kind) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.writeStudy(account, videoId, kind, signal));
        return { ok: true as const, value: readStudy(kind, result.value) };
      } catch (error) {
        if (error instanceof LocalIngestionError && STUDY_MESSAGES[error.code]) return workspaceFailure(error.code, STUDY_MESSAGES[error.code]);
        return failure(error);
      }
    },
    async readNotesPdf(videoId) {
      if (!sources || !service) return workspaceFailure('preview_unavailable', 'The local service is not available.');
      try {
        const result = await sources.runScoped((account: ActiveAccount, signal: AbortSignal) => service.notesPdf(account, videoId, signal));
        return { ok: true as const, value: result.value };
      } catch (error) {
        if (error instanceof LocalIngestionError && error.code === 'study_not_written') {
          return workspaceFailure('study_not_written', 'These notes have no typeset version. Rewrite them to typeset again.');
        }
        return failure(error);
      }
    },
    async copyText() {
      return workspaceFailure('copy_unavailable', 'Could not copy. Select the notes and copy them instead.');
    },
    async readLecturePdf(courseId, documentId) {
      if (!options.readPdf) return workspaceFailure('pdf_unavailable', 'Sign in to Brightspace to open lecture PDFs.');
      try {
        return { ok: true as const, value: await options.readPdf(courseId, documentId) };
      } catch {
        return workspaceFailure('pdf_unavailable', 'Could not open this PDF. Check your Brightspace session and try again.');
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
    async getLesson() { return workspaceFailure('video_not_found', 'That lesson is no longer in your library.'); },
    async openLessonSource() { return workspaceFailure('source_link_unavailable', 'This source has no Brightspace link.'); },
    async readLecturePdf() { return workspaceFailure('pdf_unavailable', 'Sign in to Brightspace to open lecture PDFs.'); },
    async getStudy() { return { ok: true as const, value: null }; },
    async copyText() { return { ok: true as const, value: null }; },
    async readNotesPdf() { return workspaceFailure('study_not_written', 'These notes have no typeset version.'); },
    async writeStudy() { return workspaceFailure('study_unavailable', STUDY_MESSAGES.study_unavailable); },
    async media() { return new Response(null, { status: 404 }); },
  };
}
