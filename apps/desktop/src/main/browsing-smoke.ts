import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import type { WebContents } from 'electron';
import { BrightspaceClient, BrightspaceError } from '@cunyanimate/brightspace';
import { lessonJobChannels, lessonLibraryChannels, materialLibraryChannels, sourceReviewChannels, workspaceChannels } from '../shared/desktop';

const secret = 'synthetic-session-sentinel';
const origin = 'https://brightspace.example.invalid';

export function createBrowsingFixture(restore: boolean, pdf?: Buffer) {
  const snapshot = { cookie: secret };
  let saved = restore ? snapshot : null;
  const fixture = {
    signInAttempts: 0,
    restores: 0,
    documentRequests: 0,
    nextDocuments: 'success' as 'success' | 'expired' | 'denied' | 'slow',
  };
  const client = new BrightspaceClient({
    origin,
    store: {
      async load() { ++fixture.restores; return saved; },
      async save(value: typeof snapshot) { saved = value; },
      async clear() { saved = null; },
    },
    browser: {
      async signIn(signal) {
        ++fixture.signInAttempts;
        await delay(150, undefined, { signal });
        if (fixture.signInAttempts === 1) throw new BrightspaceError('canceled', secret);
        return snapshot;
      },
      async open(value) {
        assert.equal(value.cookie, secret);
        return async (input) => {
          const url = new URL(String(input));
          assert.equal(url.origin, origin);
          if (url.pathname.endsWith('/whoami')) return Response.json({ Identifier: 123, session: secret });
          if (url.pathname.endsWith('/myenrollments/')) {
            return Response.json({
              Items: [{ OrgUnit: { Id: 910001, Name: 'Synthetic Connector Course', HomeUrl: `/d2l/home/910001?session=${secret}` }, Access: { CanAccess: true } }],
              PagingInfo: { HasMoreItems: false },
            });
          }
          if (pdf && url.pathname.endsWith('/910001/content/topics/920001/file')) {
            return new Response(new Uint8Array(pdf), { headers: { 'Content-Type': 'application/pdf' } });
          }
          assert.ok(url.pathname.endsWith('/910001/content/toc'));
          ++fixture.documentRequests;
          const behavior = fixture.nextDocuments;
          fixture.nextDocuments = 'success';
          if (behavior === 'denied' || behavior === 'expired') {
            return Response.json({ message: secret }, { status: behavior === 'denied' ? 403 : 401 });
          }
          // Ignore cancellation in the synthetic transport so a response really arrives late.
          if (behavior === 'slow') await delay(750);
          return Response.json({
            Modules: [{ Title: 'Synthetic Module', Topics: [{ TopicId: 920001, Title: 'connector-lecture.pdf', TopicType: 1, Url: `/lecture.pdf?session=${secret}`, token: secret }] }],
          });
        };
      },
    },
  });
  return { fixture, client, isSaved: () => !!saved };
}

export async function checkBrightspaceBrowsing(contents: WebContents, setup: ReturnType<typeof createBrowsingFixture>, restore: boolean,
  exerciseJobs = false) {
  const run = (code: string) => contents.executeJavaScript(code);
  const { fixture, isSaved } = setup;
  async function until(check: () => unknown, label: string) {
    const deadline = Date.now() + 5_000;
    do {
      if (await check()) return;
      await delay(35);
    } while (Date.now() < deadline);
    throw new Error(`Timed out waiting for ${label}.`);
  }
  async function visible(selector: string, value: string) {
    await until(() => run(`!!document.querySelector(${JSON.stringify(selector)})?.textContent.includes(${JSON.stringify(value)})`), value);
  }
  async function click(selector: string, value?: string) {
    const target = value ? `[...document.querySelectorAll(${JSON.stringify(selector)})].find(node => node.textContent === ${JSON.stringify(value)} && !node.disabled)`
      : `document.querySelector(${JSON.stringify(selector)})`;
    await until(() => run(`Boolean(${target})`), value ?? selector);
    await run(`${target}.click()`);
  }

  assert.deepEqual(await run('Object.keys(window.desktop).sort()'), [...Object.keys(workspaceChannels), ...Object.keys(sourceReviewChannels), ...Object.keys(lessonJobChannels), ...Object.keys(materialLibraryChannels), ...Object.keys(lessonLibraryChannels), 'mode'].sort());
  assert.equal(await run('window.desktop.mode'), 'brightspace');
  assert.deepEqual(await run('[typeof require, typeof process, typeof Buffer, typeof window.electron, document.cookie]'),
    ['undefined', 'undefined', 'undefined', 'undefined', '']);

  if (!restore) {
    await visible('.connection-status', 'Not signed in');
    await visible('#connect-heading', 'Connect your CUNY account');
    assert.equal(await run(`document.querySelector('.connection-panel').textContent.includes('Connect sample account')`), false);
    assert.deepEqual(await run(`Promise.all([
      window.desktop.connect('unexpected'), window.desktop.disconnect('unexpected'),
      window.desktop.getConnectionState('unexpected'), window.desktop.listCourses('unexpected'),
      window.desktop.listDocuments(), window.desktop.listDocuments(910001),
      window.desktop.listDocuments('../910001'), window.desktop.listDocuments('910001', 'unexpected'),
      window.desktop.submitQuestion({courseId:'910001', question:'How?', unexpected:true}),
      window.desktop.getLessonJob('../job'), window.desktop.cancelLessonJob('job-id', 'unexpected'), window.desktop.retryLessonJob(),
    ]).then(results => results.map(result => result.error.code))`), Array(12).fill('invalid_request'));
    assert.equal(fixture.signInAttempts, 0);
    assert.equal(fixture.documentRequests, 0);
    assert.equal(await run(`window.desktop.listCourses().then(result => result.error.code)`), 'session_expired');
    await click('button', 'Sign in to Brightspace');
    await visible('[role=alert]', 'Brightspace sign-in was canceled');
    assert.equal(isSaved(), false);
    assert.equal(await run(`window.desktop.listCourses().then(result => result.error.code)`), 'session_expired');
    await click('button', 'Sign in to Brightspace');
  }

  await visible('.connection-status', 'Brightspace connected');
  await visible('.courses', 'Synthetic Connector Course');
  assert.equal(await run(`document.querySelector('#course-filter').labels[0].textContent`), 'Course status');
  await click('.manage-menu .menu-button');
  await visible('.manage-menu .menu-list:not([hidden])', 'Refresh courses');
  await run(`document.querySelector('.manage-menu .menu-button').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
  await until(() => run(`document.activeElement === document.querySelector('.manage-menu .menu-button') &&
    document.activeElement.getAttribute('aria-expanded') === 'false'`), 'closed Manage menu with focus restored');
  assert.equal(fixture.restores, 1);
  assert.equal(fixture.signInAttempts, restore ? 0 : 2);
  assert.equal(isSaved(), true);

  if (exerciseJobs) {
    await click('.course-row[data-course-id="910001"]');
    await click('#course-tab-lessons');
    await visible('.lesson-empty p', 'No lessons yet');
    await click('.lesson-empty button', 'Ask a question');
    await until(() => run(`document.activeElement === document.querySelector('#question')`), 'focused Ask question');
    await visible('#lecture', 'connector-lecture.pdf');
    await run(`{
      const lecture = document.querySelector('#lecture');
      lecture.value = '920001';
      lecture.dispatchEvent(new Event('change', { bubbles: true }));
      const input = document.querySelector('#question');
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(input, 'What is replacementphrase?');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }`);
    await click('button', 'Review sources');
    await visible('.source-preview', 'PDF page 2');
    await click('button', 'Approve and generate lesson');
    await visible('[aria-labelledby="lesson-job-heading"] [role=status]', 'Planning the lesson');
    await click('button', 'Cancel lesson');
    await visible('[aria-labelledby="lesson-job-heading"] [role=status]', 'Lesson generation canceled');
    await click('button', 'Retry lesson');
    await visible('[aria-labelledby="lesson-job-heading"] [role=status]', 'Lesson completed · Attempt 2');
    const player = '#lesson-job-heading ~ .lesson-view';
    const sources = `${player} .lesson-sources`;
    await visible(sources, 'Open page');
    const sourcesHeight = await run(`document.querySelector(${JSON.stringify(sources)}).getBoundingClientRect().height`);
    await click(`${player} .prompt-button`);
    await visible('#lesson-job-heading ~ .lesson-view .lesson-prompt:not([hidden])', 'What is replacementphrase?');
    assert.equal(await run(`document.querySelector(${JSON.stringify(sources)}).getBoundingClientRect().height`), sourcesHeight);
    await click(`${sources} button`, 'Open page');
    await until(() => run(`!!document.querySelector('${player} .pdf-pane iframe')`), 'lecture PDF viewer');
    assert.equal(await run(`document.querySelector('${player} .pdf-pane').nextElementSibling.classList.contains('study')`), true);
    await click(`${player} .pdf-pane button`, 'Close PDF');
    await click('#lesson-job-heading ~ .lesson-view .lesson-actions button', 'Regenerate');
    await until(() => run(`document.activeElement === document.querySelector('#question') &&
      document.querySelector('#question').value === 'What is replacementphrase?'`), 'focused regeneration draft');
    await click('button', 'Disconnect');
    await visible('#connect-heading', 'Connect your CUNY account');
    assert.equal(await run(`document.querySelector('#lesson-job-heading')`), null);
    return;
  }

  if (!restore) {
    fixture.nextDocuments = 'denied';
    await click('.course-row[data-course-id="910001"]');
    await visible('[role=alert]', 'Brightspace denied access');
    await visible('.connection-status.is-warning', 'Materials access denied');
    await click('button', 'Retry materials');
  } else {
    await click('.course-row[data-course-id="910001"]');
  }
  await visible('#lecture', 'connector-lecture.pdf');
  await visible('.connection-status.is-connected', 'Brightspace connected');
  assert.equal(await run(`document.querySelector('button[type=submit]').textContent.trim()`), 'Review sources');
  const metadata = await run(`Promise.all([
    window.desktop.getConnectionState(), window.desktop.listCourses(), window.desktop.listDocuments('910001'),
    window.desktop.submitQuestion({courseId:'910001', documentId:'920001', question:'How?'})
  ])`);
  assert.ok(!JSON.stringify(metadata).includes(secret));
  assert.equal(metadata[1].value[0].sourceUrl, `${origin}/d2l/home/910001`);
  assert.equal(metadata[2].value[0].sourceUrl, `${origin}/lecture.pdf`);
  assert.equal(metadata[2].value[0].documentId, '920001');
  assert.equal(metadata[3].error.code, 'preview_unavailable');
  assert.equal(await run("window.desktop.clearCachedMaterials('unexpected').then(result => result.error.code)"), 'invalid_request');

  if (!restore) {
    fixture.nextDocuments = 'expired';
    await click('button', 'Refresh materials');
    await visible('#connect-heading', 'Session expired');
    await click('button', 'Sign in again');
    await visible('.courses', 'Synthetic Connector Course');
    await click('.course-row[data-course-id="910001"]');
    await visible('#lecture', 'connector-lecture.pdf');
  }

  const previousRequests = fixture.documentRequests;
  fixture.nextDocuments = 'slow';
  await click('button', 'Refresh materials');
  await until(() => fixture.documentRequests > previousRequests, 'the delayed connector request');
  await click('button', 'Disconnect');
  await visible('#connect-heading', 'Connect your CUNY account');
  await delay(850);
  assert.equal(await run(`document.querySelector('#lecture')`), null);
  assert.equal(await run(`window.desktop.getConnectionState().then(status => status.state)`), 'signed_out');
  assert.equal(fixture.restores, 1);
  assert.equal(isSaved(), false);
}
