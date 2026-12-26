# How much work does Systems do?

On this workstation, the standalone window used under 1% of a single logical CPU on each page with the default two-second refresh. It used roughly 94–101 MiB of proportional memory. These are short local measurements. Other hardware, process counts, refresh settings and themes can change the results.

## The whole window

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

Measured 26 December 2026 on Omarchy 4.6.3, Linux 7.3.10, Quickshell 0.3.2 and Python 3.14.10. The tables use the 0.2.0 release candidate. From the Systems checkout, with Deck alongside it, run each case separately.

```sh
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 --capacity
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 110s /usr/bin/python3 -IBS tools/benchmark.py
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py --extended
```

Each active case uses two warm-up readings followed by eight measured intervals. CPU time sums all threads. A full logical CPU is 100%. Per-update CPU time includes work between refreshes. It does not measure input latency. Resident memory (RSS) can count a shared page more than once. Proportional memory (PSS) divides those pages among the processes that share them. Both columns report median readings after each update.

The scripts use disposable state, discard task and terminal output, and print only aggregate statistics. A sixteen-second sample can miss slower device discovery and history writes. Repeat longer runs before drawing conclusions about battery life or sustained use.
