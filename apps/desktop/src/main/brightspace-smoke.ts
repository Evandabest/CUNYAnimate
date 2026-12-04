import { app } from 'electron';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { createDesktopBrightspaceClient } from '@cunyanimate/brightspace/electron';
import { checkPilotPdf, pilotSelection } from './brightspace-pilot.mts';

export async function runBrightspaceSmoke(): Promise<void> {
  let client: ReturnType<typeof createDesktopBrightspaceClient> | undefined;
  let outcome = 1;
  try {
    const selection = pilotSelection(process.argv);
    if (!selection) throw new BrightspaceError('pilot_selection_required', 'Specify one approved course and PDF topic.');
    client = createDesktopBrightspaceClient({
      lpVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LP_VERSION,
      leVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LE_VERSION,
    });
    await checkPilotPdf(client, selection, console.log);
    outcome = 0;
  } catch (error) {
    console.error(`Brightspace smoke failed (${error instanceof BrightspaceError ? error.code : 'unexpected_error'}).`);
  } finally {
    try {
      if (client) {
        await client.disconnect();
        console.log('Brightspace local sign-out completed.');
      }
    } catch {
      console.error('Brightspace smoke could not clear its saved session.');
      outcome = 1;
    }
    app.exit(outcome);
  }
}
