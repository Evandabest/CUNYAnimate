# Wave 06 — Run and evaluate the pilot

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Use `14ae854f688d35a28e2308ec1ca4573fa8add420` as the Wave 05 source checkpoint for synthetic preparation. Run the four pilot tracks in parallel once the installer is qualified and the required approvals are in place.

## Wave 05 handoff

Wave 05 merged CA-501 through CA-504 in ticket order ([#24](https://github.com/Evandabest/CUNYAnimate/pull/24), [#23](https://github.com/Evandabest/CUNYAnimate/pull/23), [#25](https://github.com/Evandabest/CUNYAnimate/pull/25), [#26](https://github.com/Evandabest/CUNYAnimate/pull/26)). The merged source matched the tree tested on macOS 27.2 arm64 with Node 24.17.0, npm 11.11.1, and Python 3.12.10.

| Check | Result |
| --- | --- |
| Flask and generation | 331 Flask tests and 73 generation tests passed. The CA-503 suite passed 93 tests on each fresh and schema-3 profile, including the page-3 lesson and fixture publication and recovery. |
| Desktop and Brightspace | Typecheck and build passed, along with 7 Brightspace tests, 14 desktop tests, 13 Electron smoke scenarios, and the desktop-to-Flask fixture for approval, cancel, retry, completion, stale approval, and cache and scope cleanup. |
| Shared contracts | All 18 fixtures passed. |
| Installer and live pilot | Installer, checksum, signing status, pilot OS, clean-install playback, live access, and live generation are pending. |

- Connect the production worker to Flask and verify page-3 captioned library playback, replay after restart, keyboard caption controls, and deletion on the installed build. Measure submission-to-playable latency on that build. Use the [CA-504 benchmark](../wave-05-release-candidate/CA-504-BENCHMARK.md) for local targets, the outstanding stack lesson correctness issue, and the cost measurement procedure.
- Confirm the speech provider and review the disclosure against the candidate configuration. The CA-504 benchmark uses Microsoft Edge Read Aloud, while the [CA-502 consent draft](../wave-05-release-candidate/CA-502.md) names Azure Speech. Verify the end-to-end consent and decline paths, obtain authorization for live access and provider use, and record both live retrieval and live generation before starting participant sessions.
- After qualification, record the exact candidate SHA, installer SHA-256, pilot OS, provider configuration, and approved protocol here for the four owners.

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
