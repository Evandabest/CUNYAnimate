# Wave 07 — Student experience

[Implementation plan](../../../IMPLEMENTATION_PLAN.md)

Feedback from the first live lessons on 2026-12-04. Tickets run from the smallest and most contained (S) to the largest (XL), so quick fixes land first and the interface revamp builds on everything before it. Sizes: S under a day, M one to two days, L several days, XL a week.

## Tickets

| Ticket | Size | Owner | Depends on |
| --- | --- | --- | --- |
| [CA-701 — Remove the 500-character question limit](CA-701.md) | S | A · Desktop, C · Local service | None |
| [CA-702 — Use CUNY brand blue in the app header](CA-702.md) | S | A · Desktop | None |
| [CA-703 — Keep board text inside its boxes and off the arrows](CA-703.md) | S | D · Generation | None |
| [CA-704 — Make planned lessons consistent](CA-704.md) | S | D · Generation | None |
| [CA-705 — Re-authenticate and keep the Brightspace session alive](CA-705.md) | M | B · Brightspace | None |
| [CA-706 — Show current courses first, with archived courses on request](CA-706.md) | M | B · Brightspace, A · Desktop | None |
| [CA-707 — Show a progress bar while a lesson generates](CA-707.md) | M | C · Local service, A · Desktop | None |
| [CA-708 — Save each lesson's prompt and let students rename lessons](CA-708.md) | M | C · Local service, A · Desktop | [CA-707](CA-707.md) |
| [CA-709 — Regenerate a lesson from its saved prompt](CA-709.md) | M | A · Desktop | [CA-708](CA-708.md) |
| [CA-710 — Show a lesson's sources in sync with playback](CA-710.md) | M | C · Local service, A · Desktop | [CA-708](CA-708.md) |
| [CA-711 — Open lecture PDFs in the app at the cited page](CA-711.md) | M | B · Brightspace, A · Desktop | [CA-710](CA-710.md) |
| [CA-712 — Generate study notes and a quiz for a lesson](CA-712.md) | L | D · Generation, C · Local service, A · Desktop | [CA-708](CA-708.md) |
| [CA-713 — Give every course its own space](CA-713.md) | L | A · Desktop | [CA-706](CA-706.md), [CA-708](CA-708.md) |
| [CA-714 — Revamp the desktop interface](CA-714.md) | XL | A · Desktop | [CA-701](CA-701.md), [CA-702](CA-702.md), [CA-707](CA-707.md), [CA-710](CA-710.md), [CA-711](CA-711.md), [CA-712](CA-712.md), [CA-713](CA-713.md) |
| [CA-716 — Typeset study notes in LaTeX, with diagrams](CA-716.md) | M | D · Generation, C · Local service, A · Desktop | [CA-712](CA-712.md) |
| [CA-715 — Document the new functionality](CA-715.md) | S | All | CA-701 – CA-716 |

## Exit check

- Every acceptance box above is checked, with the test evidence in the PR.
- Python, desktop unit, Brightspace and Electron smoke suites pass.
- A live lesson is generated, played with synced sources, opened in the PDF viewer, renamed, regenerated, and turned into notes and a quiz.
