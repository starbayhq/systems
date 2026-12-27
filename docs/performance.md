# How much work does Systems do?

At the default two-second refresh, the desktop app and its helper together used about 0.21% of one logical CPU on Overview and 0.56% in the Apps list on this workstation. Process counts, hardware, settings and themes can change the results.

## Live window and sampler

On 27 December 2026 we compared the original performance baseline (`a647fcc`), the previous revision (`b3b947f`) and build `9cb09ef7` (`c24c8a7`). The [window benchmark](../tools/benchmark_window.py) ran each set of pages in all six possible build orders. Each run used live Linux counters, two warm-up readings and eight measured intervals. The workstation had 708–896 processes at the run boundaries. A separate stability test ran throughout.

The percentages include the window and helper in a private Sway session with software rendering. They exclude the compositor and Hyprland window discovery. The last three columns show CPU time per refresh and proportional memory (PSS) for the current build. PSS divides shared pages among the processes using them. Each column gives the median of six runs per view, or twelve for the eight-second pauses.

| View | Baseline | Previous | Current | Window | Helper | PSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Tasks, Apps | 0.828% | 0.578% | 0.558% | 1.93 ms | 9.21 ms | 84.0 MiB |
| Insights | 0.832% | 0.607% | 0.566% | 1.83 ms | 9.50 ms | 85.3 MiB |
| Tasks, Services | 0.825% | 0.637% | 0.613% | 3.37 ms | 9.03 ms | 92.4 MiB |
| Overview | 0.200% | 0.202% | 0.212% | 2.39 ms | 1.88 ms | 79.8 MiB |
| Memory history | 0.179% | 0.166% | 0.169% | 1.61 ms | 1.82 ms | 85.1 MiB |
| Tasks, Startup | 0.153% | 0.156% | 0.156% | 0.99 ms | 2.11 ms | 93.0 MiB |
| Paused | 0.002% | 0.002% | 0.002% | — | — | 88.9 MiB |

Compared with the original baseline, CPU use fell by 33% in Apps, 32% in Insights and 26% in Services. The goal of halving CPU use remains open. Against the previous revision, the medians fell by 3.5%, 6.8% and 3.7% respectively. The ranges overlap, so the smaller differences need care. Apps and Insights both refreshed about every 2.012 seconds with the two-second setting.

Overview rose by 0.010 percentage points in the first comparison. In a follow-up we ran just Overview in 16 new pairs of windows, reversing the order each time. The installed build used less CPU in eight pairs. Mean CPU time per refresh was 4.33 ms, compared with 4.32 ms previously. We found no consistent change.

## Opening the panel and changing pages

The [panel benchmark](../tools/benchmark_panel.py) clicked the packaged widget in a private Sway session with live readings and software rendering. Over 24 paired runs, we alternated which build ran first. The times below are medians from the click to the first Qt frame containing the indicated content. They exclude the compositor and physical display.

| Action | Content | `b3b947f` | `9cb09ef7` build |
| --- | --- | ---: | ---: |
| First open | Title and full footer | 34 ms | 31 ms |
| First open | First readings | 84 ms | 82 ms |
| Open again after closing | Title and full footer | 25 ms | 23 ms |
| Open again after closing | First readings | 75 ms | 74 ms |
| Overview → Tasks | Full footer | 102 ms | 12 ms |
| Overview → Insights | Full footer | 102 ms | 8 ms |
| Insights → Tasks | Task rows | 26 ms | 29 ms |
| Right-click during the closing animation | Task rows | 146 ms | 144 ms |

The biggest change was keeping navigation visible while the panel grew. Previously the footer was clipped for six frames on each move from Overview to a larger page. Across the same 48 transitions we counted zero clipped frames. The fade still took about 130 ms. A faster first frame does not mean rates are available immediately. Speeds need a second reading.

## Large task lists

We ran 4,096 idle processes in a single-CPU Linux guest. Including the test programs and system tasks, Systems read 4,156–4,157 processes. Each build warmed up twice and completed 12 measured rounds in alternating order. The table shows median elapsed time for the helper, including real procfs reads on refresh. Search and sort used the loaded sample.

| Operation | `b3b947f` | `9cb09ef7` build |
| --- | ---: | ---: |
| Refresh Processes, workers in one group | 47.8 ms | 33.9 ms |
| Refresh Processes, workers in 128 groups | 48.5 ms | 34.6 ms |
| Refresh Processes, one group per worker | 68.9 ms | 58.0 ms |
| Search Processes, 128 groups | 8.0 ms | 1.8 ms |
| Sort matches by memory, 128 groups | 8.2 ms | 1.7 ms |

The reader kept at most 1,024 processes open. Additional processes shared verified group information within each scan, one temporary reader at a time. The test checked the last page, cleared the list, reopened it and verified that open file counts returned to baseline.

The [listing benchmark](../tools/benchmark_listing.py) isolates work on a synthetic snapshot. At 5,000 processes, searching Apps on a saved sample fell from 10.36 to 1.58 ms. Expanding a large group fell from 3.99 to 0.28 ms. Keeping two formatted pages reduced peak Python allocations on a six-page traversal from 2,880 to 1,742 KiB. Each request in that traversal took 0.067 ms, up from 0.010 ms.

### Time to see matching rows

The [interface test](../tests/TaskFrames.qml) used a paused list of 20,000 simulated processes in a private window. We alternated which build ran first across four pairs of runs, with three rounds per run. These medians measure time from the click or final keypress to the first Qt frame with the correct row in view. They include the typing delay, helper request and rendering. They exclude process sampling and physical display latency.

| Action | Samples per build | `b3b947f` | `9cb09ef7` build |
| --- | ---: | ---: | ---: |
| Sort by clicking a column | 48 | 38.5 ms | 17 ms |
| Change page | 72 | 17 ms | 17 ms |
| Type `worker-93`, 25 ms between keys | 12 | 150 ms | 58 ms |
| Type `worker-93`, 60 ms between keys | 12 | 151 ms | 93 ms |
| Type `worker-93`, 90 ms between keys | 12 | 151 ms | 104 ms |
| Type `worker-93`, 125 ms between keys | 12 | 150.5 ms | 57 ms |
| Clear the search with Escape | 48 | 36 ms | 5 ms |

At 25, 60 and 90 ms between keys, both builds sent one request per search. At 125 ms, both sent one request per character. The shorter delay after a long gap lets the user see each result as they type.

In a separate stress test we changed CPU and memory rankings every second and delayed every fifth refresh by 80 ms in a disposable copy. All 216 actions produced the expected first visible row or page. Sorting took a median of 21 ms and paging took 18 ms. At 90 ms between keys, one search took 215 ms to appear. A refresh already in progress can delay results.

We also replayed 30,000 combinations of sorting, filtering, paging, grouping and selection on synthetic samples. Both versions returned the same results and the same set of visible task keys.

## Workspace switching and GPU readings

On 27 December 2026 we ran the [workspace test](../tests/check_hyprland.py) on Hyprland 0.57.2 with two virtual displays and synthetic counters. Tiled and floating windows stopped scanning on a hidden workspace. A visible, unfocused window kept refreshing. The launcher returned to the original window. First fresh replies on build `9cb09ef7` took 21–39 ms on three returns with a warm helper. Across 293 frames of the primary output the test detected no extra blank frames. It detects loss of content and cleared task rows. It cannot rule out every small visual shift on a physical display.

We repeated the same transitions with the idle delay shortened in a disposable copy to force a helper restart. The first replies took 53–79 ms. The test found no extra blank frames in 342 frames. Both runs verified that the next sample supplied rates and that a manual pause stayed paused.

With real counters in a private Sway session, build `9cb09ef7` released all 825 cached process readers, five GPU handles and the mount watcher within 602 ms of hiding Tasks. After 61 seconds the helper exited, freeing 41.8 MiB of proportional memory. Over five minutes off screen, the network checkpoint advanced by 300 seconds and resource history gained two readings. No task scans ran while hidden. Switching back brought the first fresh reply in 134 ms. Pausing and resuming also released and reopened the handles.

The faster process reader trades file descriptors for CPU time. During a separate 752-process scan it used 1,504 extra descriptors. Reducing the soft limit to 96 during a live run preserved the list and returned the helper to four open descriptors. With an initial limit of 256, it used the fast path for 62 processes. Pausing released those handles.

Loading NVIDIA’s management library here added about 26 MiB of resident memory, including 21 MiB of private dirty pages retained after library shutdown. Letting the helper exit releases that memory. On one awake NVIDIA device with other sensors simulated, eight two-second readings per mode averaged 0.46 ms of CPU time with technical details closed and 3.73 ms with them open. Systems now reads the PCI fan speed only for live technical details. The other graphics readings stay available.

We checked ten samples from each of two awake cards against the NVIDIA and Radeon drivers. Both reported the same utilization as Systems. The NVIDIA fan reading appeared in all five requests for details and none of the other five. We then used a generated six-second video to exercise NVIDIA scaling and encoding. Across 32 samples with the video process present, GPU and encoder utilization matched `nvidia-smi`. We queried the driver before and after each sample. In all 29 cases where the driver returned the same memory use both times, Systems was within 1 MiB. The process disappeared from the GPU list on exit.

## Both views running together

In a 28-minute, 50-second [stability run](../tests/check_stability.py) on `94370a6`, the bar and desktop each completed 36 cycles. They moved between Tasks, Insights and detail pages, changed sorts, paused, resumed and transferred responsibility for saving history. The bar closed and reopened each cycle. Both views received fresh readings when active. The test found no duplicate resident helpers, duplicate resource samples or inconsistencies between the saved network totals and adapter counters.

We compared medians for each quarter of the run. The bar held 47–48 file descriptors and the window held 41. Both helpers had a median of 19. Memory varied with the pages and with shared libraries. From the first quarter to the last, proportional memory changed by less than 1 MiB in each of the four processes. This test can reveal growth over repeated use. It cannot rule out a slow leak over days.

Build `1390ce1f` passed a further ten cycles per view. Proportional memory rose by about 3 MiB in each UI process as other tests finished. To check whether this reflected private allocations, we repeated 16 cycles over five minutes without the other GUI tests. Between the first and last quarters, median private dirty memory rose by 900 KiB in the bar, 1,088 KiB in the window, 28 KiB in the bar helper and 60 KiB in the window helper. Median open file counts stayed at 19 for both helpers and 41 for the window. The bar ranged from 47 to 49.

## Sleep, storage and transfer history

A disposable Linux guest completed ten suspend and resume cycles, including sleep during a counter read and during a checkpoint. After recreating a network interface and handing recording to the other view, both stores matched the 197,980 verified bytes in each direction. The unobserved interval remained marked partial. The test also crossed New Year, rejected stale confirmations and verified available space through four mount and unmount cycles using a virtual drive.

We compared 250,000 synthetic counter updates and 54,682 writer changes against independent totals. A separate calendar test replayed 8,800 updates in each of Kolkata, New York and London. Running, daily and monthly totals reconciled through long gaps, changes of month, clock adjustments, resets and reconnects. These tests left the host clock, drives and power state alone.

<details>
<summary>Earlier measurements, including terminal monitor comparisons</summary>

## Earlier tests of Tasks on another workspace

On 27 December 2026 we moved Tasks off-screen in a private Sway session with real Linux readings and software rendering. Before the change, it ran six full refreshes in 12 seconds. With the new desktop observer it stopped live polling about half a second after the switch. We tested two builds for 307 seconds each. Both ran one scheduled history check and no task scans. Network counters and the enabled resource history both advanced.

With the helper still resident, the app and helper together averaged 0.0058% of one logical CPU in the first run and 0.011% in the second. The first fresh Tasks reply arrived 44 ms and 47 ms after switching back, respectively. Rate calculations still need a second reading. A visible window continued updating when a second tile had focus. The [desktop test](../tests/check_window.py) repeats the workspace and manual pause checks with synthetic data. The compositor decides whether a hidden window receives frames, so other desktops may behave differently.

## Local performance pass

We alternated the previous build (`1ef9d79`) and the updated helper on the same workstation. Each row shows median CPU time for one operation. The two background checks run about once every five minutes. Changing the refresh setting in the open window leaves this schedule alone.

| Operation | Paired samples | Previous | Updated |
| --- | ---: | ---: | ---: |
| Closed bar, network only | 16 | 43.86 ms | 18.59 ms |
| Closed bar, network and resource history | 16 | 74.21 ms | 54.96 ms |
| Apps refresh | 48 | 10.24 ms | 9.87 ms |
| Processes refresh | 48 | 9.74 ms | 9.40 ms |
| Filter and sort a saved process sample | 48 | 1.80 ms | 1.59 ms |
| Refresh an open 30-day chart within the same minute | 28 | 13.81 ms | 0.07 ms |

The bar runs used a fresh Python process per check with private temporary state. Starting the helper and receiving its first Overview reply took 52 ms of elapsed time, down from 63 ms. This excludes window creation. The task runs used live counters from about 710 processes, 96 synthetic window associations and the requests in [measure.py](../tools/measure.py). Selecting an app within a saved list took about 0.35 ms of CPU time on both builds.

The chart test used the simulated month described below. It added readings two seconds apart and compared all 177 replies across four time ranges and minute changes. All matched. Opening the 30-day chart still took about 15 ms. A new minute or a database change also requires a fresh read. The repeat measurements exclude drawing.

With the desktop window and helper together, the updated build used 0.20% of one core on Overview, 0.71% on Apps and 0.72% on Insights. A separate test ran 40 cycles of ten actions each, including page changes, pause and resume. After the first two cycles, combined proportional memory ranged from 108 to 111 MiB.

## The whole window in 0.2.0

The test ran the desktop app and its Python helper together in a disposable Sway session. It used live Linux readings and software rendering. The compositor and the benchmark driver are outside the measurement. Hyprland window discovery and activation were unavailable.

| Page | CPU, one core | CPU time per update | Actual interval | RSS | PSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Overview | 0.213% | 4.28 ms | 2.005 s | 151.09 MiB | 93.71 MiB |
| Tasks, Apps | 0.778% | 15.68 ms | 2.017 s | 153.97 MiB | 96.05 MiB |
| Insights | 0.754% | 15.20 ms | 2.016 s | 158.37 MiB | 96.81 MiB |
| Paused after Insights | 0.003% | — | — | 158.11 MiB | 96.55 MiB |
| Memory, 24h history | 0.183% | 3.67 ms | 2.006 s | 154.69 MiB | 95.67 MiB |
| Tasks, Services | 0.787% | 15.92 ms | 2.023 s | 160.11 MiB | 100.68 MiB |
| Tasks, Startup | 0.176% | 3.53 ms | 2.006 s | 160.76 MiB | 101.15 MiB |
| Paused after Startup | 0.003% | — | — | 160.47 MiB | 100.86 MiB |

The second run started with a fresh, disposable 24-hour memory history and kept recording through Services and Startup. The temporary home had no personal startup files. Each eight-second pause measured idle time between network checks. Pausing keeps the window and its readings in memory. Closing both views releases the helpers. The bar starts a short counter check about every five minutes and near local midnight.

## Sampling and terminal monitors

These runs measured separate programs one at a time. The Systems rows cover the helper alone, with no QML window or compositor information. Processes requested the first 50 rows by processor usage. The terminal monitors drew their interactive views in private 132 × 57 pseudo-terminals with no terminal emulator. The btop clock was hidden to distinguish refreshes from clock updates. The programs gather different information, so the results describe the cost of these particular views.

| Program | CPU, one core | CPU time per update | Actual interval | RSS | PSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Systems, Overview helper | 0.086% | 1.72 ms | 2.006 s | 48.48 MiB | 41.23 MiB |
| Systems, Processes helper | 0.655% | 13.11 ms | 2.000 s | 49.49 MiB | 42.04 MiB |
| top 4.0.7 | 0.276% | 5.54 ms | 2.008 s | 5.97 MiB | 2.68 MiB |
| btop 1.4.8 | 0.663% | 13.28 ms | 2.002 s | 38.00 MiB | unavailable |

The two Processes and btop timings are too close to rank. Linux did not expose its proportional memory reading. In a separate diagnostic run on this NVIDIA workstation, the first Overview reading brought the helper from about 21 MiB to 47 MiB RSS. With the NVIDIA driver query skipped in the diagnostic copy, the helper stayed around 21 MiB. The shipped app keeps the driver readings enabled.

## Reading a full month

For a simulated computer with a processor, memory and two graphics cards, 30 days of minute records filled 302,400 SQLite rows in 13.4 MiB. Each minute had 30 observations per reading. This is a stress test. A closed panel normally takes one reading every five minutes.

The chart now reads each time interval from the existing index and computes its average and peak without sorting the entire month. Fourteen paired runs on one local database alternated which version read first. The median query time fell from 23.55 to 13.66 ms for 30 days and from 5.34 to 3.49 ms for 7 days. The one-hour query took 0.15 ms, up from 0.10 ms. These timings exclude drawing and disk writes. The database format is unchanged.

## Earlier process reader work

We compared the process reader in 0.0.17 and 0.0.18 on the same machine with about 700 processes. Twelve paired runs alternated which version ran first. Each timed sample averaged two calls after warm-up. Median CPU time for a Processes list fell from 9.01 to 7.13 ms and for an Insights scan from 9.30 to 6.67 ms. These timings cover the workload code alone.

The reader now reuses directory paths from enumeration and parses just the needed identity and I/O fields. Insights still ranks every readable process. It only needs control groups for the current user's limits. Ownership and process identity are checked again before actions.

</details>

## Repeat the measurements

The original whole-window and terminal tables use the 0.2.0 release candidate, measured on 26 December 2026 on Omarchy 4.6.3, Linux 7.3.10, Quickshell 0.3.2 and Python 3.14.10. From the Systems checkout, with Deck alongside it, run each case separately.

```sh
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 --capacity
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 110s /usr/bin/python3 -IBS tools/benchmark.py
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --processes 5000 --samples 9
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --processes 20000 --samples 5
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 45 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --frames --processes 20000 --samples 3
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_panel.py --live --check
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py --extended
```

Each active case uses two warm-up readings followed by eight measured intervals. CPU time sums all threads. A full logical CPU is 100%. Per-update CPU time includes work between refreshes. It does not measure input latency. Resident memory (RSS) can count a shared page more than once. Proportional memory (PSS) divides those pages among the processes that share them. Both columns report median readings after each update.

The scripts use disposable state, discard task and terminal output, and print only aggregate statistics. A sixteen-second sample can miss slower device discovery and history writes. Repeat longer runs before drawing conclusions about battery life or sustained use.
