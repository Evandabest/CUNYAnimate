# Wave 02 Merge Guide

[Wave 02 milestone](README.md) · [Shared merge procedure](../../../MERGE_GUIDE.md#merge-a-wave)

Start from the verified Wave 01 SHA. This wave brings together four independently testable components. Use the shared fixtures to make sure the desktop, Brightspace client, index, and storyboard planner agree before wiring them together in Wave 03.

## Merge order and checks

| Ticket | Check on the integration branch after merging |
| --- | --- |
| [CA-201 Course workspace](CA-201.md) | Submit a valid fixture course and question. Repeat with an empty course, unavailable material, and an expired session. Check keyboard access to course and lecture selection. |
| [CA-202 Direct Brightspace client](CA-202.md) | Run the pagination, expired-session, and denied-download fixtures. For an authorized live smoke test, use institution-hosted sign-in and retrieve one permitted PDF. |
| [CA-203 PDF ingestion](CA-203.md) | Ingest a synthetic PDF, sync identical bytes again, and then sync a changed revision. Confirm searchable text and page references follow the new revision. Introduce a failed update and confirm the previous usable index survives. |
| [CA-204 OpenAI script and storyboard](CA-204.md) | Check the valid fixture output, rejection of unknown citations and cues, and the structured result for insufficient or conflicting evidence. Verify a valid result produces a frozen script suitable for Microsoft TTS. |

## Watch for

- **Fixture and client identity drift.** A and B should compare course and file identifiers, pagination results, and error states after the merge. Treat external IDs as opaque. Preserve the distinction between an empty course and an expired or denied session.
- **Brightspace dependency creep.** Check the integrated dependency setup to confirm Electron can import the reused TypeScript directly. A and B should verify sign-in and session handling stay in privileged code and that session files are excluded from commits and test output.
- **Broken citation coordinates.** C and D should walk a fixture from extracted text to a storyboard citation. Use the contract’s PDF page convention consistently and preserve the document revision. A page that displays a printed number different from its position in the PDF is a useful check.
- **Unclear ingestion failures.** Check that oversized, corrupt, encrypted, and image-only PDFs produce distinct outcomes where the contract specifies them. The UI needs an actionable response when the pipeline cannot index a file.

## Combined check and handoff

- [ ] Run the desktop and client fixture suites, PDF migration and indexing checks, and planner fixture checks from a fresh checkout.
- [ ] Record the result of direct API access if an authorized account is available. If only fixture evidence is available, record that separately and carry live sign-in and retrieval forward as an open check.
- [ ] Record the verified SHA and any contract clarifications for [Wave 03](../wave-03-grounding-and-rendering/README.md).
