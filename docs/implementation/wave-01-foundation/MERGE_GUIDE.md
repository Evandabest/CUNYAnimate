# Wave 01 Merge Guide

[Wave 01 milestone](README.md) · [Shared merge procedure](../../../MERGE_GUIDE.md#merge-a-wave)

The first merge establishes the workspace, development commands, app-data layout, and contracts used by every later ticket. Base the four PRs on the initial `integration/mvp` commit. Review proposed workspace and fixture paths together before merging.

## Merge order and checks

| Ticket | Check on the integration branch after merging |
| --- | --- |
| [CA-101 Electron scaffold](CA-101.md) | Start the shell with the documented commands and open the fixture-backed screen. Record the pilot OS and runtime versions selected for development. |
| [CA-102 Brightspace code inventory](CA-102.md) | Check that the reuse notes name the upstream revision and the TypeScript authentication, session, and Valence client modules. Confirm the synthetic fixtures cover unavailable files and expired sessions. |
| [CA-103 Flask scaffold and contracts](CA-103.md) | Initialize SQLite in a fresh app-data directory, restart the service, and run the contract fixtures. An unauthenticated call to a protected route should be rejected. |
| [CA-104 Toolkit render and Microsoft TTS](CA-104.md) | Reproduce the synthetic Agent Video Toolkit render with timed audio, record its pinned revision and dependencies, and review the Microsoft TTS smoke result separately from the local fixture. |

## Watch for

- **Root setup collisions.** A and C should reconcile any root scripts, runtime pins, and workspace configuration together. If two PRs edit a lockfile, merge the manifests first and regenerate the lockfile using the agreed toolchain. Check that a clean install can start both the desktop shell and Flask.
- **Two versions of the same fixture.** B contributes realistic course cases and C owns the shared contract. Agree on identifier types, error fields, schema versions, and fixture locations. Update a contract fixture and its existing consumers together if the shape changes during integration.
- **Dependencies leaking out of the spike.** Keep temporary render outputs and machine-specific paths outside the shared workspace. If the spike requires optional tools, document those separately from requirements for starting the desktop shell and API.

## Combined check and handoff

- [ ] From a fresh checkout, run the documented setup, launch the shell and Flask, and run the shared fixture checks.
- [ ] Confirm that the service uses the designated local app-data directory, is reachable over loopback, and can reuse its database after restart.
- [ ] Record the runtime versions, initial pilot OS, Brightspace reuse path, first contract version, spike result, and the verified SHA. Use that SHA for [Wave 02](../wave-02-core-components/README.md).
