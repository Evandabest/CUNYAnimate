import { BrightspaceError, type BrightspaceClient } from '@cunyanimate/brightspace';

type SmokeClient = Pick<BrightspaceClient<unknown>, 'origin' | 'connect' | 'listCourses' | 'downloadDocument'>;
type Selection = { courseId: string; documentId: string };

export function pilotSelection(args: string[]): Selection | undefined {
  const [course, document] = ['--course-id=', '--document-id='].map(prefix =>
    args.filter(argument => argument.startsWith(prefix)).map(argument => argument.slice(prefix.length)));
  if (course.length !== 1 || document.length !== 1 || ![course[0], document[0]].every(id => /^\d{1,128}$/.test(id))) return;
  return { courseId: course[0], documentId: document[0] };
}

export async function checkPilotPdf(client: SmokeClient, { courseId, documentId }: Selection, report: (message: string) => void) {
  await client.connect();
  report('Brightspace sign-in validated.');
  const courses = await client.listCourses();
  report('Brightspace enrollment listing passed.');
  if (!courses.some(course => course.courseId === courseId && course.canAccess)) {
    throw new BrightspaceError('access_denied', 'The selected enrollment is unavailable.');
  }
  const { bytes, metadata } = await client.downloadDocument(courseId, documentId);
  if (!bytes.byteLength || metadata.course_id !== courseId || metadata.document_id !== documentId) {
    throw new BrightspaceError('invalid_response', 'The downloaded PDF did not match the selected topic.');
  }
  report('Brightspace authorized PDF download passed.');
  const source = URL.parse(metadata.source_link);
  if (!source || source.protocol !== 'https:' || source.origin !== client.origin || source.username || source.password) {
    throw new BrightspaceError('invalid_source_link', 'The downloaded PDF has no valid tenant source link.');
  }
  report('Brightspace source link matches the tenant.');
}
