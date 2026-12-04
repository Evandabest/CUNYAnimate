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

export const QUESTION_MAX_LENGTH = 500;
export const FIXTURE_RENDERER_ARGUMENT = '--cunyanimate-fixture-renderer';
export type DesktopApi = CourseWorkspaceAdapter & { mode: 'fixture' | 'brightspace' };

export const workspaceChannels = {
  getConnectionState: 'workspace:get-connection-state',
  connect: 'workspace:connect',
  disconnect: 'workspace:disconnect',
  listCourses: 'workspace:list-courses',
  listDocuments: 'workspace:list-documents',
  clearCachedMaterials: 'workspace:clear-cached-materials',
  submitQuestion: 'workspace:submit-question',
} satisfies Record<keyof CourseWorkspaceAdapter, string>;
