# A tour of Systems

These screenshots use invented readings in the real Systems interface. Your theme, hardware and available measurements will vary. [Install Systems for Deck](../INSTALL.md) to try it on Omarchy.

## Why does my computer feel slow?

Click the wave in the bar or open **Systems** from Hatchway. In this example, the processor is 43% busy, yet some tasks have had to wait. The overall percentage can hide work competing for time on a few cores. Choose **Tasks by processor use** to see what’s active.

![Overview with a processor wait and an action to investigate it](screenshots/overview.png)

Press **Ctrl+3** for **Insights**. Select a busy process to inspect it in Tasks. A process that’s doing a lot of work is a clue. Check what it’s doing before deciding to close it.

![Insights showing a measured wait, the busiest tasks and the computer’s hardware](screenshots/insights.png)

## Was the processor busy overnight?

Select **Processor → 24h**. The solid bars show the average for each 15-minute interval. The marks above them show the peaks. The overnight gap here means Systems has no readings for those hours. Choose **Temperature** to check whether the processor also got hot.

Turn on **Save resource history** to start collecting readings on your computer. This option is off by default. A closed panel samples less often and may miss brief spikes.

![A 24-hour processor chart with two periods of activity separated by a gap](screenshots/history.png)

## Which app is downloading?

Open **Network** to check the session, day and month totals. Turn on **Live app speeds** for a breakdown of your apps. Here the browser is downloading fastest, while File sync is doing most of the uploading.

App speeds stay out of saved history. They cover TCP connections seen in successive readings. Brief transfers, UDP and QUIC can be missing, so the speeds may add up to less than the total shown for your computer.

![Network showing recorded traffic totals and three apps with live speeds](screenshots/network.png)

## Where can I save a large file?

Select **Storage**. Here even a 500 GB project would fit on Studio Archive. The system drive has only 420 GB available. Mount a supported data volume to see its free space. Check the drive and volume name before confirming.

Open **Details** for a drive’s last available health report. In this example the SSD has used an estimated 8% of its rated endurance. That figure measures wear. It cannot predict a failure date.

![Storage with free space on two disks, an SSD health report and a portable drive that can be mounted](screenshots/storage.png)

## Why are there several processes for one app?

Press **Ctrl+2** for **Tasks**. Expand an app to see its individual processes. In this example Video Editor has a renderer and an audio process. Their processor readings are already included in the app total. Choose **Processes** and select a process to see what started it and what it launched.

Leave the renderer selected while you export a video. After a few readings, select its **CPU** peak to see how much memory it used and how fast it was reading and writing at that moment.

![Video Editor expanded with two indented child processes under a single app total](screenshots/apps.png)

## What’s running in the background?

Choose **Services**. Find a service by name or by its systemd unit. Use **Only my tasks** to restrict the list to your account.

To investigate a memory spike, press **Ctrl+P** to pause, choose **Memory** and open a service with a high reading. Systems takes you to the process using the most memory in that service at the time you paused. Press **Esc** to return to your search. Try **Disk activity** to find the process doing the most reading and writing. Press **Ctrl+P** again to resume.

![Services ranked by processor use with process counts, memory and disk activity](screenshots/services.png)

## What starts when I sign in?

Open **Startup** and search for an app. The source column tells you where to look for its startup setting. This list is read-only. A configured item can exit right away or fail to start.

![Startup items and their sources in desktop settings, Omarchy and user services](screenshots/startup.png)

[Return to the guide](../README.md) · [Keyboard shortcuts](../README.md#keyboard-shortcuts)
