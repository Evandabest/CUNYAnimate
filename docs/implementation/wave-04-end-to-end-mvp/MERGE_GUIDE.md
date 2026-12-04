# Wave 04 Merge Guide

[Wave 04 milestone](README.md) · [Shared merge procedure](../../../MERGE_GUIDE.md#merge-a-wave)

Start from the verified Wave 03 SHA. This is the first wave where the full student workflow is available. The fragile boundary is between the desktop, the persistent job state in Flask, and the worker’s output files. Run the combined checks with a fresh profile and with a Wave 03 schema-version-3 database containing a synthetic indexed PDF. See the [Wave 03 verification record](../wave-03-grounding-and-rendering/SMOKE_TEST.md) for the baseline.

## Merge order and checks

| Ticket | Check on the integration branch after merging |
| --- | --- |
| [CA-401 Source review and library UI](CA-401.md) | Use the fixture service to check source approval, progress, errors, keyboard playback, captions, and library actions. Repeat against Flask after the other three tickets are merged. |
| [CA-402 Source and session lifecycle](CA-402.md) | Check logout, account switching, removed materials, and stale references. Start a sync before switching accounts and verify that its late response has no effect in the new account. |
| [CA-403 Durable jobs and library operations](CA-403.md) | Check job ID creation, legal state transitions, restart recovery, cancellation, and replay or deletion of a completed video. Confirm two workers cannot claim the same queued job. |
| [CA-404 Worker limits and media validation](CA-404.md) | Check normal output plus a malformed artifact, stalled render, and failed voice request. Confirm failures release resources and never produce a playable library entry. |

## Watch for

- **The UI and API interpret job state differently.** A, C, and D should compare status enums, progress fields, and failure codes. A worker returning files is an intermediate state. The job becomes completed after validation and publication succeed. Retry and regeneration should use the behavior agreed in the API contract.
- **Provider failure reaches a later stage.** C and D should fail the OpenAI script call and Microsoft TTS separately. Invalid script output should stop before synthesis, and synthesis failure should stop before any toolkit render starts.
- **Revocation races.** B and C should run account-switch and logout tests with work actively in flight. Check both sync and generation callbacks. Completed results should remain scoped to the originating account, and invalidated operations should never publish after the session changes.
- **Database and media disagree after interruption.** C and D should stop the app between media creation and database publication and restart it. Verify recovery removes partial outputs or reconciles them with the recorded job, according to the contract. Repeat while cancellation races with completion.
- **Deletion and migrations regress an existing profile.** C should test the previous wave’s synthetic database before declaring migrations ready. Check that deleting a video updates both the library and private media storage, and that clearing cached course material follows the documented behavior for saved videos.

## Combined check and handoff

- [ ] Use the Wave 03 synthetic stack lesson with its source excerpt on physical PDF page 3. Sync it, approve the preview, generate a video, confirm captions and the source revision and page, replay it after restart, then delete it. Exercise the same path using keyboard controls.
- [ ] Repeat with an expired session, a stale preview, an interrupted render, a canceled job, and an account switch. Record the visible message and final stored state for each case.
- [ ] Record live Brightspace, OpenAI, and Azure Speech results separately when authorized access and credentials are available.
- [x] Record the fixture-tested SHA, migration status, and open recovery and desktop checks for [Wave 05](../wave-05-release-candidate/README.md). See the [Wave 04 verification record](SMOKE_TEST.md).
