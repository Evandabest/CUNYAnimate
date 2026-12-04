import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checkPilotPdf, pilotSelection } from '../src/main/brightspace-pilot.mts';

const selected = { courseId: '091', documentId: '0037' };

test('the live smoke requires exactly one numeric course and PDF topic', () => {
  assert.deepEqual(pilotSelection(['--course-id=091', '--document-id=0037']), selected);
  for (const args of [[], ['--course-id=091'], ['--course-id=091', '--document-id=broken'],
    ['--course-id=091', '--document-id=0037', '--document-id=9000']]) {
    assert.equal(pilotSelection(args), undefined);
  }
});

function harness({ canAccess = true, source = 'https://brightspace.example.invalid/fixture.pdf?private=synthetic' } = {}) {
  const downloadCalls = [];
  const stages = [];
  const client = {
    origin: 'https://brightspace.example.invalid',
    async connect() {},
    async listCourses() {
      return [{ courseId: 'other', canAccess: true }, { courseId: selected.courseId, canAccess }];
    },
    async downloadDocument(course_id, document_id) {
      downloadCalls.push([course_id, document_id]);
      return { bytes: Buffer.from('%PDF-1.4 synthetic'), metadata: { course_id, document_id, source_link: source } };
    },
  };
  return { downloadCalls, stages, run: () => checkPilotPdf(client, selected, message => stages.push(message)) };
}

test('downloads only the approved selection and emits only fixed stage outcomes', async () => {
  const fixture = harness();
  await fixture.run();
  assert.deepEqual(fixture.downloadCalls, [[selected.courseId, selected.documentId]]);
  assert.deepEqual(fixture.stages, [
    'Brightspace sign-in validated.',
    'Brightspace enrollment listing passed.',
    'Brightspace authorized PDF download passed.',
    'Brightspace source link matches the tenant.',
  ]);
});

test('records sign-in and retrieval independently when access or the link fails', async () => {
  const denied = harness({ canAccess: false });
  await assert.rejects(denied.run(), { code: 'access_denied' });
  assert.deepEqual(denied.downloadCalls, []);
  assert.equal(denied.stages.length, 2);
  const wrongTenant = harness({ source: 'https://other.example.invalid/fixture.pdf' });
  await assert.rejects(wrongTenant.run(), { code: 'invalid_source_link' });
  assert.equal(wrongTenant.stages.length, 3);
});
