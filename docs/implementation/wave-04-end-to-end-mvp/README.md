# Wave 04 — Deliver the end-to-end MVP

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified Wave 03 integration commit, `859d13db15bc100fac66b824ff009025d31d5b2e`. The four tickets below can run in parallel. [Wave 03 verification](../wave-03-grounding-and-rendering/SMOKE_TEST.md)

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-401 — Complete the source preview and video library UI](CA-401.md) | A · Desktop | [CA-301](../wave-03-grounding-and-rendering/CA-301.md), [CA-302](../wave-03-grounding-and-rendering/CA-302.md), [CA-303](../wave-03-grounding-and-rendering/CA-303.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |
| [CA-402 — Enforce source and session lifecycle](CA-402.md) | B · Brightspace | [CA-301](../wave-03-grounding-and-rendering/CA-301.md), [CA-302](../wave-03-grounding-and-rendering/CA-302.md), [CA-303](../wave-03-grounding-and-rendering/CA-303.md) |
| [CA-403 — Orchestrate durable generation and library operations](CA-403.md) | C · Local service | [CA-303](../wave-03-grounding-and-rendering/CA-303.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |
| [CA-404 — Enforce media validation and worker limits](CA-404.md) | D · Generation | [CA-204](../wave-02-core-components/CA-204.md), [CA-304](../wave-03-grounding-and-rendering/CA-304.md) |

## Execution sequence

1. Pin the Wave 03 preview and worker interfaces for this wave. Use service and worker fixtures for any method being implemented by another ticket in parallel.
2. Build the desktop source approval and library UI, session invalidation, durable job service, and worker validation in their owned paths.
3. After merging, run the real journey from lecture sync through approval, render, publication, replay after restart, and deletion. Verify the library references and the filesystem agree.
4. Repeat with cancel during rendering, recover after interruption, and switch accounts during in-flight work. Run the migration check with the previous wave’s synthetic database before handing off to packaging.

## Milestone exit check

On the integrated build, a student can select a lecture, approve sources, start a job, and replay or delete a validated video. Repeat with an expired session, a canceled job, and an interrupted render. Confirm that retries, restarts, and logout preserve account boundaries and library consistency.

[Next wave](../wave-05-release-candidate/README.md)
