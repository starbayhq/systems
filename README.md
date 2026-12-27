<h1 align="center">
  <img src="branding/cover.png" width="100%" alt="Starbay Deck. Systems. Your computer. At a glance. A live signal crosses the rising sun.">
</h1>

<p align="center">
  <a href="INSTALL.md">Install</a> &nbsp; ✦ &nbsp;
  <a href="docs/tour.md">Screenshots</a> &nbsp; ✦ &nbsp;
  <a href="#find-what-you-need">Look around</a> &nbsp; ✦ &nbsp;
  <a href="#network-history">Network history</a> &nbsp; ✦ &nbsp;
  <a href="#keyboard-shortcuts">Shortcuts</a> &nbsp; ✦ &nbsp;
  <a href="CHANGELOG.md">Release notes</a>
</p>

<p align="center"><em>What’s slowing down your computer?</em></p>

**Systems for Deck** shows you what’s running, how much space each drive has left and whether apps are waiting on the processor, memory or a drive. Start with a quick reading in the bar. Open a graph to follow a spike or dig into individual processes in a separate window.

## Try it

[Install Systems 0.2.0](INSTALL.md) on Omarchy. Open Hatchway or the Omarchy launcher and type **Systems**. You can also search for **system monitor**, **activity monitor** or **task manager**. Click the wave in the bar for Overview or right-click it for Tasks.

Choose **Open window** in the panel or press **Ctrl+O** to open or focus the desktop app. The two views have their own live graphs and selections. They share saved network totals and optional resource history. Open **···** or press **Ctrl+,** to see the version and build running in each view. Both views follow your shell theme.

[![Systems showing processor activity, a measured delay and a suggestion for investigating it](docs/screenshots/overview.png)](docs/tour.md)

[Take the screenshot tour](docs/tour.md) with example readings, or jump to [network use](docs/tour.md#which-app-is-downloading), [drive health](docs/tour.md#where-can-i-save-a-large-file) or [startup apps](docs/tour.md#what-starts-when-i-sign-in).

## Find what you need

- **Overview** shows the processor, memory, graphics, storage, network and battery when available. Open a warning or a reading to see its graph and a short explanation. Point at a sample to read its value or click to pin it. **Technical details** reveals individual cores, hardware counters and device information.
- **Tasks** opens directly with a right-click on the wave. Click an app to select it, click its arrow to see its processes or double-click to switch to its window. Other work, including Linux kernel tasks, is grouped under **Background tasks**. Choose **Processes** for the flat list.
- **Insights** explains delays Linux has measured. For example, a video export can reach its own memory limit even when other apps have plenty of memory available. **See live tasks** shows what is running in that group now. **Busiest tasks** shows up to three processes each for processor, memory and disk activity. Select a row to find the process in Tasks. It might have exited since the reading.

**This computer** in Insights shows your hardware, operating system, last startup and display settings when available. In Overview, open a graphics card to see how many displays it drives and how much graphics memory is in use. A card without an active display can still be used by an app.

## What’s slowing me down?

The first line of **Overview** shows the most pressing condition Systems can see. Select a warning to inspect the affected resource. **Insights → System health** explains what to try and which readings are missing. **Technical details** adds measured wait time, group limits and the duration of the observation.

A busy processor can be doing useful work. A wait means tasks actually had to stop and let the processor, memory or storage catch up. The busiest app is one place to investigate. Systems never ends a task in response to a warning.

## Take a closer look

- Open **Storage** to see the capacity of your internal and USB drives and how much space is free on each mounted local filesystem. **Technical details** adds device names, mount points and activity.
- **Network** and **Storage** show combined speeds by default. Choose **Download** or **Upload** to isolate a direction, or **Read** or **Write** for your drives. Point at a spike or use the arrow keys to see both speeds at that time. Click to pin the reading. Press Esc to release it.
- In **Tasks → Apps**, select an app and choose **Show details → Measure memory share**. The task table counts memory mapped by each process, which can count shared data several times. The extra measurement divides that memory among the processes using it. Systems shows how many processes it could measure if any are missing.
- **Close app** asks the selected app's windows to close after you confirm. Save your work first. Closing a terminal may stop running commands. Apps with a tray icon can keep running. Systems only offers this action when it can verify the windows and their owners.
- If a window stays open and Systems can identify a single owner, **Show window process** takes you to it. **End task** requests that one process exit. If the same process is still running at the next check, **Force stop** becomes available. Each step requires confirmation. Unsaved work can be lost.
- On supported NVIDIA cards, **Graphics → Apps using this card** shows up to eight of your apps, ordered by graphics memory. The card total also includes other accounts. When activity readings are available, each percentage shows the busiest measured process within that app. A dash means the driver didn't provide that reading.

## Mount or unmount a drive

On **Storage**, check the line below each drive for its temperature and any warnings. Open **Details** on a drive for its last SMART report, power-on time, error counts and the manufacturer’s estimate of how much SSD endurance you’ve used. The available fields depend on the drive. A missing or old report can’t tell you the current condition of the drive.

### Connect a data volume

In **Overview → Storage**, choose **Mount** beside a data volume to make its files available. Check the drive and partition in the confirmation. Your desktop may ask for permission. After the operation, Systems checks available space again.

To disconnect a volume, close its files first, choose **Unmount** and confirm. If the volume is busy, close the apps using it and try again. Unmounting affects only the selected filesystem. Check other volumes on the drive before unplugging it.

Systems offers these controls for supported data volumes it can identify safely. System, startup and home volumes stay protected. Use your file manager to unlock encrypted drives. Systems never asks for your password or forces a busy volume to unmount.

## Which app was busiest?

Open **Processor**, **Memory** or **Storage** and turn on **Track apps**. After a few readings, hover over a spike or use the arrow keys to see which of your apps had the highest measured usage then. This can give you a lead when something slows down. Background tasks and apps Systems can’t identify are excluded.

Tracking starts when you turn it on and stops when you leave these graphs. Previous readings stay in memory for up to five minutes, until you resume after pausing or close the panel. You can’t act on a past reading. Use the Tasks button for the current list.

### What starts on its own?

Open **Tasks → Startup** to see apps and services configured to start when you sign in. Search by name or source. The list is read-only. An entry can be configured without actually running, and some startup scripts can’t be interpreted safely.

**Tasks → Services** ranks background services by processor use. Each row adds together the visible processes in that service. Select a service to inspect its busiest process. In **Processes**, choose a parent or child to follow the relationship. **Only my tasks** and group filters still apply when you follow a link.

### Which apps are using the network?

Open **Network** and turn on **Live app speeds**. Download and upload rates appear separately. Leaving Network turns the check off. App names and speeds stay out of saved history.

Systems can measure ongoing TCP transfers for your account, including transfers within your local network. Video calls, some browser traffic and brief downloads can be missing. This is why the app speeds may add up to less than the total shown on Network.

## Resource history

Open **Processor**, **Memory** or **Graphics** and choose **1h**, **24h**, **7d** or **30d**. Turn on **Save resource history** to start collecting usage and available temperatures for all three. Everything stays on this computer. A visible window takes frequent readings. A hidden window or the bar with its panel closed takes a brief reading about every five minutes.

Point at a bar to compare average use with the highest reading. Gaps mean no readings were taken. Choose **Live** to return. You can stop saving or choose **Clear… → Clear and stop** to erase these readings without touching your network totals. [How resource history works](docs/engineering.md#resource-history)

## Network history

The **Network** row shows the current combined speed and how much you’ve downloaded this session. Open it to see uploads and downloads for this session, today, this month and everything measured since tracking began. **Days** and **Months** show recorded periods only. The separate network counters can include earlier transfers, but the adapters don’t record the dates of those transfers.

Systems keeps the last 90 recorded days, 24 recorded months and a running total locally. Pausing freezes the display. Systems still checks transfer counts about every five minutes and around midnight while paused or when the bar panel is closed. Systems saves byte counts and timing information, never web addresses or file names. Read [how tracking works](docs/engineering.md#network-history) for the storage location and gaps in coverage.

Turn off **Save history** to freeze saved totals. You can still browse previous days and months, check live speeds and see this login’s counter. Turn it back on to count from the next available reading. The choice survives a restart.

If two readings span midnight, Systems counts the transfer once overall and in the month when both readings fall in that month. It leaves those bytes out of individual days. In **Days** or **Months**, point at a date marked with an asterisk or focus it with **Tab** to see the exact amounts. **Partial** means readings may be missing or an older record lacks enough detail to tell why.

The window and bar panel share one history. If **Save history** is unavailable in one view, use the other. When you pause, hide or close the view that saves readings, the active one takes over. After you resume, the controls wait for the first fresh reading. With just the desktop app installed, tracking requires an open window.

Memory and graphics memory use binary units such as GiB. Storage and transfers use decimal units such as GB and MB/s. Network totals include local transfers and start at the time shown. A missing reading is marked unavailable.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| Ctrl+1 | Return to the overview |
| Ctrl+2 | Open tasks |
| Ctrl+3 | Open Insights |
| Ctrl+F | Search tasks |
| Ctrl+O | Open or focus the desktop window from the bar panel |
| ↑ and ↓ | Select tasks across pages |
| Page Up and Page Down | Move through tasks one screen at a time |
| ← and → | Explore a graph or navigate between an app and its processes |
| Home and End | Select the first or last task on the current page, or the oldest or latest reading on a graph |
| Space | Expand or collapse the selected group |
| Ctrl+P | Pause or resume readings |
| Ctrl+, | Show or hide options |
| Esc | Unpin a reading, cancel a confirmation, clear a search, go back or close the panel |
| Ctrl+Q | Quit the standalone window |

In **Tasks**, click a column heading to see the top results. Your previous selection stays in the details area. Pick a row to follow it as readings change. Scrolling away or sorting again stops the list from following it.

Press **Ctrl+F** to search. **Enter** or **↓** selects the first match immediately. **Esc** clears the search. If you’ve scrolled past the selected task, **↓** starts at the first fully visible row and **↑** starts at the last. Enter selects a visible row before it can switch windows.

Use the menu to sample every 1, 2 or 5 seconds and show 30 seconds, 1 minute or 5 minutes of history. Live graphs and refresh settings last for the open session. Resuming starts a fresh graph. Switching into or out of Tasks or Insights also resumes sampling.

When your computer wakes, a gap in the graph marks the time it was asleep. Speeds need two fresh readings. If you had a confirmation open, review the current task or drive before trying again. Systems keeps counting transfers it can verify, including those that span the gap.

When the desktop stops drawing a hidden window, Systems suspends live scans. After a minute away it frees the sampler’s memory. Short history checks continue. Returning starts fresh readings and leaves a gap in the graph for the time away. A window you can still see on another monitor keeps updating. If you pressed **Pause**, the frozen view stays available across workspace changes.

## Development

Systems uses Quickshell, QML and a Python 3 standard library helper. See [how the readings work](docs/engineering.md), [local checks](docs/engineering.md#local-checks) and [performance measurements](docs/performance.md). Running straight from a checkout can leave older screens in the shell’s cache. The plugin ID is `starbay.systems`. The source entry point is [Systems.qml](Systems.qml).

## License

[MIT](LICENSE)
