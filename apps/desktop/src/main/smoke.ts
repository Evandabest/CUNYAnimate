import assert from 'node:assert/strict';
import type { WebContents } from 'electron';

export async function checkFixtureScreen(contents: WebContents): Promise<void> {
  const result = await contents.executeJavaScript(`(async () => {
    const status = await window.desktop.getStatus();
    const deadline = Date.now() + 8_000;
    while (!document.querySelector('[data-course-title]') && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 50));
    }

    return {
      status: status.status,
      course: document.querySelector('[data-course-title]')?.textContent,
      bridgeMethods: Object.keys(window.desktop),
      globals: [typeof require, typeof process, typeof Buffer, typeof window.electron],
    };
  })()`);

  assert.equal(result.status, 'ready');
  assert.equal(result.course, 'Introduction to Computer Science');
  assert.deepEqual(result.bridgeMethods, ['getStatus']);
  assert.deepEqual(result.globals, ['undefined', 'undefined', 'undefined', 'undefined']);
}
