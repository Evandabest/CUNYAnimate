# Wave 02 — Build the core components

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified integration commit for [Wave 1](../wave-01-foundation/README.md). The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-201 — Build the course and question workspace](CA-201.md) | A · Desktop | [CA-101](../wave-01-foundation/CA-101.md), [CA-102](../wave-01-foundation/CA-102.md), [CA-103](../wave-01-foundation/CA-103.md) |
| [CA-202 — Implement the direct Brightspace client](CA-202.md) | B · Brightspace | [CA-102](../wave-01-foundation/CA-102.md), [CA-103](../wave-01-foundation/CA-103.md) |
| [CA-203 — Ingest and index PDFs](CA-203.md) | C · Local service | [CA-103](../wave-01-foundation/CA-103.md) |
| [CA-204 — Implement storyboard planning and citation validation](CA-204.md) | D · Generation | [CA-103](../wave-01-foundation/CA-103.md), [CA-104](../wave-01-foundation/CA-104.md) |

## Milestone exit check

Run each component against the agreed fixtures. Verify direct Brightspace access with an authorized development account if available and record the result. The connector can advance on fixtures while permission or account access is pending. The CUNY pilot still requires real sign-in and document access to be proven.

[Next wave](../wave-03-grounding-and-rendering/README.md)
