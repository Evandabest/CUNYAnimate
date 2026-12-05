import { setTimeout as delay } from 'node:timers/promises';
import brightspaceFixtures from '../../../../docs/implementation/wave-01-foundation/fixtures/ca-102/responses.json';
import connectedFixture from '../../../../packages/contracts/fixtures/v1/valid/connection-state-connected.json';
import expiredFixture from '../../../../packages/contracts/fixtures/v1/valid/connection-state-expired.json';
import { QUESTION_MAX_LENGTH, type ConnectionState, type CourseDocument, type CourseQuestion, type CourseWorkspaceAdapter } from '../shared/desktop';

const courses = brightspaceFixtures.scenarios.find((scenario) => scenario.name === 'two-page-courses')?.expected.courses;
const documents = brightspaceFixtures.scenarios.find((scenario) => scenario.name === 'course-with-pdf')?.expected.documents;
if (!courses?.length || !documents?.length) throw new Error('Missing the CA-102 workspace fixtures.');

const [firstCourse] = courses.map(course => ({ ...course, status: 'current' as const }));
const [firstLecture] = documents;
const secondCourse = { ...firstCourse, courseId: 'course-algorithms', title: 'Synthetic Algorithms', sourceUrl: null };
const courseCatalog = [...courses.map(course => ({ ...course, status: 'current' as const })), secondCourse];
const documentCatalog: CourseDocument[] = [
  { ...firstLecture, supported: true },
  { ...firstLecture, documentId: 'slides-pptx', title: 'slides.pptx', sourceUrl: null, revisionHint: null, supported: false },
  { ...firstLecture, courseId: secondCourse.courseId, documentId: 'lecture-sorting', title: 'sorting.pdf', sourceUrl: null, supported: true },
];

const errors = {
  session_expired: expiredFixture.error.message,
  access_denied: 'This lecture is no longer accessible.',
  document_unavailable: 'This lecture is no longer available.',
  course_unavailable: 'This course is unavailable.',
  internal_error: 'The request could not be completed.',
  invalid_question: `Enter a question of 1 to ${QUESTION_MAX_LENGTH} characters.`,
};

function failure(code: keyof typeof errors) {
  return { ok: false as const, error: { code, message: errors[code] } };
}

export function workspaceScenario() {
  return process.argv.find((argument) => argument.startsWith('--workspace-fixture='))?.split('=')[1] ?? 'ready';
}

export function createFixtureWorkspace(scenario: string): CourseWorkspaceAdapter {
  const listedCourses = scenario === 'empty' ? [] : courseCatalog;
  let state: ConnectionState['state'] = 'signed_out';
  let connection = 0;
  let failed = false;
  let unavailableDocument: string | undefined;

  function connectionState(): ConnectionState {
    const payload = state === 'session_expired' ? expiredFixture : connectedFixture;
    return {
      contract_version: '1.0.0',
      account_id: state === 'signed_out' ? null : payload.account_id,
      updated_at: new Date().toISOString(),
      state,
      ...(state === 'session_expired' ? { error: expiredFixture.error } : {}),
    };
  }

  function failOnce(name: string) {
    if (scenario !== name || failed) return false;
    failed = true;
    return true;
  }

  function availableDocuments(courseId: string) {
    return documentCatalog.filter((document) => document.courseId === courseId && document.documentId !== unavailableDocument);
  }

  function accessibleCourse(courseId: string) {
    return listedCourses.some((course) => course.courseId === courseId && course.canAccess);
  }

  async function stillConnected(wait: number) {
    const start = connection;
    await delay(wait);
    return start === connection && state === 'connected';
  }

  return {
    async getConnectionState() { return connectionState(); },
    async connect() {
      ++connection;
      state = 'connected';
      return connectionState();
    },
    async disconnect() {
      ++connection;
      state = 'signed_out';
      return connectionState();
    },
    async listCourses() {
      if (!await stillConnected(150)) return failure('session_expired');
      if (failOnce('course-error')) return failure('internal_error');
      return { ok: true, value: listedCourses };
    },
    async listDocuments(courseId) {
      const wait = scenario === 'slow-documents' && courseId === firstCourse.courseId ? 1_500 : 150;
      if (!await stillConnected(wait)) return failure('session_expired');
      if (!accessibleCourse(courseId)) return failure('course_unavailable');
      if (failOnce('document-error')) return failure('internal_error');
      return { ok: true, value: availableDocuments(courseId) };
    },
    async clearCachedMaterials() {
      if (!await stillConnected(150)) return failure('session_expired');
      return { ok: true, value: null };
    },
    async submitQuestion(request: CourseQuestion) {
      if (!await stillConnected(150)) return failure('session_expired');
      if (!request || typeof request !== 'object') return failure('invalid_question');
      const { courseId, documentId, question } = request;
      const trimmed = typeof question === 'string' ? question.trim() : '';
      if (!trimmed || trimmed.length > QUESTION_MAX_LENGTH) return failure('invalid_question');
      if (!accessibleCourse(courseId)) return failure('course_unavailable');

      const options = availableDocuments(courseId).filter((document) => document.supported);
      if (!options.length || (documentId !== undefined && !options.some((document) => document.documentId === documentId))) {
        return failure('document_unavailable');
      }
      if (failOnce('expired')) {
        ++connection;
        state = 'session_expired';
        return failure('session_expired');
      }
      if (documentId && (failOnce('denied') || failOnce('unavailable'))) {
        unavailableDocument = documentId;
        return failure(scenario === 'denied' ? 'access_denied' : 'document_unavailable');
      }
      if (failOnce('submit-error')) return failure('internal_error');

      return { ok: true, value: { courseId, ...(documentId !== undefined ? { documentId } : {}), question: trimmed } };
    },
  };
}
