import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createLocalIngestionClient, LocalIngestionError } from '../src/main/document-sync.mts';
import { createLessonLibrary, readLessons } from '../src/main/lesson-library.mts';

const account = { accountId: 'acct-1', scopeToken: 'scope-1' };
const sources = { async runScoped(work) { return { generation: 1, value: await work(account, AbortSignal.timeout(1000)) }; } };
const video = {
  contract_version: '1.0.0', video_id: 'vid-1', job_id: 'job-1', course_id: 'course-1', duration_seconds: 98.3,
  created_at: '2026-12-05T00:37:23+00:00', sources: [{ page: 1 }, { page: 2 }], captions_format: 'vtt', media: {},
};

test('readLessons maps the service listing and rejects malformed entries', () => {
  assert.deepEqual(readLessons({ contract_version: '1.0.0', videos: [video] }), [{
    videoId: 'vid-1', jobId: 'job-1', courseId: 'course-1', durationSeconds: 98.3, createdAt: '2026-12-05T00:37:23+00:00', sourcePages: 2,
    title: 'Untitled lesson', question: '',
  }]);
  assert.throws(() => readLessons({ contract_version: '1.0.0', videos: [{ ...video, video_id: '../x' }] }), LocalIngestionError);
  assert.throws(() => readLessons({ videos: [] }), LocalIngestionError);
});

test('media requests carry the token, scope and a valid range only', async () => {
  const calls = [];
  const fetcher = async (url, init) => {
    calls.push({ url: String(url), headers: init.headers });
    return new Response('abc', { status: 206, headers: { 'Content-Type': 'video/mp4', 'Content-Range': 'bytes 0-2/10', 'Set-Cookie': 'x' } });
  };
  const library = createLessonLibrary(sources, createLocalIngestionClient('http://127.0.0.1:8750', 'token', fetcher));
  const response = await library.media('vid-1', 'video', 'bytes=0-2');
  assert.equal(response.status, 206);
  assert.equal(response.headers.get('Content-Range'), 'bytes 0-2/10');
  assert.equal(response.headers.get('Set-Cookie'), null);
  assert.equal(await response.text(), 'abc');
  assert.deepEqual(calls[0], { url: 'http://127.0.0.1:8750/v1/videos/vid-1/media/video',
    headers: { Authorization: 'Bearer token', 'X-Account-Scope': 'scope-1', Range: 'bytes=0-2' } });
  await library.media('vid-1', 'captions', 'bytes=0-2, 5-6');
  assert.equal(calls[1].headers.Range, undefined);
  assert.equal((await library.media('../etc', 'video', null)).status, 404);
  assert.equal(calls.length, 2);
});

test('list and delete report failures as workspace errors', async () => {
  let status = 200;
  const fetcher = async (url, init) => init.method === 'DELETE'
    ? new Response(null, { status })
    : new Response(JSON.stringify({ contract_version: '1.0.0', videos: [video] }), { status: 200 });
  const library = createLessonLibrary(sources, createLocalIngestionClient('http://127.0.0.1:8750', 'token', fetcher));
  assert.equal((await library.listLessons()).value[0].videoId, 'vid-1');
  assert.deepEqual(await library.deleteLesson('vid-1'), { ok: true, value: null });
  status = 404;
  assert.equal((await library.deleteLesson('vid-1')).error.code, 'video_not_found');
  assert.equal((await createLessonLibrary().listLessons()).ok, false);
});

test('lessons carry their title and prompt and can be renamed (CA-708)', async () => {
  const calls = [];
  const fetcher = async (url, init) => {
    calls.push({ method: init.method, body: init.body });
    if (init.method === 'PATCH') {
      const { title } = JSON.parse(init.body);
      return new Response(JSON.stringify({ ...video, title, question: 'Why LIFO?' }), { status: 200 });
    }
    return new Response(JSON.stringify({ contract_version: '1.0.0', videos: [{ ...video, title: 'Stacks', question: 'Why LIFO?' }, video] }), { status: 200 });
  };
  const library = createLessonLibrary(sources, createLocalIngestionClient('http://127.0.0.1:8750', 'token', fetcher));
  const [named, older] = (await library.listLessons()).value;
  assert.equal(named.title, 'Stacks');
  assert.equal(named.question, 'Why LIFO?');
  assert.equal(older.title, 'Untitled lesson');
  const renamed = await library.renameLesson('vid-1', 'Stack basics');
  assert.equal(renamed.value.title, 'Stack basics');
  assert.deepEqual(JSON.parse(calls.at(-1).body), { contract_version: '1.0.0', title: 'Stack basics' });
});

test('lesson detail maps timed scenes and opens only Brightspace links it cites (CA-710)', async () => {
  const detail = { ...video, scenes: [
    { id: 'intro', start_seconds: 0, end_seconds: 12.5, sources: [{ document_id: 'doc-1', page: 3, origin_link: 'https://brightspace.example.edu/d2l/le/content/1/viewContent/doc-1/View' }] },
    { id: 'evil', start_seconds: 12.5, end_seconds: 20, sources: [{ document_id: 'doc-2', page: 1, origin_link: 'https://evil.example.com/' }] },
  ] };
  const fetcher = async () => new Response(JSON.stringify(detail), { status: 200 });
  const opened = [];
  const library = createLessonLibrary(sources, createLocalIngestionClient('http://127.0.0.1:8750', 'token', fetcher), {
    origin: 'https://brightspace.example.edu', openExternal: async (url) => { opened.push(url); },
  });
  const lesson = await library.getLesson('vid-1');
  assert.deepEqual(lesson.value.scenes[0], { id: 'intro', startSeconds: 0, endSeconds: 12.5, sources: [{ documentId: 'doc-1', page: 3, hasLink: true }] });
  assert.equal((await library.openLessonSource('vid-1', 'doc-1')).ok, true);
  assert.equal((await library.openLessonSource('vid-1', 'doc-2')).error.code, 'source_link_unavailable');
  assert.equal((await library.openLessonSource('vid-1', 'doc-9')).error.code, 'source_link_unavailable');
  assert.deepEqual(opened, ['https://brightspace.example.edu/d2l/le/content/1/viewContent/doc-1/View']);
});

test('readLecturePdf returns bytes or a plain message (CA-711)', async () => {
  const bytes = new Uint8Array([37, 80, 68, 70]);
  const ok = createLessonLibrary(sources, createLocalIngestionClient('http://127.0.0.1:8750', 'token', async () => new Response('{}')), {
    readPdf: async () => bytes,
  });
  assert.deepEqual((await ok.readLecturePdf('101', 'doc-1')).value, bytes);
  const broken = createLessonLibrary(sources, undefined, { readPdf: async () => { throw new Error('secret detail'); } });
  const failed = await broken.readLecturePdf('101', 'doc-1');
  assert.equal(failed.error.code, 'pdf_unavailable');
  assert.doesNotMatch(failed.error.message, /secret/);
  assert.equal((await createLessonLibrary().readLecturePdf('101', 'doc-1')).error.code, 'pdf_unavailable');
});
