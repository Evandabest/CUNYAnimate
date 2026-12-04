import { contextBridge, ipcRenderer } from 'electron';
import { GET_STATUS, type DesktopApi } from '../shared/desktop';

const desktop: DesktopApi = {
  getStatus: () => ipcRenderer.invoke(GET_STATUS),
};

contextBridge.exposeInMainWorld('desktop', desktop);
