# Wave 05 — Qualify a release candidate

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified integration commit for [Wave 4](../wave-04-end-to-end-mvp/README.md). The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-501 — Package and verify the desktop installer](CA-501.md) | A · Desktop | [CA-401](../wave-04-end-to-end-mvp/CA-401.md), [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |
| [CA-502 — Qualify Brightspace access and prepare pilot consent](CA-502.md) | B · Brightspace | [CA-402](../wave-04-end-to-end-mvp/CA-402.md) |
| [CA-503 — Run security and reliability checks](CA-503.md) | C · Local service | [CA-401](../wave-04-end-to-end-mvp/CA-401.md), [CA-402](../wave-04-end-to-end-mvp/CA-402.md), [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |
| [CA-504 — Set quality, cost, and latency targets](CA-504.md) | D · Generation | [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |

## Execution sequence

1. Use the Wave 04 build to develop the installer, prepare permitted access and consent, run the regression suite, and benchmark lesson quality and cost in parallel.
2. Merge Wave 05. Build the installer from the exact integration SHA and run it on a clean machine or VM for the pilot OS. Repeat the relevant end-to-end and recovery tests on that installer.
3. Run an authorized live smoke test when access is available. Compare actual data sent to external services, if any, with the approved pilot disclosure.
4. Record the candidate SHA, installer checksum, platform, provider and renderer settings, observed benchmarks, and pilot thresholds. Hand off the exact installer and approved session protocol when the live gate passes.

## Milestone exit check

Record the exact candidate commit, installer checksum, test evidence, and pilot limits. Run the real sign-in and one permitted Brightspace-to-video flow on a clean install. Start Wave 6 with CUNY participants only after required approvals, provider disclosures, and pilot consent procedures are in place. If access or approval is pending, continue with synthetic fixtures and keep the live pilot gate open.

[Next wave](../wave-06-pilot/README.md)
