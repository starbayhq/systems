# Systems for Deck

## Unreleased

- Search Tasks by document title or workspace, even when several windows share one process. **Switch to window** follows the match and cancels if the target changes during a click.
- Apps opened while Tasks is already visible now appear with their window titles once Hyprland supplies their process IDs.
- Tasks drops stale window details when a PID changes hands. An app launched in its own scope can now appear separately from the terminal that started it.
- In small tiles, task confirmations make room for the warning and let you scroll back to the target with the keyboard. Screen readers can announce the target and warning on both buttons.
- Insights shows wait percentages and how often a group hit a limit. The latest out-of-memory kill stays visible for up to five minutes, even if the affected task has exited.
- **See live tasks** shows your processes in the affected group and explains an empty list. Back and Esc return to the same finding or busy process when it’s still available, even if the order changes.
- Insights separates waits in different groups and restarts the five-minute check after gaps in group coverage.
- Pinned readings stay on the same moment as samples arrive, when you switch windows and when you change the graph range in Options. Saved history skips empty intervals with the arrow keys.
- Live graphics and battery graphs start fresh when a device returns. A replacement graphics card no longer inherits the previous card’s peak or list of apps.
- Apps and Services show how many processes contributed to each partial CPU, memory or disk total. Pin a reading to see the counts at that moment. Peaks use complete readings only.
- Tasks explains when CPU and disk need a second reading, including while paused. Slow hardware queries no longer create artificial spikes in process disk speeds.
- Network and Storage mark partial speeds with an asterisk. Graphs leave a gap for the affected direction and keep complete readings in the other direction.
- Speeds below one byte per second show **<1 B/s**. Insights distinguishes unavailable process readings from measured inactivity.
- Task readings and partial markers fit narrower windows at large text sizes. Scroll to the read and write speeds of a pinned task without losing the sample.
- In narrow windows with large text, pinned graphs keep the time alongside the readings. Network and Storage include both transfer speeds in the graph description for screen readers.
- Scroll down to see the app behind a pinned spike without losing the reading. Press Esc to return to live values, even with the pointer resting on the graph.
- Overview brings a scrolled-away row back into view before opening it with the keyboard. Graph labels and navigation adapt to light and dark menu colors.
- Select an app or process to see its latest CPU, memory and disk readings alongside recent peaks. Pick a peak to compare all three at that moment, including disk reads and writes.
- If a CPU or disk counter goes backwards, Tasks waits for a fresh pair of readings for that resource.
- Choose **Follow task** or press **Ctrl+L** to find a selected task after sorting or scrolling away. During live updates, a task that changes pages stays in view.
- Press **Ctrl+Home** or **Ctrl+End** to reach either end of the full task list. Repeated Down presses after a search carry over while results load.
- While paused, open a service’s busiest process and explore parent and child processes in the same snapshot. Task actions stay disabled.
- Search finds app names as displayed and startup items beyond the first 64 results.
- Sort Services by name, CPU, memory or disk activity. Select a service to inspect its largest contributor for that resource. Compact windows keep headings in view while you scroll.
- Process links open directly on the matching page. Use Back or Esc to return to your Services search. A change of leader clears the selection.
- Sort Processes by user. Press Down from a task heading to select the first result, even while the list is reordering.
- Tasks warns when access restrictions leave gaps in a list. CPU and disk rates start fresh if a process changes user.
- On supported Linux systems with a low open file limit, Tasks and Insights can scan processes faster without keeping process files open between readings.
- Keyboard focus follows the same child process when the list reorders. If a refresh invalidates a confirmed stop, Systems tells you that no request was sent.
- Switching from Overview to Tasks or Insights keeps navigation in view. Services and Startup keep your place when the list shrinks.
- Large process lists load faster and use less temporary memory. Searching, clearing a filter and expanding or collapsing a matching app are faster too.
- Quickly clicking Next twice now advances two pages, even during a refresh. End and Up follow the last row as the final page grows or shrinks.
- Tasks reserves space for distinct apps when one process has many windows. Systems warns when some window details are missing.
- Insights pairs each drive with its free space and each graphics card with its display role. When text needs more room, these readings move below the device names.
- After sleep, graphs leave a gap and speeds return after two fresh readings. Pending confirmations expire. Pausing also releases the graphics driver session and the mount watcher.
- Systems rechecks network counters on wake and reconnect. After a pause, recording controls wait until the active writer is known. If saving a change fails as the panel closes, the bar reports it on reopening.
- A slow drive can take longer to show its free space without holding up the other readings. Drive warnings stay visible during the check. Mount controls wait for a verified result.
- Tasks and Insights use less CPU on supported Linux systems. Missing processor readings no longer keep Tasks refreshing faster than your chosen interval.
- The active view takes over network history when the other view pauses or goes off-screen. Systems preserves observed reconnects and date changes and can recover verified bytes when one view misses a counter reset.
- Closing the panel or window lets an accepted request to stop recording finish. If a recording change fails during close, the desktop stays open so you can retry. An older request to start saving can no longer reverse a newer choice to stop.
- Hidden desktop windows suspend live scans and free the sampler’s memory after a minute. Returning keeps recent readings and shows a gap in the graph for the time away. A manual pause survives workspace changes.
- Network history explains bytes counted across midnight. Focus a marked day or month to see the exact amounts.
- Options shows the running build. Desktop updates keep a [rollback option](INSTALL.md#recover-a-previous-desktop-build) and clean up verified older builds.

## 0.2.0 · 26 December 2026

Systems brings the new health, history, app bandwidth, drive and task views together in both the bar and standalone app. Open **Overview** for a quick check, **Tasks** to investigate an app or service, and **Insights** for recent delays and details about your computer.

The Omarchy bundle now includes a [widget installer](INSTALL.md#bar-widget) that keeps the previous version on updates. On short windows, Options opens separately so you can get back to the task you selected. Scrolling a confirmation out of view keeps it from submitting. Long history charts use less temporary memory. [Take the tour](docs/tour.md) with example readings.

## 0.1.7 · 26 December 2026

History keeps graph readings in view during keyboard navigation. Selected resource labels, chart peaks and task focus are easier to see. Back returns to the warning you followed in Insights, and longer messages have room to wrap.

## 0.1.6 · 26 December 2026

Tasks now shows which processes started others, which background services are busiest and what is configured to start at sign-in. Jump from a service or related process to its exact entry. Startup is a read-only view and never runs a command.

## 0.1.5 · 26 December 2026

Storage now shows a drive’s latest health report and temperature when available. Expand the report for power-on time, wear estimates and error counts. Older reports are dated and marked as stale. Systems reads these details without requesting a test or changing a drive setting.

## 0.1.4 · 26 December 2026

On Network, opt in to live download and upload speeds for your apps. Systems shows activity from established TCP connections in your account and flags incomplete readings. Leaving Network stops the check. App speeds stay out of saved history.

## 0.1.3 · 26 December 2026

Processor, Memory and Graphics now offer local activity history over an hour, a day, a week or 30 days. Supported temperature readings have their own chart. Recording starts when you turn it on and can be stopped or cleared separately from network totals.

## 0.1.2 · 26 December 2026

Overview now highlights sustained waits, low free space, and other measured concerns. Open a finding for a practical next step. System health in Insights separates recent group limits from current machine-wide conditions.

## 0.1.1 · 26 December 2026

The window title bar, launcher, header, footer and project icon now use the same cream wave, pink edge and green arc. The monochrome bar control continues to follow your theme.

## 0.1.0 · 26 December 2026

The first release candidate for Omarchy brings the bar panel and the desktop app together. [Install either or both](INSTALL.md).

- **Overview** shows the resources in use and the space left on each mounted local filesystem. Select a drive to see its volumes. Supported data volumes offer Mount or Unmount with confirmation.
- **Tasks** groups apps and separates background work. Search, inspect individual processes, measure shared memory or request a normal window close. Ending a process takes a separate confirmation.
- **Insights** shows when Linux observed delays or a group of processes hit a limit. You can also find your hardware, operating system and display settings here.
- **Network** keeps session, daily, monthly and running totals locally. Pausing freezes the graphs while lightweight counter checks continue. You can turn off saving in Network.
- **Graphs** let you pin a reading and press Esc to return to live data. On processor, memory and storage graphs, turn on Track apps to see the busiest identifiable app at each new reading.

### What to expect

The interface is in English. Network totals include local traffic. Systems cannot reconstruct dates for transfers made before tracking began. It marks uncertain periods as partial, including transfers it cannot place on one side of midnight. With the desktop app alone, tracking requires an open window.

NVIDIA app readings depend on driver support. An unmounted or locked volume has no free-space reading. The desktop handles permissions, and Systems leaves system volumes and busy filesystems alone.

[Performance measurements](docs/performance.md) · [How the readings work](docs/engineering.md) · [MIT license](LICENSE)
