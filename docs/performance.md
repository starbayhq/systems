# How much work does Systems do?

At the two-second setting, build `ecda0ab8` used 0.41% of one logical CPU on Apps and 0.44% on Services on this workstation. Hardware, process count, theme and display settings all affect the result.

## Live window and sampler

On 28 December 2026 we ran the [window benchmark](../tools/benchmark_window.py) on the original baseline (`a647fcc`), an earlier checkpoint (`7cc0e8f`), the previous revision (`2cd7135`) and build `61db56d4`. Each build ran once in each position and followed every other build once per set of pages. We counted 644–667 processes at run boundaries.

Each percentage is the median combined CPU use of the window and helper across four runs after warm-up, or eight runs for the eight-second pause. We measured 768 active intervals in a private Sway session with live counters and software rendering. This excludes the compositor and Hyprland window discovery. The last three columns show separate CPU times per refresh, actual refresh interval and combined proportional memory for `61db56d4`. Each figure is a separate median.

| View | `a647fcc` | `7cc0e8f` | `2cd7135` | `61db56d4` | Window + helper (ms) | Interval (s) | PSS (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tasks, Apps | 0.636% | 0.446% | 0.440% | 0.431% | 1.83 + 6.86 | 2.010 | 104.5 |
| Insights | 0.640% | 0.470% | 0.460% | 0.462% | 2.03 + 7.28 | 2.010 | 105.4 |
| Tasks, Services | 0.686% | 0.501% | 0.494% | 0.462% | 2.55 + 6.70 | 2.010 | 111.8 |
| Overview | 0.207% | 0.211% | 0.204% | 0.205% | 2.53 + 1.58 | 2.004 | 99.8 |
| Memory history | 0.163% | 0.162% | 0.163% | 0.163% | 1.56 + 1.68 | 2.004 | 103.2 |
| Tasks, Startup | 0.150% | 0.158% | 0.151% | 0.156% | 1.34 + 1.79 | 2.007 | 112.1 |
| Paused | 0.003% | 0.003% | 0.003% | 0.003% | — | — | 108.9 |

Compared with the original baseline, CPU time per refresh fell 32% in Apps, 33% in Services and 28% in Insights. The goal of a 50% reduction remains open. Against `2cd7135`, Apps improved by 2.0% and Services by 6.7%. Only Services improved in all four rounds, from 9.57–10.02 ms to 9.11–9.43 ms. Insights cost 0.05 ms more per refresh and Startup cost 0.10 ms more. Proportional memory changed by less than 0.7 MiB per view.

On 27 December, build `9cb09ef7` (`c24c8a7`) ran alongside a stability test with 708–896 processes. Apps used 0.558% of a core, Insights 0.566% and Services 0.613%. Compare builds within the same set of tests because the cost of reading processes varies with the workload.

### Follow-up on Tasks

We found that each new snapshot reformatted missing readings because the blank counters were converted to `NaN`. With 48 simulated login items, each refresh formatted 105 hidden values. In build `ecda0ab8` it formatted none. A separate Services check updated only the 21 cells that changed from unavailable to zero.

We repeated the three affected views with 648–663 processes and five startup entries. This shorter test visited Apps, Services and Startup in sequence, with two warm-up readings and four measured two-second intervals per view. As before, we rotated build order across four runs per build. The table gives median combined CPU time per refresh.

| Task view | `a647fcc` | `2cd7135` | `61db56d4` | `ecda0ab8` |
| --- | ---: | ---: | ---: | ---: |
| Apps | 12.46 ms | 8.25 ms | 8.11 ms | 8.34 ms |
| Services | 13.20 ms | 9.23 ms | 8.88 ms | 8.76 ms |
| Startup | 3.46 ms | 3.82 ms | 3.27 ms | 3.21 ms |

Compared with `2cd7135`, Services used 5% less CPU per refresh and Startup used 16% less in this test. Apps used 0.10 ms more. Its timings overlapped across builds, so the small difference is inconclusive. Proportional memory stayed within 0.2 MiB of `2cd7135` in each view. The process count and page order differed from the full comparison.

### Where the remaining time goes

In a separate test with 684–686 processes, the Apps helper spent a median 4.44 ms of CPU time reading the process list out of 6.53 ms per reply over 20 updates. In 14 more pairs we compared a full scan (4.65 ms) with a disposable native reader that only fetched the process counters and identity from already open handles (2.93 ms). The reader skipped enumeration, parsing, grouping and rendering. It measures part of the work and cannot predict the cost of a native app.

### Scanning with a low open file limit

On 29 December we compared `15048c4` with build `daac680d` at two soft limits for open files. With room to spare, the helper keeps a pidfd and a proc directory open for each process up to its cache limit. With a limit of 96 it now uses one pair at a time and closes it immediately. This keeps identity checks and shared group lookups available without retaining process handles.

We rotated the order of four resident helpers over 24 two-second intervals per view after two warm-up replies. The system had 727–841 processes. These are median CPU times in milliseconds for a full helper reply, including system readings and serialization. The requests supplied no window titles.

| View | Original, 524288 | Updated, 524288 | Original, 96 | Updated, 96 |
| --- | ---: | ---: | ---: | ---: |
| Processes | 5.33 | 5.54 | 10.09 | 7.23 |
| Services | 5.32 | 5.67 | 10.73 | 6.99 |
| Apps | 7.42 | 6.58 | 12.32 | 8.89 |
| Insights | 7.08 | 7.01 | 10.58 | 8.76 |

With the usual limit, mean times differed by at most 0.24 ms per reply. The improvement was consistent only at the low limit. In that case the median number of open files between replies stayed at 15 for Tasks and 18 for Insights in both builds.

We repeated Processes in a private Sway window with software rendering, limiting only the helper to 96 files. We alternated the original (A) and updated (B) builds in ABBA BAAB order, with six measured two-second intervals per run after warm-up. At the end of each run we counted 740–764 processes and 17 open files in the helper. Combined CPU time per refresh fell from a median of 15.87 ms to 12.95 ms. The individual runs ranged from 15.45 to 16.29 ms for A and 12.83 to 14.51 ms for B. Median combined proportional memory was 99.4 and 101.8 MiB respectively.

At the normal limit, a shorter ABBA check compared `15048c4` with `b4e91619`, which also reports missing app membership. With 760–781 processes and six intervals per run, median combined CPU times were 11.43 and 11.44 ms per refresh. Median proportional memory was 92.7 and 94.8 MiB. Shared pages affect that measurement, so these short runs cannot establish a change in private memory use.

The [scan benchmark](../tools/benchmark_scans.py) times the scan and the enclosing Tasks or Insights operation separately. It excludes the rest of the system readings. Use `--workers` to rotate batches of short-lived processes and check their identity, group membership and disk readings against independent procfs reads. It also checks that new processes start without rates, exited workers leave the cache and all handles close at the end.

## Checking groups after tasks exit

On 29 December 2026 I compared the Insights group sampler in `ebe96119` and `fb3afd04` on synthetic files. Each run alternated which build read first, with four warmups and 80 timed samples per build. The figures are the median of three runs’ median CPU times. They cover just the group checks and exclude process discovery and rendering.

With 192 steady groups the median rose from 1.152 to 1.167 ms per scan. With 80 live groups and ten groups leaving and ten entering on each scan, it rose from 0.476 to 0.530 ms. The extra 0.054 ms includes one final counter check on each confirmed empty group. Live groups get the available slots first. Real controller access times can differ from these cached test files.

## Opening the panel and changing pages

On 28 December, build `ecda0ab8` showed the full footer in 30 ms on first open and 23 ms on reopening with live counters. Neither close changed the panel size during the fade. The four-row test fixture resized once on first open as the widget learned the number of readings. Its next open kept the right size.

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

### Filtering and paging Processes

On 29 December 2026 we compared builds `b4e91619` and `8fd744ef` on 20,000 simulated processes. The [navigation test](../tests/TaskFrames.qml) pauses a CPU ranking, types a search and immediately presses Down. Timing starts at Down and ends at the first Qt frame with the matching row highlighted, keyboard focus in the table and details loaded. The test also checks the order of the page and the number of matches.

We ran each build four times in ABBA BAAB order on a private display, with six rounds per run. The table shows medians over 24 trials per build, or 72 for the three subsequent Down keys.

| Action | Before | After |
| --- | ---: | ---: |
| Select the first result for `w` | 34 ms | 17 ms |
| Select the first result for `worker-93` | 32 ms | 15 ms |
| Move down one row | 18 ms | 18.5 ms |
| Clear the filter with Esc | 20 ms | 20 ms |

The 95th percentile for the broad search fell from 36 to 18 ms. For the narrower search it stayed at 33 ms. The test excludes the time spent typing, live process reads and physical display latency.

We also timed individual requests to the helper with the same synthetic process mix and 96 window hints. The search sequence went from `worker` to `worker-9` to `worker-93`, back to `worker-9`, then cleared the field. The selection test used PID order, visiting a different row on each request. After two warm-ups we alternated build order for 16 trials per build. These medians exclude procfs, the pipe and drawing.

| Action | Before | After |
| --- | ---: | ---: |
| Build a fresh CPU ranking | 23.70 ms | 12.13 ms |
| Filter that ranking by `worker` | 20.50 ms | 2.12 ms |
| Clear the search after editing it | 15.91 ms | 0.12 ms |
| Move through 12 distinct rows, per selection | 0.67 ms | 0.36 ms |
| Expand a 5,000-process app with a search active | 6.33 ms | 2.03 ms |
| Collapse it again | 4.29 ms | 0.24 ms |

Peak traced Python allocations for the fresh ranking fell from 6,840 to 2,798 KiB. At 1,000 processes the peak fell from 368 to 167 KiB and the median over 40 trials fell from 0.90 to 0.54 ms. These peaks exclude the input snapshot.

In a separate retention check, each of eight snapshots had 20,000 unique process names. We visited 20 pages, searched for a missing name, switched to owned tasks and cleared the sample. Weak references confirmed that both changes released the previous process list. After garbage collection, traced allocations settled at 165 KiB from the second round onward.

The helper now formats process rows on demand and builds the position index only when needed. On the large list, opening another page took 0.11 ms, up from 0.08 ms, and the first jump to a distant process took 0.95 ms, up from 0.75 ms. In a separate test with 5,000 distinct launch scopes, a search with no matches took 1.65 ms, up from 1.43 ms. Filtering by a shared name prefix fell from 3.14 to 1.09 ms.

The updated build also passed 104 actions in four live stress rounds. During an 80 ms scan, two quick Next clicks moved from rows 1–50 to rows 101–150. All four trials needed just one lookup after the scan. The correct page appeared 65–66 ms after the second click, with no previous selection in the inspector.

We repeated the [Processes window benchmark](../tools/benchmark_window.py) with live readings and the usual file limit. Eight private windows ran one at a time in ABBA BAAB order. Each measured six two-second intervals after warm-up, with 798–835 processes at run boundaries. The median combined CPU time per refresh was 12.01 ms before and 12.20 ms after. The ranges overlapped at 11.22–12.63 ms and 11.51–12.56 ms. Median combined proportional memory was 97.5 and 97.4 MiB. This check found no clear change in routine sampling cost.

### Grouping apps

On 29 December 2026 we compared `f3fc33b5` and `ae81242a` with the [listing benchmark](../tools/benchmark_listing.py). We alternated build order after two warm-ups. Each trial averaged two requests. These medians measure helper CPU time and exclude procfs, pipe transfer and drawing.

With 20,000 simulated processes and 96 window hints, refreshing Apps took 12.72 ms before and 10.15 ms after over 40 trials. With the search `worker-93` active, it took 18.77 and 12.51 ms. Peak traced Python allocations above the input snapshot fell from 2,336 to 1,466 KiB for a refresh and from 2,880 to 1,441 KiB with the search active.

At 1,000 processes over 80 trials, refreshing Apps fell from 0.64 to 0.53 ms. Toggling a 250-process group with a search active rose from 0.103 to 0.111 ms per request. In 32 paired live Apps refreshes with 737–787 processes and no window hints, median helper CPU time was 5.89 and 5.83 ms. Reading Linux process data took about 5.3 ms in both builds.

### Following changing rankings

On 29 December 2026, build `67ec14e0` completed eight rounds of keyboard navigation on 20,000 simulated processes and three rounds on 1,003. The smaller list ends with three rows on its last page. The [navigation test](../tests/TaskFrames.qml) checks focus, selection, the sorted rows and the loaded details at the first matching Qt frame. These timings use a paused list on a private display with software rendering. They include helper requests and drawing, and exclude physical display latency.

With 20,000 processes, the median time from **Ctrl+End** to the last task was 34 ms. **Ctrl+Home** took 19 ms. Each jump used one request for the page and another for the selected task. After sorting by memory moved that task off the page, **Ctrl+L** brought it back into view in a single request, taking 33–35 ms.

We repeated the 20,000-process navigation test after adjusting column widths for large text, focus colors and the inspector. We ran `156d6d90` (A) and `44958fbd` (B) in BAAB order, eight rounds per run. Across 208 actions per build, both medians were 19 ms and both 95th percentiles were 34 ms. This comparison covers input latency on a paused list. It excludes subsequent changes to accessible text in Overview and the transition away from Insights.

Four live rounds moved the selected process from the top of the memory ranking to a page starting at row 19,801. Each refresh returned the new page and the same process in one request. The first matching frame appeared 102–105 ms after starting the scan, including an artificial 80 ms delay. Detaching the selection during the return scan kept the current page in all four rounds. One lookup against the new sample was needed each time. In two rounds a queued End task confirmation expired and the window reported the cancellation.

In eight further rounds of the [Services test](../tests/ServiceFrames.qml), opening a process from a filtered, paused list took 14–17 ms. Returning took 17–18 ms. Each step used one lookup against the same sample. The test verified that none of the displayed rows could receive a stop request while paused.

We compared automatic following with an explicit lookup of the selected page across 10,000 randomized requests on synthetic snapshots. They covered app groups, processes, searches, ownership filters, reused PIDs and varying page sizes. Half the requests used frozen snapshots. All 2,529 redirections matched the explicit lookup, and no frozen row was eligible for a stop request.

### Watching one task

On 29 December 2026 we compared the Processes window in `67ec14e0` (A) with the first version of the task activity graphs (B). The [window benchmark](../tools/benchmark_window.py) selects its own protected process, clears the search and leaves the inspector open while CPU rankings change. On a private display we ran BAAB ABBA, six two-second intervals per run. There were 734–821 processes at the ends of the runs.

The median CPU time per refresh for the window and helper together was 14.00 ms in A and 13.33 ms in B. The ranges overlapped at 13.28–15.32 ms and 12.41–15.01 ms. The medians of the four proportional memory readings per build were 99.92 and 99.75 MiB. The short runs show no clear change in cost.

We also measured the process scan alone, alternating the same implementations for four runs each with nine one-second intervals per run and 717–742 processes. Tracking reads and writes separately used the same procfs reads. Median scan CPU times were 5.10 and 5.20 ms. The ranges overlapped here too.

We checked the speed calculations against 24,000 simulated transitions. In 2,333 cases one counter fell while the sum stayed flat or rose. All of those intervals showed an unavailable speed. With eight short-lived workers per scan, Apps, Processes, Services and Insights also passed the identity and disk checks with the usual file limit and a 96-file limit.

For a separate expiry check on `569bafd9`, we extended the disposable window probe to 320 one-second intervals and chose the five-minute graph. The first reading stayed pinned across live refreshes and cleared when it expired. The inspector dropped 26 of 322 readings and finished with 296 spanning 299.04 seconds. The window and helper used a median 105.06 MiB of proportional memory during the run. Other test activity overlapped this check, so use the paired runs above for CPU comparisons.

### Searching and sorting Services

On 29 December 2026 we measured the cost of regrouping services on every request and of reusing their totals within one snapshot. The [listing benchmark](../tools/benchmark_listing.py) used 20,000 simulated processes, half in 500 services. We alternated the order of the two implementations over six pairs of runs with five samples each. These are median elapsed times per helper request. They exclude procfs, serialization and drawing.

| Action | Regroup each time | Reuse within one snapshot |
| --- | ---: | ---: |
| Build a fresh list | 12.28 ms | 12.19 ms |
| Search by unit or display name | 12.78 ms | 0.49 ms |
| Reverse the order | 12.25 ms | 0.12 ms |
| Switch columns | 12.70 ms | 0.35 ms |

The fresh list took about the same time. Peak traced Python allocations for building it rose from 411 to 518 KiB. With 1,000 simulated processes and 25 services, both versions took 0.54 ms to build a fresh list. Peak allocations rose from 23 to 35 KiB. These results measure work between readings and do not establish a reduction in live sampling cost.

We repeated the 20,000-process benchmark after adding per-resource process counts and stable sums. We ran builds `15839f35` (A) and `ae18f0b3` (B) in ABBA order with ten samples per run. The two median CPU times for rebuilding Services were 11.92 and 11.79 ms in A, then 10.99 and 11.30 ms in B. Sorting an existing list took about 0.35 ms in both. Peak traced Python allocations for rebuilding Services rose from 538 to 741 KiB because the helper holds individual readings until it sums each group. With 1,000 processes the increase was 10 KiB. Apps took about 13 ms at 20,000 processes in both builds and its peak rose from 2,498 to 2,578 KiB.

In a separate test we replayed one Linux snapshot with 767 processes, including 537 in the root control group or with no path. Iterating over process records directly and skipping those paths early reduced median CPU time to rebuild the service totals and rank 32 rows from 0.21 to 0.14 ms. We alternated implementations across 12 runs of 60 rebuilds each. With 20,000 simulated processes all in services, both implementations took about 20 ms per rebuild. These timings exclude reading the processes.

The [Services frame test](../tests/ServiceFrames.qml) uses ten processes per service. Every scan changes which processes lead on memory and disk activity. It checks sorting during an 80 ms scan, opening a process on a distant page, going back before and after a change of leader, filtering missing counters, reversing a paused list and resuming. Windows alternate between 920 × 570 and 462 × 424. Each measurement ends at the first Qt frame with the expected rows and keyboard selection.

With 20,000 processes and 2,000 services, opening the memory leader on the last page took one helper request instead of two. Median time to the first matching frame fell from 38.5 to 32.5 ms. Reopening the same process from the same snapshot took 29.5 ms either way. We alternated the two paths in six pairs of runs, with one trial at each window size per run. The comparison disabled the initial page lookup in the control runs and kept the remaining code identical.

### Input during a scan

On 28 December 2026, build `61db56d4` completed 460 live actions and 72 paused actions with 20,000 simulated processes in a private window. In five [stress runs](../tools/benchmark_listing.py) of four rounds each, the helper changed the leading process and delayed each scan by 80 ms. We timed each action from the click or last keystroke to the first matching Qt frame. This includes input handling, the helper and painting. It excludes the physical display.

| Action | Trials | Median | 95th percentile | Slowest |
| --- | ---: | ---: | ---: | ---: |
| Sort | 80 | 18 ms | 19 ms | 19 ms |
| Change page | 120 | 18 ms | 19 ms | 19 ms |
| Finish typing at 90 ms per key | 20 | 70 ms | 70 ms | 71 ms |
| Search during a scan | 20 | 80 ms | 80 ms | 81 ms |
| Sort during a scan | 20 | 86.5 ms | 89 ms | 89 ms |
| Expand an app during a scan | 20 | 83 ms | 86 ms | 86 ms |
| Collapse an app during a scan | 20 | 81 ms | 86 ms | 87 ms |

At 90 ms per key, the test scheduled a refresh just after the last key. The median lookup started 61 ms after that key and the scan started at 69 ms. For the last four rows, the test waited until a scan was already running before sending the input. All 80 actions used the next sample and one follow-up lookup. The [frame checks](../tests/TaskFrames.qml) also verify selection, focus and order within an expanded group.

In a separate test on a paused Apps list we alternated `2cd7135` with the update over four pairs of runs. With a search active, the median time to expand a group of 5,000 processes fell from 14 to 8 ms. Collapsing it took 5 ms, down from 11 ms. Narrowing `worker-9` to `worker-93` took 53 ms, down from 58 ms. Sorting the matches still took 18 ms on screen even though the helper alone took under 0.05 ms.

After the last counter formatting change, `ecda0ab8` passed a further 92 live actions, 72 paused actions and 32 filtered Apps actions. All 16 actions started during the delayed scan completed within 89 ms.

### Reading live processes in a guest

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

On 28 December, build `ecda0ab8` passed the two-display check with no extra blank frames in 295 frames. Three returns took 8–35 ms to show fresh readings. We also checked that both Radeon and NVIDIA usage and graphics memory appeared after leaving Tasks and that Pause and Resume still worked.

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
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 40s /usr/bin/python3 -IBS tools/benchmark_scans.py --fd-limit 96 --workers 8 --samples 10
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/timeout --kill-after=3s 110s /usr/bin/python3 -IBS tools/benchmark.py
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --processes 5000 --samples 9
../deck/tools/run-limited.sh --high 256M --max 512M --swap 0 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --processes 20000 --samples 5
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 45 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --frames --processes 20000 --samples 3
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --navigation --processes 1003 --samples 3
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --navigation --processes 20000 --samples 8
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 75 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --stress --processes 20000 --samples 4
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 45 -- /usr/bin/python3 -IBS tools/benchmark_listing.py --service-stress --processes 20000 --samples 8
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_panel.py --live --check
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 95 -- /usr/bin/python3 -IBS tools/benchmark_window.py --extended
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_window.py --processes --fd-limit 96
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_window.py --selected
```

The standard window benchmark uses two warm-up readings followed by eight measured intervals for each active case. The Processes-only run measures six intervals. Omit `--fd-limit 96` to repeat it with the usual limit. The output includes the helper’s actual file limit and open file count.

CPU time sums all threads. A full logical CPU is 100%. Per-update CPU time includes work between refreshes. It does not measure input latency. Resident memory (RSS) can count a shared page more than once. Proportional memory (PSS) divides those pages among the processes that share them. Both columns report median readings after each update.

The scripts use disposable state, discard task and terminal output, and print only aggregate statistics. A sixteen-second sample can miss slower device discovery and history writes. Repeat longer runs before drawing conclusions about battery life or sustained use.
