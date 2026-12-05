export interface WorkspaceError {
  code: string;
  message: string;
  request_id?: string;
}

export interface ConnectionState {
  contract_version: '1.0.0';
  state: 'signed_out' | 'signing_in' | 'connected' | 'session_expired' | 'error';
  account_id: string | null;
  updated_at: string;
  error?: WorkspaceError;
}

export interface Course {
  courseId: string;
  title: string;
  code: string | null;
  sourceUrl: string | null;
  canAccess: boolean;
  status: 'current' | 'archived';
}

export interface CourseDocument {
  courseId: string;
  documentId: string;
  title: string;
  modulePath: string[];
  sourceUrl: string | null;
  revisionHint: string | null;
  sizeBytes: number | null;
  supported: boolean;
}

export interface CourseQuestion {
  courseId: string;
  documentId?: string;
  question: string;
}

export type WorkspaceResult<T> = { ok: true; value: T } | { ok: false; error: WorkspaceError };

export function workspaceFailure(code: string, message: string) {
  return { ok: false as const, error: { code, message } };
}

export interface CourseWorkspaceAdapter {
  getConnectionState(): Promise<ConnectionState>;
  connect(): Promise<ConnectionState>;
  disconnect(): Promise<ConnectionState>;
  listCourses(): Promise<WorkspaceResult<Course[]>>;
  listDocuments(courseId: string): Promise<WorkspaceResult<CourseDocument[]>>;
  clearCachedMaterials(): Promise<WorkspaceResult<null>>;
  submitQuestion(question: CourseQuestion): Promise<WorkspaceResult<CourseQuestion>>;
}

// A safety bound against runaway pastes, not a writing limit (CA-701).
export const QUESTION_MAX_LENGTH = 20_000;
export const FIXTURE_RENDERER_ARGUMENT = '--cunyanimate-fixture-renderer';

export interface SourceExcerpt {
  documentId: string;
  sourceRevision: string;
  title: string;
  page: number;
  text: string;
  hasSourceLink: boolean;
}

export interface SourcePreview {
  previewId: string;
  question: string;
  expiresAt: string;
  excerpts: SourceExcerpt[];
}

export interface SourceReviewAdapter {
  requestPreview(request: CourseQuestion): Promise<WorkspaceResult<SourcePreview>>;
  discardPreview(previewId: string): Promise<WorkspaceResult<null>>;
  approvePreview(previewId: string): Promise<WorkspaceResult<{ previewId: string; job?: LessonJob }>>;
  openPreviewSource(previewId: string, documentId: string): Promise<WorkspaceResult<null>>;
}

export interface LessonJob {
  jobId: string;
  state: 'queued' | 'running' | 'completed' | 'failed' | 'canceled';
  stage: 'planning' | 'synthesis' | 'rendering' | 'validation' | null;
  attempt: number;
  /** 0 to 1 while queued, running or completed (CA-707). */
  progress?: number;
  error?: WorkspaceError;
}

export interface LessonJobsAdapter {
  getLessonJob(jobId: string): Promise<WorkspaceResult<LessonJob>>;
  cancelLessonJob(jobId: string): Promise<WorkspaceResult<LessonJob>>;
  retryLessonJob(jobId: string): Promise<WorkspaceResult<LessonJob>>;
}

export interface IndexedMaterial {
  documentId: string;
  sourceRevision: string;
}

export interface MaterialLibraryAdapter {
  listIndexedMaterials(courseId: string): Promise<WorkspaceResult<IndexedMaterial[]>>;
  syncMaterial(courseId: string, documentId: string): Promise<WorkspaceResult<IndexedMaterial>>;
}

export const materialLibraryChannels = {
  listIndexedMaterials: 'workspace:list-indexed-materials',
  syncMaterial: 'workspace:sync-material',
} satisfies Record<keyof MaterialLibraryAdapter, string>;

export interface LessonVideo {
  videoId: string;
  jobId: string;
  courseId: string;
  durationSeconds: number;
  createdAt: string;
  sourcePages: number;
  /** CA-708: student-editable title and the prompt that made the lesson. */
  title: string;
  question: string;
}

export const LESSON_TITLE_MAX_LENGTH = 120;

/** CA-710: one part of a lesson, timed against the video, with the lecture pages it cites. */
export interface LessonScene {
  id: string;
  startSeconds: number;
  endSeconds: number;
  sources: { documentId: string; page: number; hasLink: boolean }[];
}

/** CA-712: study material written from a lesson's own sources; every item cites a page. */
export interface Cited { documentId: string; page: number }
export interface StudyNotes {
  title: string;
  summary: string;
  keyPoints: (Cited & { text: string })[];
  workedExample: Cited & { problem: string; steps: string[]; answer: string };
  /** CA-716: the notes as a complete LaTeX document (with TikZ diagrams), when one was written. */
  latex: string | null;
}
export interface QuizQuestion extends Cited {
  prompt: string;
  choices: string[];
  answerIndex: number;
  explanation: string;
}
export type StudyKind = 'notes' | 'quiz';
export type LessonStudy =
  | { kind: 'notes'; createdAt: string; content: StudyNotes; hasPdf: boolean }
  | { kind: 'quiz'; createdAt: string; content: { questions: QuizQuestion[] }; hasPdf: boolean };

/** Notes as Markdown that pastes cleanly into Google Docs or Word. */
export function notesMarkdown(notes: StudyNotes, sourceName: (documentId: string) => string) {
  const cite = (item: Cited) => `(${sourceName(item.documentId)}, p. ${item.page})`;
  const example = notes.workedExample;
  return [
    `# ${notes.title}`, '', notes.summary, '', '## Key points', '',
    ...notes.keyPoints.map(point => `- ${point.text} ${cite(point)}`), '',
    '## Worked example', '', `**Problem:** ${example.problem} ${cite(example)}`, '',
    ...example.steps.map((step, index) => `${index + 1}. ${step}`), '',
    `**Answer:** ${example.answer}`, '',
  ].join('\n');
}

export interface LessonDetail extends LessonVideo {
  scenes: LessonScene[];
}

export interface LessonLibraryAdapter {
  listLessons(): Promise<WorkspaceResult<LessonVideo[]>>;
  deleteLesson(videoId: string): Promise<WorkspaceResult<null>>;
  renameLesson(videoId: string, title: string): Promise<WorkspaceResult<LessonVideo>>;
  getLesson(videoId: string): Promise<WorkspaceResult<LessonDetail>>;
  openLessonSource(videoId: string, documentId: string): Promise<WorkspaceResult<null>>;
  /** CA-711: a lecture PDF's bytes for the in-app viewer (the window shows them from a blob URL). */
  readLecturePdf(courseId: string, documentId: string): Promise<WorkspaceResult<Uint8Array>>;
  /** CA-712: the stored notes or quiz, or null when none has been written. */
  getStudy(videoId: string, kind: StudyKind): Promise<WorkspaceResult<LessonStudy | null>>;
  /** Writes (or rewrites) notes or a quiz from the lesson's sources; takes tens of seconds. */
  writeStudy(videoId: string, kind: StudyKind): Promise<WorkspaceResult<LessonStudy>>;
  /** Puts plain text (copied notes) on the system clipboard. */
  copyText(text: string): Promise<WorkspaceResult<null>>;
  /** CA-716: the notes compiled from LaTeX, for the in-app viewer. */
  readNotesPdf(videoId: string): Promise<WorkspaceResult<Uint8Array>>;
}

export const COPY_TEXT_MAX_LENGTH = 200_000;

export const lessonLibraryChannels = {
  listLessons: 'workspace:list-lessons',
  deleteLesson: 'workspace:delete-lesson',
  renameLesson: 'workspace:rename-lesson',
  getLesson: 'workspace:get-lesson',
  openLessonSource: 'workspace:open-lesson-source',
  readLecturePdf: 'workspace:read-lecture-pdf',
  getStudy: 'workspace:get-study',
  writeStudy: 'workspace:write-study',
  copyText: 'workspace:copy-text',
  readNotesPdf: 'workspace:read-notes-pdf',
} satisfies Record<keyof LessonLibraryAdapter, string>;

/** App-origin URL the window plays a lesson from; main proxies it to the local service. */
export function lessonMediaUrl(videoId: string, kind: 'video' | 'captions') {
  return `cunyanimate://desktop/lessons/${encodeURIComponent(videoId)}/${kind}`;
}

export type DesktopApi = CourseWorkspaceAdapter & SourceReviewAdapter & LessonJobsAdapter & MaterialLibraryAdapter & LessonLibraryAdapter
  & { mode: 'fixture' | 'brightspace' };

export const lessonJobChannels = {
  getLessonJob: 'workspace:get-lesson-job',
  cancelLessonJob: 'workspace:cancel-lesson-job',
  retryLessonJob: 'workspace:retry-lesson-job',
} satisfies Record<keyof LessonJobsAdapter, string>;

export const sourceReviewChannels = {
  requestPreview: 'workspace:request-preview',
  discardPreview: 'workspace:discard-preview',
  approvePreview: 'workspace:approve-preview',
  openPreviewSource: 'workspace:open-preview-source',
} satisfies Record<keyof SourceReviewAdapter, string>;

export const workspaceChannels = {
  getConnectionState: 'workspace:get-connection-state',
  connect: 'workspace:connect',
  disconnect: 'workspace:disconnect',
  listCourses: 'workspace:list-courses',
  listDocuments: 'workspace:list-documents',
  clearCachedMaterials: 'workspace:clear-cached-materials',
  submitQuestion: 'workspace:submit-question',
} satisfies Record<keyof CourseWorkspaceAdapter, string>;
