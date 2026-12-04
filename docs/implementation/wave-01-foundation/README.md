# Wave 01 — Establish the development baseline

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the integration branch created from the agreed commit on `main`. The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-101 — Scaffold the Electron app](CA-101.md) | A · Desktop | None |
| [CA-102 — Inventory the Brightspace code to reuse](CA-102.md) | B · Brightspace | None |
| [CA-103 — Define shared contracts and scaffold Flask](CA-103.md) | C · Local service | None |
| [CA-104 — Evaluate render and voice options](CA-104.md) | D · Generation | None |

## Milestone exit check

From a fresh clone, start the desktop shell and local API, run the sample contract checks, and produce or document the result of a synthetic render spike. Record the initial pilot OS, the connector reuse path, the first contract version, and who owns each workspace directory.

[Next wave](../wave-02-core-components/README.md)
