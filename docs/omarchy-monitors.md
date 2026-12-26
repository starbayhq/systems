# What Systems can learn from other Omarchy monitors

Reviewed 26 December 2026 for Systems 0.0.5. This survey used public project documentation and repository licenses. We did not run or benchmark the other monitors. The project links open their current documentation. License links point to the revisions reviewed.

## What was running when the graph spiked?

[Montop](https://github.com/carroarmato0/montop#readme) shows historical app activity. [Omasense](https://github.com/Davedes83/OmaControl#readme) lets people inspect an interval.

Systems 0.0.5 takes a smaller first step. Turn on **Track apps** on a processor, memory or storage graph. Each new reading can name the busiest identifiable app for that resource. Hover, click or use the arrow keys to inspect a reading. The app using the most resources may be doing exactly what you asked it to do. A delay requires separate evidence.

App measurements remain in the open panel. Older samples stay unlabeled if no app was measured. Keep historical data read-only so a past reading cannot accidentally stop a current process.

## What to try next

| Priority | User question | Useful precedent | First experiment |
| --- | --- | --- | --- |
| 1 | How much memory does my browser really use? | [RamDog](https://github.com/LucasOl1337/RamDog#readme) and [Quadrant’s memory notes](https://github.com/BVisagie/omarchy-quadrant/blob/c49be532715a/docs/METRICS.md) | Try proportional set size for a selected app. Divide shared memory among the processes using it. Label incomplete results and measure the cost before expanding to every app. |
| 2 | Can I close the app without losing work? | [RamDog](https://github.com/LucasOl1337/RamDog#readme) and [OmaStats](https://github.com/crmne/omastats#readme) | Identify the windows that would close and request a normal quit. Let the app ask about unsaved work. A slow response must never trigger automatic force quit. |
| 3 | Which graphics card is this app using? | [OmaTask](https://github.com/FabianJ-L/omatask#readme) | Show per-app readings only where the driver identifies the device and the workload. Test with two cards and verify that an idle card stays asleep. |
| 4 | What used my connection? | [Network Throughput](https://github.com/egoist/omarchy-network-throughput#readme) | Start with measurable TCP transfers while Network is open. Keep a separate remainder for traffic that cannot be assigned to an app. Preserve adapter totals. |
| 5 | Is this device healthy? | [System Health](https://github.com/DevInBlack001/omarchy-system-health#readme) and [Argus](https://github.com/diegopluna/omarchy-argus#readme) | Check for drive warnings through UDisks2 where available. Show battery wear and cycle counts only on hardware that reports them. Missing readings cannot establish that a drive or battery is healthy. |

## Other references

- [Omatop](https://github.com/ryanyogan/omarchy-omatop#readme) puts measured resource pressure in context. Keep the bar monochrome and use the panel to explain observed waits.
- [Taskline](https://github.com/Foxems/omarchy-taskline#readme) is a reference for persistent preferences. If added, remember graph length and refresh interval without persisting searches, selections or app activity.
- [X-Ray](https://github.com/RandaZraik/omarchy-xray#readme), [Nexthop](https://github.com/x3me/omarchy-nexthop#readme) and [Task Manager](https://github.com/avillagran/omarchy-task-manager#readme) cover deeper diagnostics and automation. Continuous network probes, automatic freezing and memory reclamation are outside this release.

## Source boundaries

The 14 projects above had MIT license text at the repository level when reviewed. That check does not establish the origin of every file, dependency or asset. Systems implements the ideas independently. No third-party source, icons or screenshots were imported. Follow the [reuse policy](engineering.md#reuse) for any proposed code contribution.

| Repository | License at review |
| --- | --- |
| montop | [MIT · `6dbcaee18a08`](https://github.com/carroarmato0/montop/blob/6dbcaee18a08/LICENSE) |
| OmaControl | [MIT · `d4f9e09ec35e`](https://github.com/Davedes83/OmaControl/blob/d4f9e09ec35e/LICENSE) |
| omarchy-argus | [MIT · `62fa292c75f4`](https://github.com/diegopluna/omarchy-argus/blob/62fa292c75f4/LICENSE) |
| omarchy-network-throughput | [MIT · `01bb389eb375`](https://github.com/egoist/omarchy-network-throughput/blob/01bb389eb375/LICENSE) |
| omarchy-nexthop | [MIT · `db96e8fb04e2`](https://github.com/x3me/omarchy-nexthop/blob/db96e8fb04e2/LICENSE) |
| omarchy-omatop | [MIT · `d8c4bae56290`](https://github.com/ryanyogan/omarchy-omatop/blob/d8c4bae56290/LICENSE) |
| omarchy-quadrant | [MIT · `c49be532715a`](https://github.com/BVisagie/omarchy-quadrant/blob/c49be532715a/LICENSE) |
| omarchy-system-health | [MIT · `6c5d18578656`](https://github.com/DevInBlack001/omarchy-system-health/blob/6c5d18578656/LICENSE) |
| omarchy-task-manager | [MIT · `faa8839ef1f9`](https://github.com/avillagran/omarchy-task-manager/blob/faa8839ef1f9/LICENSE) |
| omarchy-taskline | [MIT · `d6d3507d3f04`](https://github.com/Foxems/omarchy-taskline/blob/d6d3507d3f04/LICENSE) |
| omarchy-xray | [MIT · `8b15c777a9a3`](https://github.com/RandaZraik/omarchy-xray/blob/8b15c777a9a3/LICENSE) |
| omastats | [MIT · `d1963745d330`](https://github.com/crmne/omastats/blob/d1963745d330/LICENSE) |
| omatask | [MIT · `610a75517ba9`](https://github.com/FabianJ-L/omatask/blob/610a75517ba9/LICENSE) |
| RamDog | [MIT · `14f52604b001`](https://github.com/LucasOl1337/RamDog/blob/14f52604b001/LICENSE) |

Projects with other licenses or unverified terms fall outside Systems’ MIT-only reuse policy. Examples include [btop](https://github.com/aristocratos/btop/blob/HEAD/LICENSE), [Resources](https://github.com/nokyan/resources/blob/HEAD/LICENSE), [nvtop](https://github.com/Syllo/nvtop/blob/HEAD/COPYING) and [pixeltop](https://github.com/bjarneo/pixeltop), where the survey found no license file.
