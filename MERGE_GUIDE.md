# CUNYAnimate Branch Integration and Release Guide

Merge the four ticket branches after each wave into `integration/mvp`, run the milestone checks on the combined build, and use that verified commit as the base for the next wave. At the end, open one PR from `integration/mvp` into `main`. The [implementation plan](IMPLEMENTATION_PLAN.md) contains the ticket dependencies and milestone exit checks.

## Wave merge guides

Use the guide for the current wave alongside the shared procedure below. Each guide identifies the checks to run after integrating its tickets, areas that need joint review, and what to record at handoff.

- [Wave 01 — Development baseline](docs/implementation/wave-01-foundation/MERGE_GUIDE.md)
- [Wave 02 — Core components](docs/implementation/wave-02-core-components/MERGE_GUIDE.md)
- [Wave 03 — Source grounding and rendering](docs/implementation/wave-03-grounding-and-rendering/MERGE_GUIDE.md)
- [Wave 04 — End-to-end MVP](docs/implementation/wave-04-end-to-end-mvp/MERGE_GUIDE.md)
- [Wave 05 — Release candidate](docs/implementation/wave-05-release-candidate/MERGE_GUIDE.md)
- [Wave 06 — Pilot and release handoff](docs/implementation/wave-06-pilot/MERGE_GUIDE.md)

## Branches and responsibilities

| Branch | Purpose |
| --- | --- |
| `main` | Release branch and starting point for the integration branch. |
| `integration/mvp` | Shared branch where ticket PRs come together and milestone checks run. |
| `work/ca-202-brightspace-client` | Example ticket branch. Use `work/` followed by the lowercase ticket ID and a short description. |
| `fix/ca-403-job-recovery` | Example follow-up branch for an integration or candidate issue. |

Assign one of the four contributors as integration lead for each wave. The lead records the wave base, coordinates merges, runs the combined checks, and records the resulting commit. Ticket owners review the parts they consume. For boundary changes, ask the component owner on each side to review the contract and fixture changes. For example, C and D should review a change to the worker manifest together.

## Start the integration branch and ticket branches

The first integration lead creates the shared branch once from the remote `main`.

```bash
git fetch origin
git switch -c integration/mvp origin/main
git push -u origin integration/mvp
```

At the start of each wave, the integration lead shares the verified base SHA. Each contributor creates their ticket branch from that SHA. Use a clean checkout or a separate worktree for integration so local work stays intact.

```bash
git fetch origin
wave_base_sha='replace-with-verified-wave-sha'
git switch -c work/ca-202-brightspace-client "$wave_base_sha"
```

Open the ticket PR against `integration/mvp`. Include the ticket ID, wave base, acceptance evidence, and any changes to interfaces, migrations, lockfiles, or installer inputs. Attach fixture-based evidence that a teammate can reproduce. Keep account details, tokens, student records, and private course content out of commits, PRs, and shared logs.

## Merge a wave

1. **Finish the four reviews.** Each PR must pass its own checks and show how it meets its ticket criteria. Validate both sides of any contract change against the shared fixtures. Confirm that the PR targets `integration/mvp`.
2. **Merge in ticket ID order.** Use merge commits for ticket PRs so Git retains commit ancestry for the final check. The order is a convention for reproducibility. Each ticket’s prerequisites are already in the verified base. After each merge, check the updated integration tip and rerun the next PR’s relevant checks against it before merging.
3. **Resolve conflicts on the ticket branch.** Merge the latest integration tip into that branch, resolve the conflict with both relevant owners, and rerun the affected checks. The commands below are for a clean checkout of the ticket branch. Use `git merge --abort` if you need to abandon the unresolved local merge and coordinate a fix.
4. **Verify the combined branch.** Run the wave’s milestone exit check from a fresh checkout at the merged SHA. Run the checks that exist at that point for the desktop build, Flask service, TypeScript client, shared contracts, SQLite migrations, and generation fixtures. Once the full flow exists, include a clean-install or clean-profile smoke run on the pilot OS and an upgrade check with synthetic existing data.
5. **Record the result.** Capture the wave number, four PR links or merged SHAs, commands and results, and the integration SHA that passed. Record any skipped checks and why. Share the verified SHA for the next wave once the exit check passes.

```bash
git fetch origin
git switch work/ca-202-brightspace-client
git merge origin/integration/mvp
```

If a milestone check fails, keep the next wave on hold and open a focused fix PR from the current integration tip. Rerun the failed check and the affected regression checks after merging the fix. Record the new verified SHA.

### Conflict resolution by area

| Area | How to resolve and verify |
| --- | --- |
| Shared interfaces | C coordinates the final shape with each producer and consumer. Update types, fixtures, and both sides of the interface, then run cross-language contract checks. |
| SQLite migrations | C assigns a unique migration number, preserves migrations already applied on shared builds, and tests migration from the previous milestone’s database as well as a fresh database. |
| Brightspace session and desktop IPC | A and B verify browser sign-in, account switching, expired-session recovery, and sign-out on the merged branch. Confirm the renderer and Flask remain outside the Brightspace credential boundary. |
| Package manifests and lockfiles | Preserve the required dependencies in the merged manifest. Regenerate the lockfile with the agreed toolchain version and verify a clean install. |
| Generation artifacts and packaging | A and D agree on bundled binaries, caption and media paths, and the worker manifest. Render and play the same fixture using the packaged build. |

## Capture and test the release candidate

After Wave 5, record the verified candidate SHA, build commands, installer checksum, pilot OS, and test evidence. Build pilot installers from that exact SHA. Keep release notes and pilot evidence free of private student and course data. Record Wave 6 outcomes even if approval or account availability delays the live pilot.

After Wave 6, compare the candidate SHA with the integration tip. Run packaging and smoke checks on the final tip. If runtime, dependency, migration, configuration, or packaging changes landed after the pilot build, produce a new candidate and rerun the affected qualification and pilot checks before release approval. If a blocker remains, fix it through `integration/mvp` and repeat the affected checks.

## Final merge into main

1. **Reconcile with current `main`.** Fetch `origin/main`. If it advanced, bring it into `integration/mvp` through a reviewed sync PR. Resolve conflicts with the affected owners and rerun the final checks on the combined result.
2. **Audit the branch contents.** Confirm that every planned ticket and required follow-up was merged or explicitly deferred in the release record. With ticket merge commits preserved, run `git merge-base --is-ancestor <merged-ticket-head-sha> origin/integration/mvp` for each recorded ticket head. Exit status zero confirms inclusion. Review the diff from `origin/main` and the list of commits below.
3. **Open the release PR.** Set `integration/mvp` as the source and `main` as the target. Include the milestone results, verified candidate SHA, installer checksum, pilot decision, unresolved limitations, and rollback notes. Require the normal repository reviews and checks, including validation of the combined result if `main` has moved.
4. **Merge and verify.** Use a merge commit to preserve ticket history. Confirm that the exact integration head approved in the PR is an ancestor of `origin/main`. Build or confirm the approved installer from the released source tree and run a release smoke check. Record the release commit and installer checksum. Delete ticket branches after the final record is complete and the team has no dependent work on them.

```bash
git fetch origin
git log --oneline origin/main..origin/integration/mvp
git diff --stat origin/main...origin/integration/mvp
git merge-base --is-ancestor origin/main origin/integration/mvp
```

## Recovery after a merge

Before the release PR merges, fix regressions through a PR to `integration/mvp` or revert the offending ticket merge with a reviewed PR. Rerun the milestone checks on the resulting tip and rebuild any affected candidate.

After release, pause distribution of an affected installer and open a reviewed fix or revert PR into `main`. When reverting a release merge, identify the previous `main` parent before using `git revert -m 1 <release-merge-sha>`. A Git revert changes the source tree. Check the installed app’s SQLite schema compatibility separately and test the recovery build against candidate-created data before redistributing it. Preserve reproducible test evidence and record which installer supersedes the affected one.
