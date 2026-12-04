# Wave 05 — Qualify a release candidate

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start Wave 05 ticket branches from the current `integration/mvp` tip after this handoff lands. The Wave 04 checkpoint reached `main` at `8fd4109`. Use `0280791d05e60e5bc25ef420d2abb16aae5907c7` to reproduce the Wave 04 fixture results, including the SQLite schema 3-to-4 upgrade with an indexed synthetic PDF. The [Wave 04 verification record](../wave-04-end-to-end-mvp/SMOKE_TEST.md) describes what passed and which checks remain open.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-501 — Package and verify the desktop installer](CA-501.md) | A · Desktop | [CA-401](../wave-04-end-to-end-mvp/CA-401.md), [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |
| [CA-502 — Qualify Brightspace access and prepare pilot consent](CA-502.md) | B · Brightspace | [CA-402](../wave-04-end-to-end-mvp/CA-402.md) |
| [CA-503 — Run security and reliability checks](CA-503.md) | C · Local service | [CA-401](../wave-04-end-to-end-mvp/CA-401.md), [CA-402](../wave-04-end-to-end-mvp/CA-402.md), [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |
| [CA-504 — Set quality, cost, and latency targets](CA-504.md) | D · Generation | [CA-403](../wave-04-end-to-end-mvp/CA-403.md), [CA-404](../wave-04-end-to-end-mvp/CA-404.md) |

## Execution sequence

1. Close the remaining Wave 04 wiring. CA-501 connects desktop approval, job controls, and library playback to Flask. CA-504 connects planning, speech synthesis, and rendering to the job manager. CA-503 verifies the handoffs and recovery on the combined build. Packaging preparation, fixture regression work, and CA-502 access and consent preparation can proceed in parallel.
2. On the combined build, run the page-3 stack lesson from review through captioned playback, restart, and deletion. Repeat with fresh and upgraded synthetic profiles before qualifying the installer or starting end-to-end benchmarks.
3. Build the installer from the final Wave 05 integration SHA. Repeat the applicable workflow and recovery checks on a clean machine or VM for the pilot OS. Record the candidate SHA, installer checksum, platform, provider and renderer settings, and measured pilot thresholds.
4. When authorized access is available, run the live smoke on that installer and compare actual provider requests with the approved disclosure. Hand off the exact installer and approved session protocol when the live gate passes.

## Milestone exit check

Record the exact candidate commit, installer checksum, test evidence, and pilot limits. Run the real sign-in and one permitted Brightspace-to-video flow on a clean install. Start Wave 6 with CUNY participants only after required approvals, provider disclosures, and pilot consent procedures are in place. If access or approval is pending, continue with synthetic fixtures and keep the live pilot gate open.

[Next wave](../wave-06-pilot/README.md)
