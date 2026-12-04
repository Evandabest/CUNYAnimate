# Wave 06 — Run and evaluate the pilot

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified integration commit for [Wave 5](../wave-05-release-candidate/README.md). The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-601 — Observe student use](CA-601.md) | A · Desktop | [CA-501](../wave-05-release-candidate/CA-501.md), [CA-502](../wave-05-release-candidate/CA-502.md), [CA-503](../wave-05-release-candidate/CA-503.md) |
| [CA-602 — Verify live course access and data handling](CA-602.md) | B · Brightspace | [CA-501](../wave-05-release-candidate/CA-501.md), [CA-502](../wave-05-release-candidate/CA-502.md), [CA-503](../wave-05-release-candidate/CA-503.md) |
| [CA-603 — Measure reliability on the release candidate](CA-603.md) | C · Local service | [CA-501](../wave-05-release-candidate/CA-501.md), [CA-503](../wave-05-release-candidate/CA-503.md), [CA-504](../wave-05-release-candidate/CA-504.md) |
| [CA-604 — Review lesson quality and actual generation cost](CA-604.md) | D · Generation | [CA-501](../wave-05-release-candidate/CA-501.md), [CA-502](../wave-05-release-candidate/CA-502.md), [CA-504](../wave-05-release-candidate/CA-504.md) |

All four tickets use the same approved release candidate and established pilot protocol. Each contributor can collect their own evidence independently. The joint readout follows all four tickets.

## Execution sequence

1. Give the four owners the same installer checksum, candidate SHA, approved protocol, and Wave 05 thresholds. Label any checks that can proceed on fixtures while live access is pending.
2. Run student usability sessions, approved live access scenarios, controlled reliability trials, and lesson quality and cost review as four independent tracks.
3. Merge shareable summaries and compare each track’s results against its own denominator and the applicable release criteria. Identify any product change that requires a new candidate and repeat the affected checks on it.
4. Record the release decision and verify the final integration tip using the [wave merge guide](MERGE_GUIDE.md) before the PR into `main`.

## Milestone exit check

Record the joint readout covering student usefulness, source accuracy, completion rate, latency, cost, and open issues. Decide whether the candidate is ready to merge or needs a corrective wave, using the [release procedure](../../../MERGE_GUIDE.md#final-merge-into-main). Record the live pilot as pending if participant access or approvals are unavailable.
