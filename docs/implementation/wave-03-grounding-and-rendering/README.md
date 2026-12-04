# Wave 03 — Prove source grounding and rendering

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

The verified Wave 02 implementation is at `551e74d0859460a38b87baa6547801315089d375`. Use that commit as the common implementation base for the four tickets below, which can run in parallel. [Wave 02 verification](../wave-02-core-components/SMOKE_TEST.md)

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-301 — Wire sign-in and browsing into the desktop app](CA-301.md) | A · Desktop | [CA-201](../wave-02-core-components/CA-201.md), [CA-202](../wave-02-core-components/CA-202.md) |
| [CA-302 — Connect Brightspace downloads to ingestion](CA-302.md) | B · Brightspace | [CA-202](../wave-02-core-components/CA-202.md), [CA-203](../wave-02-core-components/CA-203.md) |
| [CA-303 — Retrieve course evidence and create a source preview](CA-303.md) | C · Local service | [CA-203](../wave-02-core-components/CA-203.md) |
| [CA-304 — Render and caption a fixed storyboard](CA-304.md) | D · Generation | [CA-204](../wave-02-core-components/CA-204.md) |

## Execution sequence

1. Use the synthetic stack lesson for the combined smoke case. Put the [approved stack excerpt](../../../services/generation/ca204/fixtures/approved_evidence.json) on physical PDF page 3 and ask “How do push and pop change a stack?” Expect the preview and validated storyboard to cite page 3 of the active revision.
2. In parallel, connect the desktop browsing bridge, build the PDF sync adapter, implement the preview route, and integrate Microsoft TTS and Agent Video Toolkit using the fixed storyboard. Use stub consumers or producers at any boundary another ticket is implementing in this wave.
3. On the merged build, use the development harness to sync the fixture or a permitted lecture, request a preview, and validate a storyboard against those passages. Force a revision change and verify the preview can no longer approve the old evidence.
4. Start with the fixed script, finish synthesizing or loading fixture audio, then render with the measured timeline. Record the MP4, visual and caption sync checks, source manifest, and runtime baseline before handing off.

## Milestone exit check

Sign in and index a permitted lecture through the desktop connector when authorized access is available. Exercise the sync adapter and source-preview API through the development harness. Retrieve relevant pages for representative questions and run approved evidence through storyboard validation. Render a playable MP4 with captions from a fixed storyboard fixture. Verify course isolation using fixtures that share terminology across courses.

[Next wave](../wave-04-end-to-end-mvp/README.md)
