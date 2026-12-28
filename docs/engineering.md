# Inside Systems

## What the readings mean

- A dash or “Unavailable” means the reading is unavailable. CPU and transfer rates need two samples. A sleeping card is marked asleep.
- The graphics page identifies each device by its PCI address where available. It reads NVIDIA cards through the driver's optional NVML library and other devices through Linux driver files. The figures apply to the whole card. Memory activity measures time spent reading or writing GPU memory. Video memory used measures allocated bytes. Clock limits appear only where the driver reports them. For PCI graphics cards, Systems requests fan speed only while Technical details is open on the live graph. On other devices, selecting the card can trigger a fan reading so Systems can tell whether there are details to show. The display label counts connected, enabled physical outputs. It refreshes at discovery, approximately every 30 seconds, or after waking. A display connection tells you where the picture goes. It cannot identify the GPU rendering a particular app.
- Storage checks local capacity on entry, when disks change and at the next sample after five seconds on the Storage page or 25 seconds elsewhere. Per-drive throughput, time busy, average request latency and queue depth update at the normal sampling interval.
- Network shows bytes received and sent since the first observation, including local network traffic. The bar takes an initial reading when it loads. A private file in the login runtime directory holds interface names, counters and timestamps so readings can span panel openings without continuous polling. Without a usable login ID or private state, counting starts when the panel opens. Interface resets or changes between samples can cause undercounting. The date and time in the detail view mark the start of counting.
- The overview flags a wait when Linux reports at least 5% pressure on the processor, memory or storage. It flags low space when less than both 5% and 10 GB remain on the volume with your home directory. These are display thresholds. The pressure reading estimates how often work had to wait over the last ten seconds. Tasks can show a separate memory limit and pressure reading for their Linux control group.
- Process CPU is a share of the whole machine. App memory adds up resident memory and may count shared pages more than once.
- Tasks and Insights scan processes. Sorting and filtering reuse the last sample. Insights ranks up to three active processes per resource in a single sample. Hovering a CPU, memory or disk graph can show the highest measured individual process for samples taken in Insights. This alone cannot establish why a delay occurred.
- **Track apps** opts into process scans on the CPU, memory and disk graphs. For each sample, the graph stores only the name and value of the current user's top identifiable app for each resource. The helper uses the same grouping rules as Tasks and skips window titles, anonymous background tasks, sorting and group pressure checks. It never infers a leader for a previous reading. Historical points offer no process controls. Leaving these graphs switches off app tracking.
- Insights checks up to 192 control groups for recent CPU throttling, memory events and average waits of at least 5% over 10 seconds. It records up to five findings per reading and keeps the latest twelve distinct findings for up to five minutes. Group findings are collected only while Insights is open. This computer lists Linux, CPU policy and firmware details when available.

## Drive capacity

[Devices](../engine/devices.py) identifies hardware-backed disks from Linux sysfs. It uses device numbers, partition relationships and the block devices beneath mapped volumes to connect drives to the current mount table. A drive's physical capacity and a filesystem's usable capacity can differ because of partitioning, encryption, formatting and reserved blocks. Systems never adds together free space from different mounts of the same filesystem.

[Volumes](../engine/volumes.py) measures local filesystems with `statvfs` and uses `f_bavail` for space available to the current user. Bind mounts and Btrfs subvolumes share a reading. Remote, automounted and FUSE paths are excluded from measurement. An unmounted or locked drive has no current filesystem reading. Sampling never opens a raw device or changes a mount.

One background worker checks capacity. The live sampler waits up to 20 ms for the first result of a scan and can return the other readings while it finishes. A mount change invalidates the scan and its actions. A blocked filesystem call can still hold the worker until Linux returns. The worker checks for changes before starting further probes. Verified drive warnings survive a pending scan, and confirmed removals clear them.

### Drive controls

Only the Storage page requests action metadata. Each choice identifies one eligible filesystem and binds the operation to the device sequence, partition boundaries, filesystem identity and mount snapshot. Direct ext2/3/4, XFS, F2FS, FAT, exFAT and NTFS data volumes are candidates. Unmount requires a single measured mount under `/run/media/<user>`, `/media` or `/mnt` without nested mounts. Home, system, startup, encrypted, stacked, shared and ambiguous volumes are excluded.

After confirmation a [separate job](../ui/DriveJob.qml) runs the [drive helper](../engine/drive.py). It takes a nonblocking per-user lock, recomputes the choice, checks the desktop service's block identity, configuration and mount points with `busctl`, and rechecks the choice immediately before acting. Configured volumes such as fstab entries are declined. The helper calls [UDisks2 Filesystem](https://storaged.org/udisks/docs/gdbus-org.freedesktop.UDisks2.Filesystem.html) through `gdbus` with interactive authorization and an empty options dictionary. The desktop handles permission prompts. No password passes through Systems. A timeout has an unknown outcome and never causes an automatic retry.

The sampling process has no mount command. It invalidates the capacity cache after each request. Tests use fake block metadata and simulated operations, so they never request changes to the workstation.

## Health checks

[Health](../engine/health.py) uses existing meter readings, plus limits and leading processes when Insights is open. A host wait needs a ten-second pressure average of at least 5% in readings at least two seconds apart. A confirmed wait clears below 3%. Low available memory must stay below both 5% and 1 GiB. Resuming or a gap over twelve seconds starts a fresh assessment. Direct evidence such as a heat-limited GPU can appear on the first reading.

For space, Systems checks measured writable volumes, preferring Home and then the system drive. It warns below both 5% and 10 GB free. It skips startup and tiny utility partitions. It uses reported charge while discharging for low battery alerts. A missing core reading is shown as incomplete. These checks cover current conditions and cannot rule out faults that have no visible counters.

## Resource history

[Trends](../engine/trends.py) is off until you choose **Save resource history**. The window and bar use a private SQLite file at `$XDG_STATE_HOME/systems/trends/history.sqlite3` (normally under `~/.local/state`). The file is unencrypted and readable only by your account. It stores the recording preference, timestamps, resource keys including GPU identifiers, counts, sums and peaks. No process names or window titles are saved. **Clear and stop** removes readings for all these resources and keeps recording off. Network accounting has independent storage and controls.

Each minute can include up to one reading per second per metric across all open helpers. The first reading, minute changes and clean exits publish the data. A crash or a setting change in another window may lose the last unpublished minute. Charts show measured averages and peaks, grouped into one minute, 15 minutes, one hour or six hours. Each range includes the current partial interval. Buckets are aligned to UTC and labelled in local time. Samples from active views are more frequent and carry more weight. The oldest readings roll off when recording and only the last 30 days are shown. Turning off recording preserves existing rows until recording resumes or you clear the data.

The open chart keeps one set of interval totals in memory. Each refresh checks the database for changes in the same transaction that reads the recording preference. A change from either window, a different chart or a new minute causes a fresh read. The current window adds unpublished readings separately, checking the stored seconds to avoid double counting. A failed transaction discards the cached totals.

The bar checks network counters on startup, about every five minutes when closed and near midnight. A hidden desktop window uses the same schedule. With resource history enabled they also check CPU activity over a brief interval, memory and active graphics cards. This path skips per-core readings, pressure reports, process lists and drives. A manually paused view skips these resource samples, though other views can still record. A closed desktop app alone cannot record. Brief spikes between samples can go unobserved.

## Related processes, services and sign-in

[Task context](../engine/task_context.py) reuses the current process sample. Links combine process ID and start time. They respect ownership and group filters, skip loops and newer parents, and show up to four ancestors and eight busy children. A process can exit between samples. In that case Systems keeps its old identity separate from any replacement.

Services groups processes by the closest systemd service in the control group path. It skips application scopes and the login manager’s umbrella service. The list shows up to 32 matching services by CPU use, then memory and disk activity. Search applies before that limit. Missing readings can leave totals incomplete. Memory includes shared resident pages.

[Startup](../engine/startup.py) checks desktop autostart entries, sign-in target links for user services and simple, literal Omarchy launch declarations. It respects desktop file overrides and visibility rules. It never evaluates scripts or returns command arguments. The read-only list is capped at 64 and refreshed at most once per minute while open. Timers, generated units, on-demand activation and arbitrary scripts are outside its scope. A configured item can fail or choose to exit at login. This view skips the live process scan.

## Drive health

[DriveHealth](../engine/drive_health.py) reads existing UDisks2 SMART reports on Storage and Insights. A background thread gives each call up to 250 ms and each batch a three-second deadline. These checks never start the service, ask for permission, enable SMART, start a test or request an update. Additional attributes are requested only for active devices. A Linux temperature reading may be available for an active NVMe controller even without SMART data.

Storage and Insights check for new reports every two minutes. The in-memory cache matches device name, capacity and Linux disk sequence. If a refresh fails, System Health keeps an active warning until a newer report replaces it, the drive changes or the original report is more than 15 minutes old. Older reports on Storage show their timestamp. A historical error count or estimated endurance of 100% alone does not trigger a critical warning. Counters vary by controller. Drive serial numbers stay out of the UI and saved history.

## Live app speeds

[AppNetwork](../engine/app_network.py) requests established TCP counters from the local Linux kernel while the Network switch is on. It compares received and acknowledged bytes for connections present in two successive readings. Idle sockets do not trigger a process scan. Only the current user's sockets are eligible. The helper uses an internal socket identifier to associate activity with verified process owners. It never requests packet contents or saves addresses, ports, app names or rates. Switching away, pausing or toggling the control discards the comparison baseline.

Counters include local transfers. UDP and QUIC, short-lived connections, kernel traffic and other accounts are outside coverage. Up to 96 busy connections are matched to apps and the busiest eight apps are returned. Ambiguous owners are skipped. Cached ownership is rechecked on each active reading and refreshed at least every ten seconds during activity. A newly shared connection can be attributed to its previous owner until then. **Some app traffic couldn’t be measured** indicates a limit, missing access, changing counters or incomplete attribution.

## Network history

Linux boottime advances during suspend. Comparing it with the monotonic clock lets the [sampler](../monitor.py) distinguish sleep from a sampling delay. If a live scan spans sleep or stalls for over 20 seconds, Systems takes a fresh snapshot and marks a gap. It sends a task signal at most once and never repeats a recording edit on a retry. A second interruption fails the request. [Network](../engine/network.py) also timestamps the adapter read itself. If that read spans midnight or a clock jump, the helper retries it once before updating the totals.

[History](../engine/history.py) stores a private checkpoint in `$XDG_STATE_HOME/systems/network-history.json`, normally `~/.local/state/systems/network-history.json`. The file contains the latest per-interface counters, a boot identifier, timestamps, total bytes received and sent, and aggregate counts for up to 90 recorded days and 24 recorded months. Only the current user can read it. A single writer owns the checkpoint, and each save replaces the file atomically.

The first reading establishes a baseline. An existing saved session can seed history once if it began on the same local day. Linux interface counters can include earlier bytes with unknown dates. Systems shows these separately. It prefers physical adapters, falling back to non-loopback adapters when physical counters are unavailable. Network traffic includes local transfers.

The open panel or desktop window samples counters with the other readings and checkpoints them every two minutes, on a date change and on orderly shutdown. If an adapter appears or disappears, or its counters reset, Systems saves immediately. It retries a failed history write at the next reading. When its panel is closed, the bar starts a short counter check about every five minutes and near midnight. When paused, the open helper checks only network byte counters on entry and follows the same schedule. Its reply leaves the graphs, rates and task selection untouched. Resuming requests a fresh calendar. With both views closed there is no resident sampler. Device resets, interface changes, reboots or a gap before shutdown can leave bytes unobserved. After a reboot, the first sample establishes a new baseline without losing prior totals.

When both views are open, one helper writes the history file. The other reads it and calculates a live total. Each retries ownership as needed. Pausing, hiding or closing a view lets the active view take over after the last successful save. The login counter has a separate lock and follows the same rule. A hidden or paused view can still perform a scheduled check if neither view is active.

The reader keeps its running total in memory and remembers up to 16 observations around resets and calendar boundaries. A sleeping writer may miss a reset that the other view saw. The reader can fill in verified missing bytes if its readings fit entirely inside the writer’s uninterrupted interval. Overlapping reads and known disconnects cannot supply a correction. A subsequent read failure leaves earlier evidence intact. Only later observations extend the new baseline.

The reader keeps corrections separate for up to 16 date ranges. Two independently measured resets on different days can each keep their dates. If the range limit is reached or another reader has published part of the correction without identifying its dates, Systems retains the remaining total and marks uncertain periods as partial.

The checkpoints include the start and end of the latest read and the start of the uninterrupted interval, all on the monotonic clock. If Systems recovers bytes, it saves the cumulative correction in each direction. This lets a third reader recognize bytes another view already recovered. Older files supply a baseline without requiring these fields.

Before exiting, a reader with unpublished observations tries to take the writer lock one last time. It rechecks the saved counters and recording preference before saving. If rapid changes exhaust the buffer, a missing interval counts as a gap. The helper times the start and end of each adapter read. If another view saved a newer baseline during the read, the next unambiguous reading supplies the delta.

A transfer spanning a local date change counts once toward the cumulative total. If both samples were in the same month it also counts toward that month. Systems leaves those bytes out of periods it cannot identify. Both adjacent dates may describe the same transfer. Never add the excluded amounts together. **Partial** indicates missing readings or an unresolved older flag. Missing periods never appear as days of zero usage.

The v1 checkpoint retains its original period flags for older readers. Optional details distinguish gaps from measured bytes spanning a boundary. A boot and sample timestamp identify stale details after an older writer updates the file. For older data, Systems can explain a single boundary only when every day is still present, the two dates are adjacent, the flags agree and all totals reconcile in both directions. It never changes stored totals to make them match.

The first complete sample sends the recorded days and months to the panel. On the same local date, the helper sends fresh totals and skips building the calendar again. The panel updates the rows for today and this month by date. A date change or an unavailable reading triggers a fresh calendar on the next successful sample.

Saving history is on by default. The Network control saves the choice in a private `network-recording` file beside the checkpoint. Each change has a new revision. A queued change must match the revision displayed when the user clicked. This prevents an older opt-in from reversing a later opt-out. While saving is off, the panel reads the checkpoint without updating it. On resuming, a boot identifier and monotonic timestamp guard the first new baseline until it is safely written. Older `off` preferences remain valid. A build that cannot read the new preference format leaves recording disabled.

The session counter continues to use a separate owner-only file in `$XDG_RUNTIME_DIR`. Both files with transfer counts contain unencrypted JSON. None of these records include URLs or file names.

## How it works

[Systems.qml](../Systems.qml) opens the panel. The [desktop entry](../desktop/starbay.systems.desktop) uses Omarchy’s launch-or-focus command and starts a [resizable window](../desktop/shell.qml) in its own Quickshell instance. Both load [Desk.qml](../ui/Desk.qml) and use the same Omarchy menu colors, typography and keyboard hints as Hatchway. A wide window shows the selected graph beside the overview. Narrowing the window keeps an explicitly selected resource open.

Each [session](../ui/Session.qml) shares one [Python helper](../monitor.py) between the overview, resource details and tasks. The helper uses the standard library and exchanges JSON over private pipes. Closing the bar menu releases focus. The last page stays visible through Omarchy’s fade, then unloads. A screen lock removes it immediately. If the user has just changed recording settings, the session lets the existing helper finish the request before closing its input. Each request has a six-second deadline. Reopening waits for pending changes and starts a fresh session.

The [desktop observer](../ui/WindowExposure.qml) checks for a frame after a live reply or exposure change. If the compositor stops delivering frames, the session suspends its refresh timer and releases task readers. After a minute idle the helper exits, releasing Python and graphics driver memory. Manual pause keeps the helper for sorting and searching frozen tasks. An unfocused window that keeps receiving frames continues to update.

A closed bar or a desktop window whose helper has exited runs a [short history check](../ui/CheckpointJob.qml) on the usual schedule. A check that becomes due while the previous writer finishes is queued once. Both the outgoing helper and the short check get up to four seconds to finish, with a shorter grace period on return. The desktop waits for the old helper or check to exit before starting a new helper. It requests a new snapshot, rate baselines and calendar before enabling task actions. The first new observation starts a separate line in the live chart. Earlier points expire on the usual five-minute schedule.

The bar reserves space for the health summary and six resource rows on first open. Subsequent opens use the last row count held in memory. This keeps the controls in place while the first reading arrives. Different hardware or a longer warning can change the height. Overview takes its second sample after 350 ms to measure rates, then follows the selected refresh interval.

[Workloads](../engine/workloads.py) groups processes using window information and app scopes. AppImage launchers and app scopes can share an identity when there is evidence for the same user and application. Unmatched work goes under Background tasks. Searching returns matching background tasks directly. The full Processes view remains flat.

The [process reader](../engine/process_reader.py) uses Linux `PIDFD_GET_INFO` when available. It keeps one PID descriptor and one procfs directory open per cached process, up to 1,024 processes with 128 descriptors reserved for other work. It reads fresh counters and credentials every time. When the process identity, caller and stat record match exactly, the reader can reuse parsed fields. It checks I/O access again and skips parsing only if the newly read bytes match. A control group path can serve several processes in one scan after the reader verifies its kernel ID.

Beyond the cache limit, Systems opens and closes one extra pair of descriptors at a time to check identity and reuse verified groups. Unsupported kernels and tight descriptor limits use ordinary procfs reads. If the helper runs out of descriptors during a scan, it releases the cache and retries without it. If procfs and the helper cannot be confirmed to use the same PID numbering, the list remains read-only. Leaving live task tracking, pausing or hiding the window releases the handles.

End task and Force stop require separate confirmation for a selected process. The helper checks process identity and ownership again before sending a signal through a Linux PID file descriptor. Force stop becomes available only after the helper acknowledges the initial signal and a later sample finds the same selected process. Changing the query or pausing clears that eligibility. An unanswered window close can reveal a single verified window owner for inspection. Systems never escalates to a signal on its own.

## Why this stack

### Readings and window requests

The task table uses resident memory for a quick comparison. **Measure memory share** opts the selected app into proportional set size from Linux `smaps_rollup`. The helper checks the process identity before and after each read and caches results for one snapshot. It tries the 128 largest members first and stops starting new reads after 75 ms. A read already in progress can take longer. Partial results never include resident memory as a substitute.

The app close confirmation records the exact Wayland handles, addresses, app IDs and owning process identities. If a refresh is already in progress, the confirmation waits for it to finish. A new task sample taken after confirmation and a live window check must still agree. Systems requests a normal close through Wayland. A changed target cancels the request. There is no automatic escalation to a signal.

The NVIDIA app view queries the selected awake card on demand. Where available it merges duplicate graphics and compute clients, then groups verified processes belonging to the current user. The table shows up to eight rows ordered by measured graphics memory. The activity column uses the highest of the member processes’ latest measured streaming multiprocessor activity readings in the previous second. These percentages can overlap. The driver reports PIDs without start times, so this read-only attribution is approximate.

### Runtime

The current interface is in English.

QML lets the widget share Omarchy’s keyboard handling, theme and panel placement. Small JavaScript functions format readings. The helper runs in a separate Python process so that reading devices and grouping processes stay off the UI thread. The standard library handles procfs, sysfs, local filesystems and the optional NVIDIA driver interface without a package installer.

Only the visible page of tasks crosses the pipe, along with details for the selection. The helper groups a sample once per mode, window list and scope. Refining a search checks the previous matches across all pages. A matching child keeps its whole app in the results. Background tasks match individually. Sorting and expanding reuse the matches. The helper formats rows on demand and retains up to two pages and two sets of process relationships. A fresh sample drops those caches. The selected process must still be visible to become actionable.

The list follows the selected process by PID and start time. A process that moves can supply a destination page or a matching collapsed group. Scrolling or sorting stops automatic following until the next explicit selection. The session remembers that choice when Tasks is reopened. Sorting starts on page one and preserves the selection and expanded group.

While only the selection is changing, arrow keys move immediately through the current rows. The helper receives the latest selection and the controls wait for the matching revision. During a page turn, extra keystrokes update the destination row. Losing focus or changing the filter cancels that move. If the requested page disappears, the session keeps the offset the helper returned and leaves the selection empty.

Search waits 95 ms after the first keystroke. Subsequent edits use a 48–95 ms delay based on the time between keys. Enter, Down, clearing the field and inserting multiple characters at once bypass the delay. If a refresh is in flight, its reply can only select a result when it belongs to the current query.

[The request benchmark](../tools/measure.py) measures time from writing a request to receiving a reply. It includes the helper’s JSON encoding and pipe transfer. It excludes startup, QML layout, rendering and real window discovery. Apps uses synthetic window associations. The [performance report](performance.md) covers the full desktop window, the background cost of a paused view and comparisons with terminal monitors.

## Local checks

For a local update, run `/usr/bin/python3 -IBS tools/package.py /absolute/new/path/starbay.systems` with an existing parent directory. Validate the result with `omarchy plugin validate /absolute/new/path/starbay.systems`. The generated entry point includes the version and a fingerprint of the widget contents. Omarchy can otherwise reuse old QML at the same file path after detecting an update. Hover over the bar wave to check the loaded version.

To install or update the desktop application, run `/usr/bin/python3 -IBS tools/desktop.py /absolute/new/path/starbay.systems` against the validated package. This writes the launcher in `$XDG_DATA_HOME/applications`, its SVG in `icons/hicolor/scalable/apps` and a versioned copy in `starbay/systems` under the same data directory (normally `~/.local/share`). The app uses the installed Omarchy Ui and Commons modules. It can run independently of the bar plugin and the checkout. Close any previous window and reopen Systems to use the new build.

The package checks the desktop ID and version in [Product.js](../ui/Product.js) against the manifest. Options shows the running version and the first eight characters of the package fingerprint, taken from the loaded helper path. A checkout without a packaged path shows just the version. The bar offers **Open window** when Quickshell can find the visible desktop entry. It runs the same desktop launcher as Hatchway.

The [desktop installer](../tools/desktop.py) records the previous build in the same launcher as the current one. Reinstalling the same build preserves that choice. Cleanup verifies the package and shell fingerprints, checks local launchers and running commands for references and rechecks before removing a build. It never needs network or resource history. See [desktop recovery](../INSTALL.md#recover-a-previous-desktop-build) for preview, cleanup and rollback commands.

Run these commands at the repository root with Omarchy installed and the Deck checkout alongside this directory.

```sh
omarchy plugin validate .
/usr/bin/python3 -IBS -m unittest discover -s tests
/usr/bin/python3 -IBS tools/measure.py
/usr/bin/python3 -IBS tools/measure.py --track-apps
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tests/check_ui.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tests/check_ui.py --curve
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tests/check_window.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tests/check_insights.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_panel.py --check
```

The graphical tests use disposable headless sessions. The panel test sends pointer events during a refresh, uses synthetic processes and guards against sending signals. The curve test renders the bar icon at 100%, 125%, 160% and 200% with Mesa OpenGL and checks the edges for intermediate shades.

The [panel benchmark](../tools/benchmark_panel.py) reports the first visible frame, the first frame with a complete footer and the first readings. Add `--live` to test the packaged widget with local counters and disposable history. Both modes report only timings and geometry.

The [listing benchmark](../tools/benchmark_listing.py) measures sorting, searching and paging with thousands of synthetic processes. By default it measures the helper alone. With [`--frames` on a private display](performance.md#repeat-the-measurements) it measures time from a click or the last keypress until the correct first row is visible. With `--stress` it also changes the leading process on every scan and checks search, sorting, expansion and collapse during an 80 ms delay. The report counts helper requests. It times the scan and the lookup against the last input. A negative `scan_ms` means the scan was already running.

The desktop test launches the packaged app twice, checks that a single window remains, resizes it, switches workspaces, navigates with the keyboard and quits. It checks that hidden Tasks stops scanning, starts fresh on return and respects a manual pause. The test shortens the idle delay only in its disposable package. It stalls a background check and verifies that repeated workspace changes cannot extend its deadline. It checks [rapid navigation](../tests/TaskNavigation.qml) as tasks move between pages and groups, services change leaders and startup entries move. The [sort and search checks](../tests/TaskQueries.qml) use the real helper with synthetic processes.

The optional [native Hyprland test](../tests/check_hyprland.py) runs a separate compositor and two virtual outputs in Bubblewrap. It needs a Mesa PCI render node, the wlroots 0.20 development files, a C compiler, pkg-config, gtk-launch and wtype. The [headless host](../tests/hyprland_host.c) counts text edges in each primary frame to catch unexpected blank frames. It saves no images. The test moves a tiled and floating window between workspaces, checks off-screen polling and verifies that launching Systems again refocuses the same window on the second display.

```sh
../deck/tools/run-limited.sh --capacity --high 768M --max 1G --swap 0
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 48 -- /usr/bin/python3 -IBS tests/check_hyprland.py
```

The optional [stability check](../tests/check_stability.py) runs the packaged bar and desktop together with live Linux counters. It needs a network adapter. Both views use the same disposable history. It tests sorting, navigation, pause, close, writer handoff and the consistency of both network totals and resource history. For each quarter of the run it reports median proportional memory, private dirty memory and open file counts for each process. Private dirty pages help distinguish changes in the app’s own allocations from changes in the number of programs sharing a library. No task names or transfer counts leave the private session.

```sh
../deck/tools/run-limited.sh --capacity --high 768M --max 1G --swap 0
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 50 -- /usr/bin/python3 -IBS tests/check_stability.py
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 750 -- /usr/bin/python3 -IBS tests/check_stability.py --cycles 12 --step-ms 1000
```

Add `--hold-seconds 900` to keep both task lists open for 15 minutes before cycling. Increase the GUI runner deadline by at least the same amount and allow for timer drift. The report includes combined memory for simultaneous samples and reconciles day and month totals with the running counter. Process termination and physical sleep transitions need separate testing.

## Screenshot tour

[The tour](tour.md) uses the real window with a fictional workstation. The capture tool stages the UI and translations with a [fixture](../tests/gallery_data.py) in place of the Linux helper. It has no access to a live monitor through that entry point. Use a fresh, private destination for each run. Add `--light` for a light palette or `--compact` to check a narrow tile.

```sh
umask 077
shots=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/systems-gallery-XXXXXXXX")
../deck/tools/run-limited.sh --high 768M --max 1G --swap 0 --capacity
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tools/screenshots.py "$shots/window"
```

Review each capture for text wrapping, control placement and example values before replacing the PNGs in `docs/screenshots`. Keep the existing 1280 × 640 [cover](../branding/cover.png) for the GitHub social preview. The widget and installed app omit the gallery and development tools.

## Release checks

Use [the installation guide](../INSTALL.md) to test the bar and desktop from the same package. For a release, keep the manifest and Product.js version in sync, add a matching [changelog](../CHANGELOG.md) entry, update the installation examples, and commit the tested files. From a clean checkout, create a new output directory for the candidate.

```sh
mkdir -p dist
/usr/bin/python3 -IBS tools/release.py dist/0.2.0
(cd dist/0.2.0 && sha256sum --check SHA256SUMS)
```

The tool takes one committed tree and creates the source archive, an Omarchy bundle with the packaged widget and both installers, and SHA256SUMS. It omits Git metadata and normalizes archive timestamps and ownership. Extract each archive in a private folder. Rebuild from source and compare the result with the packaged widget. Validate the manifest and test the desktop installer with a disposable XDG data directory. Test the [widget installer](../tools/widget.py) with a temporary home and simulated shell commands as in [the installer tests](../tests/test_widget.py). A temporary home alone cannot isolate a running shell. Check upgrade and recovery using the previous bundle. Checksums detect changed files. Publishing and signing are separate steps.

## Reuse

Systems is an original implementation. The application code is MIT-licensed. For contributions, only incorporate external source code or assets with verified MIT terms. Record the source, exact revision and applicable notices with the contribution. Keep third-party notices intact. The installed shell, Python runtime and graphics drivers are external dependencies.

## Systems icon

Use [the full cream-wave mark](../assets/logo-dark.svg) for every app identity, including the window title bar, launcher, in-app header and footer, and T3. It has explicit SVG fills so desktop renderers that ignore color-scheme media queries still draw the pink edge and cream signal. [Horizon.qml](../ui/Horizon.qml) renders it at the display's pixel density. The desktop installer uses [icon.svg](../assets/icon.svg) and the project alias is [starbay.systems.svg](../assets/starbay.systems.svg). The release check requires both files to match the full mark byte for byte. After regenerating the [master drawings](../branding/master), copy the full mark to both paths.

The bar control has its own monochrome treatment. [SignalIcon.qml](../ui/SignalIcon.qml) draws the small drawing’s wave in the bar foreground color, with antialiasing at fractional scales.
