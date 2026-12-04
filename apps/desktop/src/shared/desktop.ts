export interface DesktopStatus {
  status: 'ready';
  course: { id: string; title: string };
}

export interface DesktopApi {
  getStatus(): Promise<DesktopStatus>;
}

export const GET_STATUS = 'desktop:get-status';
