import { contextBridge, ipcRenderer } from 'electron';
import { workspaceChannels, type CourseWorkspaceAdapter } from '../shared/desktop';

const desktop: CourseWorkspaceAdapter = {
  getConnectionState: () => ipcRenderer.invoke(workspaceChannels.getConnectionState),
  connect: () => ipcRenderer.invoke(workspaceChannels.connect),
  disconnect: () => ipcRenderer.invoke(workspaceChannels.disconnect),
  listCourses: () => ipcRenderer.invoke(workspaceChannels.listCourses),
  listDocuments: (courseId) => ipcRenderer.invoke(workspaceChannels.listDocuments, courseId),
  submitQuestion: (request) => ipcRenderer.invoke(workspaceChannels.submitQuestion, request),
};

contextBridge.exposeInMainWorld('desktop', desktop);
