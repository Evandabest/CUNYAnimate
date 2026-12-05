import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import type { WebContents } from 'electron';
import { QUESTION_MAX_LENGTH, lessonJobChannels, lessonLibraryChannels, materialLibraryChannels, sourceReviewChannels, workspaceChannels, type CourseQuestion, type CourseWorkspaceAdapter } from '../shared/desktop';

export function recordQuestionSubmissions(workspace: CourseWorkspaceAdapter) {
  const requests: CourseQuestion[] = [];
  const adapter: CourseWorkspaceAdapter = {
    ...workspace,
    submitQuestion(request) {
      requests.push(request);
      return workspace.submitQuestion(request);
    },
  };
  return { adapter, requests };
}

export async function checkFixtureScreen(contents: WebContents, scenario: string, requests: CourseQuestion[]) {
  const run = (code: string) => contents.executeJavaScript(code);
  const literal = (text: string) => JSON.stringify(text);

  async function waitFor(code: string, label: string) {
    const deadline = Date.now() + 5_000;
    do {
      if (await run(`Boolean(${code})`)) return;
      await delay(35);
    } while (Date.now() < deadline);
    throw new Error(`Timed out waiting for ${label}.`);
  }

  async function text(selector: string, value: string) {
    await waitFor(`document.querySelector(${literal(selector)})?.textContent.includes(${literal(value)})`, value);
  }

  async function button(label: string) {
    const find = `[...document.querySelectorAll('button')].find(button => button.textContent === ${literal(label)} && !button.disabled)`;
    await waitFor(find, label);
    await run(`${find}.click()`);
  }

  // CA-714: a course opens from its row on the home page, or from the header's course dropdown.
  async function course(id: string) {
    const row = `.course-row[data-course-id="${id}"]`;
    const option = `#course-switcher option[value="${id}"]`;
    await waitFor(`document.querySelector(${literal(row)}) || document.querySelector(${literal(option)})`, id);
    await run(`{
      const row = document.querySelector(${literal(row)});
      if (row) row.click();
      else {
        const select = document.querySelector('#course-switcher');
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, ${literal(id)});
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }`);
    await waitFor(`document.querySelector('.course-view')`, `course ${id}`);
  }

  async function lecture(id: string) {
    await waitFor(`document.querySelector('#lecture option[value="${id}"]')`, id);
    await run(`{
      const lecture = document.querySelector('#lecture');
      lecture.value = ${literal(id)};
      lecture.dispatchEvent(new Event('change', { bubbles: true }));
    }`);
  }

  async function question(value: string) {
    await run(`{
      const textarea = document.querySelector('#question');
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(textarea, ${literal(value)});
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    }`);
  }

  assert.deepEqual(await run('Object.keys(window.desktop).sort()'), [...Object.keys(workspaceChannels), ...Object.keys(sourceReviewChannels), ...Object.keys(lessonJobChannels), ...Object.keys(materialLibraryChannels), ...Object.keys(lessonLibraryChannels), 'mode'].sort());
  assert.equal(await run('window.desktop.mode'), 'fixture');
  assert.deepEqual(await run('[typeof require, typeof process, typeof Buffer, typeof window.electron]'),
    ['undefined', 'undefined', 'undefined', 'undefined']);

  if (scenario === 'ready') {
    await waitFor(`document.querySelector('main button:enabled')`, 'the sample connection button');
    contents.debugger.attach();
    async function key(key: string, code: string, keyCode: number) {
      const event = { key, code, windowsVirtualKeyCode: keyCode };
      await contents.debugger.sendCommand('Input.dispatchKeyEvent', { ...event, type: 'keyDown' });
      await contents.debugger.sendCommand('Input.dispatchKeyEvent', { ...event, type: 'keyUp' });
    }
    const tab = () => key('Tab', 'Tab', 9);
    const space = () => key(' ', 'Space', 32);

    try {
      await tab();
      await space();
      await waitFor(`document.querySelector('.course-row')`, 'courses after keyboard connection');
      assert.equal(await run('document.activeElement.id'), 'courses-heading');
      await tab();
      assert.equal(await run('document.activeElement.id'), 'course-filter');
      await tab();
      assert.equal(await run('document.activeElement.dataset.courseId'), '910001');
      await space();
      await waitFor(`document.querySelector('#lecture:enabled')`, 'lecture materials');
      assert.equal(await run('document.activeElement.id'), 'course-heading');
      const unsupported = await run(`document.querySelector('#lecture option[value=slides-pptx]').disabled`);
      assert.equal(unsupported, true);
      await tab();
      assert.equal(await run('document.activeElement.id'), 'course-tab-ask');
      assert.deepEqual(await run(`(() => {
        const tabs = getComputedStyle(document.activeElement.parentElement);
        return [tabs.overflowX, tabs.overflowY];
      })()`), ['visible', 'visible']);
      // Arrow keys move between the course's tabs; the download controls live under Materials.
      await key('ArrowRight', 'ArrowRight', 39);
      await key('ArrowRight', 'ArrowRight', 39);
      assert.equal(await run('document.activeElement.id'), 'course-tab-materials');
      await waitFor(`document.querySelector('#course-panel-materials:not([hidden]) .material-picker button:enabled')`, 'the lecture download controls');
      assert.equal(await run(`document.querySelector('.material-picker button').textContent`), 'Download all (1)');
      await key('Home', 'Home', 36);
      assert.equal(await run('document.activeElement.id'), 'course-tab-ask');
      await tab();
      assert.equal(await run('document.activeElement.id'), 'question');
      await tab();
      assert.equal(await run('document.activeElement.id'), 'lecture');
      await tab();
      await space();
      await text('#question-error', 'Enter a study question.');
      assert.equal(await run('document.activeElement.id'), 'question');
      assert.equal(await run(`document.querySelector('#question').getAttribute('aria-invalid')`), 'true');
      await contents.debugger.sendCommand('Input.insertText', { text: '  How does a stack work?  ' });
      await tab();
      await tab();
      await space();
      await text('.submission', 'Sample submission received');
      assert.equal(await run('document.activeElement.type'), 'submit');
      assert.deepEqual(requests, [{ courseId: '910001', question: 'How does a stack work?' }]);
      await text('.source-preview', 'PDF page 3');
      await tab();
      assert.equal(await run('document.activeElement.tagName'), 'SUMMARY');
      assert.equal(await run('document.activeElement.parentElement.open'), true);
      await space();
      assert.equal(await run('document.activeElement.parentElement.open'), false);
      await space();
      await tab();
      assert.equal(await run('document.activeElement.getAttribute("aria-label")'), 'Open lecture.pdf in Brightspace');
      await space();
      await tab();
      await space();
      await text('.source-preview [role=status]', 'Sample sources approved.');
    } finally {
      contents.debugger.detach();
    }

    await question(' '.repeat(4) + 'a'.repeat(QUESTION_MAX_LENGTH + 1));
    await button('Submit question');
    await text('#question-error', `Use ${QUESTION_MAX_LENGTH} characters or fewer.`);
    assert.equal(requests.length, 1);
    await lecture('920001');
    await question('  Explain the first example.  ');
    await button('Submit question');
    await text('.submission', 'lecture.pdf');
    assert.deepEqual(requests[1], { courseId: '910001', documentId: '920001', question: 'Explain the first example.' });
    await course('910002');
    await text('.question-panel [role=status]', 'no supported lecture PDFs');
    assert.equal(await run(`document.querySelector('button[type=submit]').disabled`), true);
    await button('Disconnect');
    await text('#connect-heading', 'Try CUNYAnimate');
    return;
  }

  await button('Connect sample account');
  if (scenario === 'empty') {
    await text('.courses [role=status]', 'This account has no courses.');
    return;
  }
  if (scenario === 'course-error') {
    await text('.courses [role=alert]', 'Could not load your courses');
    await button('Retry courses');
  }

  // CA-706: the course filter hides archived courses by default and switches the list.
  const showCourses = (view: string) => run(`(() => {
    const select = document.querySelector('#course-filter');
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, '${view}');
    select.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await waitFor(`document.querySelector('#course-filter')`, 'the course filter');
  await showCourses('archived');
  await text('.courses [role=status]', 'No archived courses.');
  await showCourses('current');
  await waitFor(`document.querySelector('.course-row')`, 'current courses again');

  await course('910001');
  if (scenario === 'slow-documents') {
    await text('.question-panel [role=status]', 'Loading lecture materials');
    await course('course-algorithms');
    await lecture('lecture-sorting');
    await delay(1_600);
    assert.deepEqual(await run(`[...document.querySelector('#lecture').options].map(option => option.value)`), ['', 'lecture-sorting']);
    await question('What is merge sort?');
    await button('Submit question');
    await text('.submission', 'sorting.pdf');
    assert.deepEqual(requests, [{ courseId: 'course-algorithms', documentId: 'lecture-sorting', question: 'What is merge sort?' }]);
    await course('910001');
    assert.equal(await run(`document.querySelector('#lecture').value`), '');
    return;
  }

  if (scenario === 'document-error') {
    await text('.question-panel [role=alert]', 'Could not load lecture materials');
    await button('Retry materials');
  }
  await lecture('920001');
  await question('How does the first lecture explain a stack?');
  await button('Submit question');

  switch (scenario) {
    case 'preview-empty':
      await text('.feedback', 'No matching passages were found.');
      assert.equal(await run(`document.querySelector('.source-preview')`), null);
      break;
    case 'preview-stale': {
      await text('.source-preview', 'PDF page 3');
      const previous = await run(`window.desktop.requestPreview({courseId:'910001', documentId:'920001', question:'A newer question'}).then(result => result.value.previewId)`);
      await button('Approve sample sources');
      await text('.feedback', 'Review sources again before approving.');
      assert.equal(await run(`document.querySelector('.source-preview')`), null);
      await question('What changes when an item is pushed?');
      await button('Submit question');
      await text('.submission', 'What changes when an item is pushed?');
      assert.equal(await run(`window.desktop.openPreviewSource(${literal(previous)}, '920001').then(result => result.error.code)`), 'source_link_unavailable');
      await button('Approve sample sources');
      await text('.feedback', 'Review sources again before approving.');
      await button('Submit question');
      await button('Approve sample sources');
      await text('.source-preview [role=status]', 'Sample sources approved.');
      await question('An edit should clear the approved passages.');
      assert.equal(await run(`document.querySelector('.source-preview')`), null);
      break;
    }
    case 'expired':
      await text('#connect-heading', 'Session expired');
      await waitFor(`document.activeElement.textContent === 'Reconnect sample account'`, 'focus on reconnect');
      await button('Reconnect sample account');
      await course('910001');
      break;
    case 'denied':
    case 'unavailable':
      await text('.feedback', scenario === 'denied' ? 'Access to this lecture was denied.' : 'This lecture is no longer available.');
      assert.equal(await run(`document.querySelector('#lecture option[value="920001"]')`), null);
      await course('course-algorithms');
      await lecture('lecture-sorting');
      break;
    case 'submit-error':
      await text('.feedback', 'Could not submit your question.');
      await button('Submit question');
      await text('.submission', 'Sample submission received');
      break;
    default:
      await text('.submission', 'Sample submission received');
  }
}
