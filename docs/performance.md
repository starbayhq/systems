# How much work does Systems do?

On this workstation, the standalone window used under 1% of a single logical CPU on each page with the default two-second refresh. It used roughly 91–93 MiB of proportional memory. These are short local measurements. Other hardware, process counts, refresh settings and themes can change the results.

## The whole window

The test ran the desktop app and its Python helper together in a disposable Sway session. It used live Linux readings and software rendering. The compositor and the benchmark driver are outside the measurement. Hyprland window discovery and activation were unavailable.

| Page | CPU, one core | CPU time per update | Actual interval | RSS | PSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Overview | 0.209% | 4.19 ms | 2.005 s | 148.11 MiB | 91.03 MiB |
| Tasks, Apps | 0.726% | 14.63 ms | 2.016 s | 150.94 MiB | 93.30 MiB |
| Insights | 0.714% | 14.39 ms | 2.016 s | 151.12 MiB | 93.34 MiB |
| Paused after Insights | 0.002% | — | — | 151.06 MiB | 93.27 MiB |

The eight-second pause measured idle time between network checks. Pausing keeps the window and its readings in memory. Closing both views releases the helpers. The bar starts a short counter check about every five minutes and near local midnight.

## Sampling and terminal monitors

These runs measured separate programs one at a time. The Systems rows cover the helper alone, with no QML window or compositor information. Processes requested the first 50 rows by processor usage. The terminal monitors drew their interactive views in private 132 × 57 pseudo-terminals with no terminal emulator. The btop clock was hidden to distinguish refreshes from clock updates. The programs gather different information, so the results describe the cost of these particular views.

| Program | CPU, one core | CPU time per update | Actual interval | RSS | PSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Systems, Overview helper | 0.079% | 1.59 ms | 2.000 s | 48.11 MiB | 40.88 MiB |
| Systems, Processes helper | 0.634% | 12.69 ms | 2.000 s | 49.03 MiB | 41.63 MiB |
| top 4.0.7 | 0.257% | 5.16 ms | 2.007 s | 5.96 MiB | 2.69 MiB |
| btop 1.4.8 | 0.618% | 12.36 ms | 2.001 s | 37.99 MiB | unavailable |

The two Processes and btop timings are too close to rank. In an earlier pass btop used 19.37 ms per update. Linux did not expose its proportional memory reading. In a separate diagnostic run on this NVIDIA workstation, the first Overview reading brought the helper from about 21 MiB to 47 MiB RSS. With the NVIDIA driver query skipped in the diagnostic copy, the helper stayed around 21 MiB. The shipped app keeps the driver readings enabled.

## What changed

We compared the process reader in 0.0.17 and 0.0.18 on the same machine with about 700 processes. Twelve paired runs alternated which version ran first. Each timed sample averaged two calls after warm-up. Median CPU time for a Processes list fell from 9.01 to 7.13 ms and for an Insights scan from 9.30 to 6.67 ms. These timings cover the workload code alone.

The reader now reuses directory paths from enumeration and parses just the needed identity and I/O fields. Insights still ranks every readable process. It only needs control groups for the current user's limits. Ownership and process identity are checked again before actions.

## Repeat the measurements

Measured 26 December 2026 on Omarchy 4.6.3, Linux 7.3.10, Quickshell 0.3.2 and Python 3.14.10. The results above use the optimized 0.0.18 runtime carried into 0.1.0. From the Systems checkout, with Deck alongside it, run the two cases separately.

```sh
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 --capacity
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 110s /usr/bin/python3 -IBS tools/benchmark.py
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py
```

Each active case uses two warm-up readings followed by eight measured intervals. CPU time sums all threads. A full logical CPU is 100%. Per-update CPU time includes work between refreshes. It does not measure input latency. Resident memory (RSS) can count a shared page more than once. Proportional memory (PSS) divides those pages among the processes that share them. Both columns report median readings after each update.

The scripts use disposable state, discard task and terminal output, and print only aggregate statistics. A sixteen-second sample can miss slower device discovery and history writes. Repeat longer runs before drawing conclusions about battery life or sustained use.
