# Wave 01 — Establish the development baseline

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md) · [Smoke test results](SMOKE_TEST.md)

Start from the integration branch created from the agreed commit on `main`. The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-101 — Scaffold the Electron app](CA-101.md) | A · Desktop | None |
| [CA-102 — Inventory the Brightspace code to reuse](CA-102.md) | B · Brightspace | None |
| [CA-103 — Define shared contracts and scaffold Flask](CA-103.md) | C · Local service | None |
| [CA-104 — Prove the toolkit render and Microsoft TTS path](CA-104.md) | D · Generation | None |

## Execution sequence

1. Agree on proposed workspace paths and pick a pilot OS for the first development checks. Each contributor starts from the same initial integration commit.
2. Build the Electron shell and Flask scaffold independently. In parallel, trace the upstream Brightspace modules and render a handwritten storyboard in Agent Video Toolkit with prerecorded or Microsoft TTS audio.
3. Review the v1 fixtures for account and source IDs, errors, job states, storyboard input, and the audio timeline. Compare them with the client inventory and toolkit render before publishing the baseline contracts.
4. Merge the four branches using the wave guide, then run the documented app, service, and fixture commands from a fresh checkout. Record the verified SHA and toolchain choices for Wave 02.

## Milestone exit check

From a fresh clone, start the desktop shell and local API, run the sample contract checks, and produce or document the result of a synthetic render spike. Record the initial pilot OS, the connector reuse path, the first contract version, and who owns each workspace directory.

[Next wave](../wave-02-core-components/README.md)
