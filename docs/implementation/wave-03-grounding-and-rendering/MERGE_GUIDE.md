# Wave 03 Merge Guide

[Wave 03 milestone](README.md) · [Shared merge procedure](../../../MERGE_GUIDE.md#merge-a-wave)

Start from the verified Wave 02 SHA. Verify two paths on the merged branch. The source path goes from desktop sign-in and sync to a course-scoped evidence preview and OpenAI script validation. The media path takes a fixed script through Microsoft TTS or fixture audio, uses measured audio to build a timeline, and renders the MP4 with Agent Video Toolkit.

## Merge order and checks

| Ticket | Check on the integration branch after merging |
| --- | --- |
| [CA-301 Sign-in and browsing](CA-301.md) | Open the course UI through the preload interface, list materials, and check expired-session recovery. Verify that the renderer never receives Brightspace session material. |
| [CA-302 Brightspace sync adapter](CA-302.md) | Run the development sync command for a selected PDF. Compare the file revision and source metadata going into Flask with what arrives in the index. Check a partial failure and an unchanged file. |
| [CA-303 Evidence preview](CA-303.md) | Query the indexed document, restrict the search to the selected lecture, and resolve the preview to the displayed passages. Change the underlying revision and confirm the stale preview asks for a refresh. |
| [CA-304 Storyboard renderer](CA-304.md) | Render and play the fixed MP4 fixture. Compare caption timing with the synthesized narration, check the source manifest, and confirm an interrupted render releases its workspace. |

## Watch for

- **Desktop and sync wiring collisions.** A owns preload and the UI. B owns direct client calls and the sync adapter. If both branches touch the same entry point, keep one connection lifecycle and verify reconnect and sync together after resolving the conflict.
- **Source identity lost in transit.** B and C should follow account, course, document, revision, and origin link through sync and retrieval. Query two courses with the same search terms and try to resolve the first preview from the second account. Check for a scoped result or a rejection as appropriate.
- **Preview and storyboard disagreement.** C and D should verify that each storyboard reference maps to the exact revision and page shown in the preview. Use the fixture interface for this check even if live Brightspace access is pending.
- **Timing based on a script estimate.** D should change the length of one audio fixture and verify that later scenes, visual cues, and captions shift accordingly. Confirm the toolkit waits for the recorded speech and the manifest ties the caption and audio assets to the same script revision.

## Combined check and handoff

- [ ] Walk a PDF through sync, retrieval, and storyboard validation using the development harness. Use an authorized lecture if available and record the live access result separately from fixture results.
- [ ] Render the fixed storyboard and record playback, captions, source references, and baseline render time. Link sample output generated from shareable material only.
- [ ] Record the verified SHA and known limitations for [Wave 04](../wave-04-end-to-end-mvp/README.md).
