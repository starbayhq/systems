# How much work does Systems do?

On this workstation, the standalone window used under 1% of a single logical CPU on the pages tested at the default two-second refresh. These are short local measurements. Other hardware, process counts, refresh settings and themes can change the results.

## Live window and sampler

On 27 December 2026 we alternated `a647fcc` and `f0dd2ec` (build `1390ce1f`) on this workstation. The [window benchmark](../tools/benchmark_window.py) measured the app and helper together in a private Sway session with software rendering. Each run used live Linux counters, two warm-up readings and eight measured intervals. The computer had 678–751 processes at the run boundaries. Other private stability checks ran during parts of the comparison.

The table gives medians across four runs per build for Overview, Apps and Insights and two per build for the other views. CPU is a percentage of one logical core. Time is CPU work per refresh. Proportional memory (PSS) divides shared pages among the processes using them.

| View | CPU before | CPU after | Time before | Time after | PSS after |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tasks, Apps | 0.719% | 0.500% | 14.48 ms | 10.05 ms | 83.2 MiB |
| Insights | 0.706% | 0.553% | 14.22 ms | 11.13 ms | 83.5 MiB |
| Tasks, Services | 0.749% | 0.573% | 15.10 ms | 11.52 ms | 89.6 MiB |
| Overview | 0.201% | 0.208% | 4.03 ms | 4.16 ms | 78.3 MiB |
| Memory history | 0.166% | 0.165% | 3.33 ms | 3.30 ms | 81.6 MiB |
| Tasks, Startup | 0.153% | 0.152% | 3.08 ms | 3.03 ms | 90.5 MiB |

CPU use fell by 30% in Apps, 22% in Insights and 24% in Services. Apps refreshed every 2.012 seconds and Insights every 2.013 seconds with the two-second setting. The goal of halving CPU use remains open. Overview rose by 0.007 percentage points of one core. The tests show little change in memory while visible. The main memory saving comes from letting the helper exit off screen.

## Workspace switching and NVIDIA memory

On 27 December 2026 we ran the [workspace test](../tests/check_hyprland.py) on Hyprland 0.57.2 with two virtual displays and synthetic counters. Tiled and floating windows stopped scanning on a hidden workspace. A visible, unfocused window kept refreshing. The launcher returned to the original window. The first fresh replies took 19–41 ms on the three workspace returns with a warm helper. Across 339 frames of the primary output, the test detected no extra blank frames. It detects loss of content and cleared task rows. It cannot rule out every small visual shift on a physical display.

We repeated the same transitions with the idle delay shortened in a disposable copy to force a helper restart. The first replies took 53–79 ms. The test found no extra blank frames in 342 frames. Both runs verified that the next sample supplied rates and that a manual pause stayed paused.

With real counters on a private Sway display, a 308-second test of `f0dd2ec` released all 754 cached process readers in 604 ms. The helper exited 61 seconds after the switch, freeing 39.7 MiB of proportional memory. The network checkpoint advanced by 301 seconds and resource history gained one reading. There were no hidden task scans. The first fresh Tasks reply took 116 ms on return. In a separate 307-second test with the helper left resident, it took 29 ms. The minute-long delay keeps brief switches fast.

The faster process reader trades file descriptors for CPU time. During a separate 752-process scan it used 1,504 extra descriptors. Reducing the soft limit to 96 during a live run preserved the list and returned the helper to four open descriptors. With an initial limit of 256, it used the fast path for 62 processes. Pausing released those handles.

Loading NVIDIA’s management library here added about 26 MiB of resident memory, including 21 MiB of private dirty pages retained after library shutdown. Letting the helper exit releases that memory. On one awake NVIDIA device with other sensors simulated, eight two-second readings per mode averaged 0.46 ms of CPU time with technical details closed and 3.73 ms with them open. Systems now reads the PCI fan speed only for live technical details. The other graphics readings stay available.

## Both views running together

In a 28-minute, 50-second [stability run](../tests/check_stability.py) on `94370a6`, the bar and desktop each completed 36 cycles. They moved between Tasks, Insights and detail pages, changed sorts, paused, resumed and transferred responsibility for saving history. The bar closed and reopened each cycle. Both views received fresh readings when active. The test found no duplicate resident helpers, duplicate resource samples or inconsistencies between the saved network totals and adapter counters.

We compared medians for each quarter of the run. The bar held 47–48 file descriptors and the window held 41. Both helpers had a median of 19. Memory varied with the pages and with shared libraries. From the first quarter to the last, proportional memory changed by less than 1 MiB in each of the four processes. This test can reveal growth over repeated use. It cannot rule out a slow leak over days.

Build `1390ce1f` passed a further ten cycles per view. Proportional memory rose by about 3 MiB in each UI process as other tests finished. To check whether this reflected private allocations, we repeated 16 cycles over five minutes without the other GUI tests. Between the first and last quarters, median private dirty memory rose by 900 KiB in the bar, 1,088 KiB in the window, 28 KiB in the bar helper and 60 KiB in the window helper. Median open file counts stayed at 19 for both helpers and 41 for the window. The bar ranged from 47 to 49.

For network accounting we compared 50,000 synthetic updates and 10,986 writer changes against independent totals. A second set replayed 8,800 updates in each of Kolkata, New York and London. The running, daily and monthly totals matched through simulated long sleeps, month changes, clock adjustments, adapter resets and reconnects. The tests changed the simulated clocks and counters. The workstation stayed awake and connected.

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

## Repeat the measurements

Measured 26 December 2026 on Omarchy 4.6.3, Linux 7.3.10, Quickshell 0.3.2 and Python 3.14.10. The original whole-window and terminal tables use the 0.2.0 release candidate. From the Systems checkout, with Deck alongside it, run each case separately.

```sh
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 --capacity
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 110s /usr/bin/python3 -IBS tools/benchmark.py
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py --extended
```

Each active case uses two warm-up readings followed by eight measured intervals. CPU time sums all threads. A full logical CPU is 100%. Per-update CPU time includes work between refreshes. It does not measure input latency. Resident memory (RSS) can count a shared page more than once. Proportional memory (PSS) divides those pages among the processes that share them. Both columns report median readings after each update.

The scripts use disposable state, discard task and terminal output, and print only aggregate statistics. A sixteen-second sample can miss slower device discovery and history writes. Repeat longer runs before drawing conclusions about battery life or sustained use.
