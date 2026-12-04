import { app } from 'electron';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { createDesktopBrightspaceClient } from '@cunyanimate/brightspace/electron';

const unavailablePdfCodes = new Set(['access_denied', 'document_unavailable', 'file_too_large', 'invalid_pdf']);

export async function runBrightspaceSmoke(): Promise<void> {
  let client: ReturnType<typeof createDesktopBrightspaceClient> | undefined;
  let outcome = 1;
  try {
    client = createDesktopBrightspaceClient({
      lpVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LP_VERSION,
      leVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LE_VERSION,
    });
    await client.connect();
    console.log('Brightspace sign-in validated.');
    const courses = await client.listCourses();
    console.log('Brightspace enrollment listing passed.');
    search: for (const course of courses) {
      if (!course.canAccess) continue;
      let documents;
      try {
        documents = await client.listDocuments(course.courseId);
      } catch (error) {
        if (error instanceof BrightspaceError && ['access_denied', 'resource_unavailable'].includes(error.code)) continue;
        throw error;
      }
      for (const document of documents) {
        try {
          await client.downloadDocument(course.courseId, document.documentId);
        } catch (error) {
          if (error instanceof BrightspaceError && unavailablePdfCodes.has(error.code)) continue;
          throw error;
        }
        console.log('Brightspace authorized PDF download passed.');
        outcome = 0;
        break search;
      }
    }
    if (outcome) console.log('Brightspace PDF check pending. No accessible PDF within the download limit was found.');
  } catch (error) {
    console.error(`Brightspace smoke failed (${error instanceof BrightspaceError ? error.code : 'unexpected_error'}).`);
  } finally {
    try {
      await client?.disconnect();
    } catch {
      console.error('Brightspace smoke could not clear its saved session.');
      outcome = 1;
    }
    app.exit(outcome);
  }
}
