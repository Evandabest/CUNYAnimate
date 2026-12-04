# Wave 03 — Prove source grounding and rendering

[Implementation plan](../../../IMPLEMENTATION_PLAN.md) · [Wave merge guide](MERGE_GUIDE.md)

Start from the verified integration commit for [Wave 2](../wave-02-core-components/README.md). The four tickets below can run in parallel.

## Tickets

| Ticket | Owner | Dependencies |
| --- | --- | --- |
| [CA-301 — Wire sign-in and browsing into the desktop app](CA-301.md) | A · Desktop | [CA-201](../wave-02-core-components/CA-201.md), [CA-202](../wave-02-core-components/CA-202.md) |
| [CA-302 — Connect Brightspace downloads to ingestion](CA-302.md) | B · Brightspace | [CA-202](../wave-02-core-components/CA-202.md), [CA-203](../wave-02-core-components/CA-203.md) |
| [CA-303 — Retrieve course evidence and create a source preview](CA-303.md) | C · Local service | [CA-203](../wave-02-core-components/CA-203.md) |
| [CA-304 — Render and caption a fixed storyboard](CA-304.md) | D · Generation | [CA-204](../wave-02-core-components/CA-204.md) |

## Milestone exit check

Sign in and index a permitted lecture through the desktop connector when authorized access is available. Exercise the sync adapter and source-preview API through the development harness. Retrieve relevant pages for representative questions and run approved evidence through storyboard validation. Render a playable MP4 with captions from a fixed storyboard fixture. Verify course isolation using fixtures that share terminology across courses.

[Next wave](../wave-04-end-to-end-mvp/README.md)
