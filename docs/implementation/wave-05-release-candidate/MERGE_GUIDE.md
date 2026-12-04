# Wave 05 Merge Guide

[Wave 05 milestone](README.md) · [Shared release candidate procedure](../../../MERGE_GUIDE.md#capture-and-test-the-release-candidate)

Use the starting point and ownership in the [Wave 05 handoff](README.md). Merge tickets in ID order. CA-501 can verify desktop behavior with the CA-403 fixture worker, and CA-503 can verify service behavior with deterministic provider fixtures. Once CA-504 lands, rerun the desktop and service checks through the production worker adapter with synthetic inputs. Package the final Wave 05 integration commit after the combined check passes.

## Merge order and checks

| Ticket | Integration check to run for this ticket |
| --- | --- |
| [CA-501 Desktop installer](CA-501.md) | Verify approval creates a scoped job, the library plays the completed fixture with WebVTT captions, and cancel, retry, and delete work. Repeat on the final installer with the production worker adapter. |
| [CA-502 Brightspace access and consent](CA-502.md) | Review the access, material-use permissions, and consent records. Check logout and cache controls with fixtures and compare the approved disclosure with the final candidate settings. |
| [CA-503 Security and reliability checks](CA-503.md) | Verify schema 3-to-4 migration, job and scope recovery, and media publication on fresh and upgraded profiles. Repeat the applicable regressions on the final installer. |
| [CA-504 Quality, cost, and latency targets](CA-504.md) | Verify the production worker returns validated artifacts under the job workspace and that the service publishes the result. Measure submission-to-playable latency after the combined check. |

## Watch for

- **Developer tools hiding missing bundled files.** A and D should launch from the installed app outside the repository on a machine without the development environment. Check service startup, binary discovery, app-data paths, and media playback under the installed app’s permissions.
- **Consent and active configuration diverge.** B and D should compare the approved disclosure against what OpenAI receives for scripting and what Microsoft TTS receives for narration. Check that the toolkit renders locally and keep both credentials external to the installer and repository. Record unresolved access or content permission as a live-pilot blocker.
- **Candidate provenance becomes ambiguous.** Keep the commit SHA, installer checksum, pilot OS, build command, test results, and non-secret provider configuration together. If a runtime fix changes the installer, rebuild from the new SHA and rerun affected checks. Keep failed-attempt and retry costs in the benchmark.
- **A smoke pass gets mistaken for live access.** An installed build that passes on synthetic data is evidence of package readiness. Record separately whether authorized live sign-in and a permitted Brightspace-to-video flow succeeded on that same candidate.

## Combined check and handoff

- [ ] Run the combined page-3 workflow with fresh and schema-3 profiles. Check replay after restart, keyboard captions, deletion, stale source approval, cancellation, and account switching during a job.
- [ ] Run the packaged regression checks in a clean environment. Record the synthetic workflow result and the authorized Brightspace-to-video result independently. Leave the live check open while access is pending.
- [ ] Record the SHA, installer checksum, signing status, supported OS, provider configuration, quality and performance thresholds, and remaining blockers.
- [ ] Share the exact installer and approved pilot protocol for [Wave 06](../wave-06-pilot/README.md). Start live participant sessions after the required approvals and consent procedures are in place.
