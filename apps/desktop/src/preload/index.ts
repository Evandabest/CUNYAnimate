import { contextBridge, ipcRenderer } from 'electron';
import { FIXTURE_RENDERER_ARGUMENT, workspaceChannels, type DesktopApi } from '../shared/desktop';

const desktop: DesktopApi = {
  mode: process.argv.includes(FIXTURE_RENDERER_ARGUMENT) ? 'fixture' : 'brightspace',
  getConnectionState: (...args) => ipcRenderer.invoke(workspaceChannels.getConnectionState, ...args),
  connect: (...args) => ipcRenderer.invoke(workspaceChannels.connect, ...args),
  disconnect: (...args) => ipcRenderer.invoke(workspaceChannels.disconnect, ...args),
  listCourses: (...args) => ipcRenderer.invoke(workspaceChannels.listCourses, ...args),
  listDocuments: (...args) => ipcRenderer.invoke(workspaceChannels.listDocuments, ...args),
  clearCachedMaterials: (...args) => ipcRenderer.invoke(workspaceChannels.clearCachedMaterials, ...args),
  submitQuestion: (...args) => ipcRenderer.invoke(workspaceChannels.submitQuestion, ...args),
};

contextBridge.exposeInMainWorld('desktop', desktop);
