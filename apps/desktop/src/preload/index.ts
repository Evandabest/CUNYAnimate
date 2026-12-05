import { contextBridge, ipcRenderer } from 'electron';
import { FIXTURE_RENDERER_ARGUMENT, lessonJobChannels, lessonLibraryChannels, materialLibraryChannels, sourceReviewChannels, workspaceChannels, type DesktopApi } from '../shared/desktop';

const desktop: DesktopApi = {
  mode: process.argv.includes(FIXTURE_RENDERER_ARGUMENT) ? 'fixture' : 'brightspace',
  getConnectionState: (...args) => ipcRenderer.invoke(workspaceChannels.getConnectionState, ...args),
  connect: (...args) => ipcRenderer.invoke(workspaceChannels.connect, ...args),
  disconnect: (...args) => ipcRenderer.invoke(workspaceChannels.disconnect, ...args),
  listCourses: (...args) => ipcRenderer.invoke(workspaceChannels.listCourses, ...args),
  listDocuments: (...args) => ipcRenderer.invoke(workspaceChannels.listDocuments, ...args),
  clearCachedMaterials: (...args) => ipcRenderer.invoke(workspaceChannels.clearCachedMaterials, ...args),
  submitQuestion: (...args) => ipcRenderer.invoke(workspaceChannels.submitQuestion, ...args),
  requestPreview: (...args) => ipcRenderer.invoke(sourceReviewChannels.requestPreview, ...args),
  discardPreview: (...args) => ipcRenderer.invoke(sourceReviewChannels.discardPreview, ...args),
  approvePreview: (...args) => ipcRenderer.invoke(sourceReviewChannels.approvePreview, ...args),
  openPreviewSource: (...args) => ipcRenderer.invoke(sourceReviewChannels.openPreviewSource, ...args),
  getLessonJob: (...args) => ipcRenderer.invoke(lessonJobChannels.getLessonJob, ...args),
  cancelLessonJob: (...args) => ipcRenderer.invoke(lessonJobChannels.cancelLessonJob, ...args),
  retryLessonJob: (...args) => ipcRenderer.invoke(lessonJobChannels.retryLessonJob, ...args),
  listIndexedMaterials: (...args) => ipcRenderer.invoke(materialLibraryChannels.listIndexedMaterials, ...args),
  syncMaterial: (...args) => ipcRenderer.invoke(materialLibraryChannels.syncMaterial, ...args),
  listLessons: (...args) => ipcRenderer.invoke(lessonLibraryChannels.listLessons, ...args),
  deleteLesson: (...args) => ipcRenderer.invoke(lessonLibraryChannels.deleteLesson, ...args),
  renameLesson: (...args) => ipcRenderer.invoke(lessonLibraryChannels.renameLesson, ...args),
  getLesson: (...args) => ipcRenderer.invoke(lessonLibraryChannels.getLesson, ...args),
  openLessonSource: (...args) => ipcRenderer.invoke(lessonLibraryChannels.openLessonSource, ...args),
  readLecturePdf: (...args) => ipcRenderer.invoke(lessonLibraryChannels.readLecturePdf, ...args),
  getStudy: (...args) => ipcRenderer.invoke(lessonLibraryChannels.getStudy, ...args),
  writeStudy: (...args) => ipcRenderer.invoke(lessonLibraryChannels.writeStudy, ...args),
  copyText: (...args) => ipcRenderer.invoke(lessonLibraryChannels.copyText, ...args),
  readNotesPdf: (...args) => ipcRenderer.invoke(lessonLibraryChannels.readNotesPdf, ...args),
};

contextBridge.exposeInMainWorld('desktop', desktop);
