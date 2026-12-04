# CA-603 reliability summary

**Synthetic preparation, not candidate results. Fake worker, no installer, no live provider.**

Thresholds: docs/implementation/wave-05-release-candidate/CA-504-BENCHMARK.md, section 'Provisional targets'

- Candidate commit `687fca94ccff56ed85ab7b4b6af34d7436055255`, installer SHA-256 `none`

## Mode: controlled_synthetic

### Sample counts

| Trial type | Runs | Completed |
| --- | ---: | ---: |
| cold_start | 4 | 4 |
| subsequent | 6 | 6 |
| interrupted | 4 | 0 |

Completion rate: 10 of 10 = 100.0% (cold_start and subsequent submissions; interrupted runs are under recovery).

### Request-to-playable latency (seconds)

| Group | n | p50 | p95 | Raw values |
| --- | ---: | ---: | ---: | --- |
| overall | 10 | 0.012 | n/a | 0.011, 0.012, 0.012, 0.012, 0.012, 0.012, 0.012, 0.012, 0.012, 0.014 |
| cold_start | 4 | n/a | n/a | 0.012, 0.012, 0.012, 0.014 |
| subsequent | 6 | 0.012 | n/a | 0.011, 0.012, 0.012, 0.012, 0.012, 0.012 |

### Failures by stage

- none

Retries: 0 across 0 runs. Runs needing assistance: 0.

### Recovery

Interrupted runs: 4. Recovered (verified): 4 (100.0%). Retry possible: 4.
- interrupted at synthesis: 2 of 2 recovered
- interrupted at rendering: 2 of 2 recovered

Captions loaded on 10 of 10 completed runs. Sources loaded on 10 of 10.

### Threshold comparison

| Check | Target | Observed | n | Status |
| --- | --- | --- | ---: | --- |
| completion_all_repeat | >= 1.0 | 1.000 | 10 | pass |
| playable_p95_seconds | <= 35 | n/a | 10 | insufficient_samples |
| interruption_recovery_rate | >= 1.0 | 1.000 | 4 | pass |
| captions_and_sources_on_completed | >= 1.0 | 1.000 | 10 | pass |
