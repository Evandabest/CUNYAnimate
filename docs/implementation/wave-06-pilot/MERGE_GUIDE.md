# Wave 06 Merge Guide

[Wave 06 milestone](README.md) · [Final merge into main](../../../MERGE_GUIDE.md#final-merge-into-main)

Use the source checkpoint in the [Wave 05 handoff](README.md#wave-05-handoff) for synthetic preparation. Base pilot evidence branches on the qualified integration commit and use the approved installer checksum consistently across the four tracks. Merge each track’s shareable evidence into `integration/mvp`, assemble the joint readout, and decide whether to open the final release PR or run a corrective wave.

## Merge order and checks

| Ticket | Check on the integration branch after merging |
| --- | --- |
| [CA-601 Student use](CA-601.md) | Confirm the report records the number of participants who attempted and completed each step, usability findings, and candidate identity. Check that the shared summary contains no student identifiers or course excerpts. |
| [CA-602 Live access and data handling](CA-602.md) | Confirm the report identifies the scenarios actually exercised, the result of each, and any outstanding permission or privacy blocker. Verify that live and simulated results are labeled. |
| [CA-603 Candidate reliability](CA-603.md) | Check the run count, environment, completion rate, failure stages, and request-to-playable timing. Compare results with the Wave 05 thresholds using the recorded denominator and configuration. |
| [CA-604 Lesson quality and cost](CA-604.md) | Check that the quality review covers citation support, technical correctness, caption timing, and visual usefulness. Confirm that the cost per completed video accounts for failed and retried jobs and applies to the recorded configuration. |

## Watch for

- **Unlike evidence gets pooled.** Keep student sessions, controlled reliability trials, and lesson quality batches separate in the readout. Use the sample counts from each track and label pending or untested scenarios. If results come from more than one candidate, attribute findings to the corresponding SHA and configuration.
- **Raw pilot data slips into a PR.** Store only shareable summaries and synthetic reproductions in the repository. Review attachments as well as file diffs. Keep transcripts, screenshots with student details, and original restricted course files in the approved location for the pilot.
- **A fix changes the qualified candidate.** Compare the Wave 05 candidate with the final integration tip. A change to runtime code, dependencies, migrations, configuration, or packaging calls for a new build and requalification of affected checks. Keep prior results tied to the tested artifact.
- **A partial pilot gets presented as complete.** If access or approvals delayed live sessions, record the pilot as pending. If the team chooses to release a pre-pilot build, put that decision and the remaining conditions into the release PR.

## Combined check and final handoff

- [ ] Summarize usefulness, source accuracy, completion rate, latency, cost, and unresolved issues. Record the release decision against the Wave 05 criteria.
- [ ] Rerun the packaging and smoke checks on the final integration tip. Document any difference from the pilot candidate and the evidence for requalification where applicable.
- [ ] Follow the [final merge procedure](../../../MERGE_GUIDE.md#final-merge-into-main) to reconcile `main`, verify inclusion of ticket and fix commits, and open the release PR with the verified SHA and evidence.
