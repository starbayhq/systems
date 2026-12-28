# Systems restart checklist

Checkpoint for 28 December 2026, build `37a12f27`. Keep the focus on performance and polish.

## What changed

- Tasks can show a matching row from the current sample before starting a scheduled scan. A scan already in progress can still delay a result. Sorting reuses the alphabetical order of ties. Extending a search checks matches across all pages of the same sample.
- Task tabs keep keyboard focus. Service and startup lists keep their position as rows arrive. Wider labels, graphics card numbers, nested rows and graph summaries have more room at larger text sizes.
- Tasks and Insights skip unused technical sensor calls. They retain GPU memory, temperature, thermal warnings and per-core baselines. Pause waits for the new page to request its readings, and Resume remains available after a queued refresh.

## Evidence and limits

The new build passed 486 Python tests. A replay of 7,500 synthetic queries against `7cc0e8f` returned identical rows and visible task keys. In two trials with 20,000 simulated processes, a refresh due just after the last key delayed the first matching frame to 159–161 ms on the previous build. The new build took 70–71 ms, including one extra cached lookup. These trials deliberately delayed each scan by 80 ms.

Across 18 paired sensor readings, the median saving was 0.154 ms of CPU time per refresh, including health checks and encoding. This excludes process scans and drive services. Keeping extra open process files failed to show a consistent gain at two-second intervals. Skipping graphics memory did not help either. Both experiments were dropped.

## Continue after restart

- [ ] Push the four local commits on `main` to `origin/main` once SSH approval is available. The first attempt failed when the agent stopped responding during signing. Confirm that the branches match after the push.
- [ ] Confirm the build in Options from both the bar and Hatchway. Check that closing the panel stays smooth, history resumes across reboot and both GPUs show details after leaving Tasks. Try Pause and Resume during navigation.
- [ ] Repeat the [window benchmarks](performance.md#repeat-the-measurements) at the normal two-second interval against `a647fcc` and `7cc0e8f`. Rotate build order, compare window and helper CPU separately, and check proportional memory and actual intervals. The goal of halving CPU use remains unverified.
- [ ] Repeat the listing benchmark with `--stress --processes 20000 --samples 4` on the private display. Check `scan_ms` and `view_ms` relative to the final key. Cover expansion and collapse during a scan and record tail latency.
- [ ] Recheck the Services prototype at normal cadence. Formatting only changed numbers looked promising at 850 ms. The smaller scroll buffer gave mixed results. Keep changes only if they improve the combined measurements without affecting keyboard focus or scrolling.
