# Wave 04 — Deliver the end-to-end MVP

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified integration commit for [Wave 3](../wave-03-grounding-and-rendering/README.md). The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-401 — Complete the source preview and video library UI](CA-401.md) | A · Desktop | [CA-301](../wave-03-grounding-and-rendering/CA-301.md), [CA-302](../wave-03-grounding-and-rendering/CA-302.md), [CA-303](../wave-03-grounding-and-rendering/CA-303.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |
| [CA-402 — Enforce source and session lifecycle](CA-402.md) | B · Brightspace | [CA-301](../wave-03-grounding-and-rendering/CA-301.md), [CA-302](../wave-03-grounding-and-rendering/CA-302.md), [CA-303](../wave-03-grounding-and-rendering/CA-303.md) |
| [CA-403 — Orchestrate durable generation and library operations](CA-403.md) | C · Local service | [CA-303](../wave-03-grounding-and-rendering/CA-303.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |
| [CA-404 — Enforce media validation and worker limits](CA-404.md) | D · Generation | [CA-204](../wave-02-core-components/CA-204.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |

## Milestone exit check

On the integrated build, a student can select a lecture, approve sources, start a job, and replay or delete a validated video. Repeat with an expired session, a canceled job, and an interrupted render. Confirm that retries, restarts, and logout preserve account boundaries and library consistency.

[Next wave](../wave-05-release-candidate/README.md)
