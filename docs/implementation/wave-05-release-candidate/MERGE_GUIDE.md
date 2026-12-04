# Wave 05 Merge Guide

[Wave 05 milestone](README.md) · [Shared release candidate procedure](../../../MERGE_GUIDE.md#capture-and-test-the-release-candidate)

Use the fixture-tested Wave 04 SHA in the [handoff](README.md). Close the desktop and worker integration gaps and pass the Wave 04 end-to-end check before qualifying a candidate. Run ticket checks on interim builds, then package one candidate from the final Wave 05 integration commit. Repeat the packaged checks on that exact installer and record the configuration qualified for the pilot.

## Merge order and checks

| Ticket | Integration check to run for this ticket |
| --- | --- |
| [CA-501 Desktop installer](CA-501.md) | Build and install using the documented commands. On a clean machine or VM, launch, relaunch, and uninstall. Confirm the packaged app can find its local service and render dependencies. |
| [CA-502 Brightspace access and consent](CA-502.md) | Review the recorded access, material-use permissions, consent process, and any cloud provider disclosures. Verify sign-out and data controls against the candidate configuration. |
| [CA-503 Security and reliability checks](CA-503.md) | Run the regression checks on the packaged candidate. Cover loopback authentication, account isolation, stale evidence, job recovery, and cleanup. Inspect diagnostic events for accidental prompt, credential, or excerpt logging. |
| [CA-504 Quality, cost, and latency targets](CA-504.md) | Use the Wave 04 toolkit-only timing as an isolated render measurement. Establish the end-to-end baseline after wiring the production worker and desktop. Run a representative lesson on the candidate and record any divergence. |

## Watch for

- **Developer tools hiding missing bundled files.** A and D should launch from the installed app outside the repository on a machine without the development environment. Check service startup, binary discovery, app-data paths, and media playback under the installed app’s permissions.
- **Consent and active configuration diverge.** B and D should compare the approved disclosure against what OpenAI receives for scripting and what Microsoft TTS receives for narration. Check that the toolkit renders locally and keep both credentials external to the installer and repository. Record unresolved access or content permission as a live-pilot blocker.
- **Candidate provenance becomes ambiguous.** Keep the commit SHA, installer checksum, pilot OS, build command, test results, and non-secret provider configuration together. If a runtime fix changes the installer, rebuild from the new SHA and rerun affected checks. Keep failed-attempt and retry costs in the benchmark.
- **A smoke pass gets mistaken for live access.** An installed build that passes on synthetic data is evidence of package readiness. Record separately whether authorized live sign-in and a permitted Brightspace-to-video flow succeeded on that same candidate.

## Combined check and handoff

- [ ] Install the final candidate in a clean environment. Run the permitted Brightspace-to-video flow and the packaged regression checks. If authorized access is pending, record the fixture result and leave the live check open.
- [ ] Record the SHA, installer checksum, signing status, supported OS, provider configuration, quality and performance thresholds, and remaining blockers.
- [ ] Share the exact installer and approved pilot protocol for [Wave 06](../wave-06-pilot/README.md). Start live participant sessions after the required approvals and consent procedures are in place.
