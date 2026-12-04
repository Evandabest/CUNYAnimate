import { ipcMain, type IpcMainInvokeEvent } from 'electron';
import { QUESTION_MAX_LENGTH, workspaceChannels, workspaceFailure, type ConnectionState, type CourseQuestion, type CourseWorkspaceAdapter } from '../shared/desktop';

function isId(value: unknown): value is string {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);
}

function noArgs(args: unknown[]): args is [] {
  return args.length === 0;
}

function courseArgs(args: unknown[]): args is [string] {
  return args.length === 1 && isId(args[0]);
}

function questionArgs(args: unknown[]): args is [CourseQuestion] {
  if (args.length !== 1 || !args[0] || typeof args[0] !== 'object' || Array.isArray(args[0])) return false;
  const value = args[0] as Partial<CourseQuestion>;
  return Object.keys(value).every((key) => ['courseId', 'documentId', 'question'].includes(key))
    && isId(value.courseId) && (value.documentId === undefined || isId(value.documentId))
    && typeof value.question === 'string' && !!value.question.trim() && value.question.length <= QUESTION_MAX_LENGTH;
}

export function registerWorkspaceHandlers(workspace: CourseWorkspaceAdapter, isAppFrame: (event: IpcMainInvokeEvent) => boolean) {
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
  handle(workspaceChannels.connect, noArgs, workspace.connect, invalidConnection);
  handle(workspaceChannels.disconnect, noArgs, workspace.disconnect, invalidConnection);
  handle(workspaceChannels.listCourses, noArgs, workspace.listCourses);
  handle(workspaceChannels.listDocuments, courseArgs, workspace.listDocuments);
  handle(workspaceChannels.clearCachedMaterials, noArgs, workspace.clearCachedMaterials);
  handle(workspaceChannels.submitQuestion, questionArgs, workspace.submitQuestion);
}
