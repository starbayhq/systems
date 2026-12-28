# Systems for Deck

## Unreleased

- Switching from Overview to Tasks or Insights keeps navigation in view. Services and Startup keep your place when the list shrinks.
- In large task lists, narrowing a search and expanding or collapsing a matching app are faster. Sorting reuses the same matches until the next refresh.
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
