import { ipcMain, type IpcMainInvokeEvent } from 'electron';
import { COPY_TEXT_MAX_LENGTH, LESSON_TITLE_MAX_LENGTH, QUESTION_MAX_LENGTH, lessonJobChannels, lessonLibraryChannels, materialLibraryChannels, sourceReviewChannels, workspaceChannels, workspaceFailure, type ConnectionState, type CourseQuestion, type CourseWorkspaceAdapter, type LessonJobsAdapter, type LessonLibraryAdapter, type MaterialLibraryAdapter, type SourceReviewAdapter } from '../shared/desktop';

function isId(value: unknown): value is string {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);
}

function noArgs(args: unknown[]): args is [] {
  return args.length === 0;
}

function idArgs(args: unknown[]): args is [string] {
  return args.length === 1 && isId(args[0]);
}

function sourceArgs(args: unknown[]): args is [string, string] {
  return args.length === 2 && isId(args[0]) && isId(args[1]);
}

function studyArgs(args: unknown[]): args is [string, 'notes' | 'quiz'] {
  return args.length === 2 && isId(args[0]) && (args[1] === 'notes' || args[1] === 'quiz');
}

function textArgs(args: unknown[]): args is [string] {
  return args.length === 1 && typeof args[0] === 'string' && args[0].length <= COPY_TEXT_MAX_LENGTH;
}

function renameArgs(args: unknown[]): args is [string, string] {
  return args.length === 2 && isId(args[0]) && typeof args[1] === 'string' && !!args[1].trim()
    && args[1].length <= LESSON_TITLE_MAX_LENGTH * 4;
}

function questionArgs(args: unknown[]): args is [CourseQuestion] {
  if (args.length !== 1 || !args[0] || typeof args[0] !== 'object' || Array.isArray(args[0])) return false;
  const value = args[0] as Partial<CourseQuestion>;
  return Object.keys(value).every((key) => ['courseId', 'documentId', 'question'].includes(key))
    && isId(value.courseId) && (value.documentId === undefined || isId(value.documentId))
    && typeof value.question === 'string' && !!value.question.trim() && value.question.length <= QUESTION_MAX_LENGTH;
}

export function registerWorkspaceHandlers(workspace: CourseWorkspaceAdapter, review: SourceReviewAdapter & { invalidate: () => void },
  jobs: LessonJobsAdapter, library: MaterialLibraryAdapter, lessons: LessonLibraryAdapter, isAppFrame: (event: IpcMainInvokeEvent) => boolean) {
  const invalid = workspaceFailure('invalid_request', 'Select a valid Brightspace item or try again.');
  const invalidConnection = (): ConnectionState => ({
    contract_version: '1.0.0', state: 'error', account_id: null, updated_at: new Date().toISOString(), error: invalid.error,
  });

  function handle<Args extends unknown[]>(channel: string, validate: (args: unknown[]) => args is Args,
    action: (...args: Args) => unknown, badRequest: () => unknown = () => invalid) {
    ipcMain.handle(channel, (event, ...args: unknown[]) => {
      if (!isAppFrame(event)) throw new Error('Unrecognized desktop renderer.');
      return validate(args) ? action(...args) : badRequest();
    });
  }

  handle(workspaceChannels.getConnectionState, noArgs, workspace.getConnectionState, invalidConnection);
  handle(workspaceChannels.connect, noArgs, () => { review.invalidate(); return workspace.connect(); }, invalidConnection);
  handle(workspaceChannels.disconnect, noArgs, () => { review.invalidate(); return workspace.disconnect(); }, invalidConnection);
  handle(workspaceChannels.listCourses, noArgs, workspace.listCourses);
  handle(workspaceChannels.listDocuments, idArgs, workspace.listDocuments);
  handle(workspaceChannels.clearCachedMaterials, noArgs, () => {
    review.invalidate();
    return workspace.clearCachedMaterials();
  });
  handle(workspaceChannels.submitQuestion, questionArgs, workspace.submitQuestion);
  handle(sourceReviewChannels.requestPreview, questionArgs, review.requestPreview);
  handle(sourceReviewChannels.discardPreview, idArgs, review.discardPreview);
  handle(sourceReviewChannels.approvePreview, idArgs, review.approvePreview);
  handle(sourceReviewChannels.openPreviewSource, sourceArgs, review.openPreviewSource);
  handle(lessonJobChannels.getLessonJob, idArgs, jobs.getLessonJob);
  handle(lessonJobChannels.cancelLessonJob, idArgs, jobs.cancelLessonJob);
  handle(lessonJobChannels.retryLessonJob, idArgs, jobs.retryLessonJob);
  handle(materialLibraryChannels.listIndexedMaterials, idArgs, library.listIndexedMaterials);
  handle(materialLibraryChannels.syncMaterial, sourceArgs, library.syncMaterial);
  handle(lessonLibraryChannels.listLessons, noArgs, lessons.listLessons);
  handle(lessonLibraryChannels.deleteLesson, idArgs, lessons.deleteLesson);
  handle(lessonLibraryChannels.renameLesson, renameArgs, lessons.renameLesson);
  handle(lessonLibraryChannels.getLesson, idArgs, lessons.getLesson);
  handle(lessonLibraryChannels.openLessonSource, sourceArgs, lessons.openLessonSource);
  handle(lessonLibraryChannels.readLecturePdf, sourceArgs, lessons.readLecturePdf);
  handle(lessonLibraryChannels.getStudy, studyArgs, lessons.getStudy);
  handle(lessonLibraryChannels.writeStudy, studyArgs, lessons.writeStudy);
  handle(lessonLibraryChannels.copyText, textArgs, (text: string) => lessons.copyText(text));
  handle(lessonLibraryChannels.readNotesPdf, idArgs, lessons.readNotesPdf);
}
