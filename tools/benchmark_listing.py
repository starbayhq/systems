"""Measure task listing work on one synthetic snapshot.

By default this runs without a display or procfs. Refresh drops the
listing and installs the same raw sample again. Other cases traverse several
requests within a sample. Report median per-request time across runs.
Python allocation peaks cover a full run, measured separately from timings.
Fixture setup and serialization are excluded. The helper receives up to
96 distinct process and app ID pairs, with one window per pair.

Under Deck's run-gui.py, --frames measures a click or the last keystroke
through the first matching Qt frame on a paused list. Use --stress for
changing leaders and an 80 ms stall on each refresh. At 90 ms per key,
a scan is scheduled during the final typing delay. The in_flight cases
wait for a periodic scan to start before two Next clicks, the final key,
a sort, expansion or collapse. Negative scan_ms means the scan started
before the input. The track and detach cases move a selected leader across
pages and check the effect of scrolling away during the return scan.
Use --navigation to filter a paused CPU ranking, select the first result,
move between tasks and list ends, then follow a task after reordering.
Use --service-stress for sort, inspect, return and filtering with a new
leader per service on each scan, alternating wide and narrow windows.
Frame timings include the helper pipe, input delay and drawing, excluding
compositor presentation.
"""

import argparse
import gc
import json
from pathlib import Path
import shutil
import statistics
import sys
import tempfile
import time
import tracemalloc
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import workloads


def snapshot(count):
    processes, windows = {}, []
    large = count // 40 * 10
    for i in range(count):
        pid = i + 100
        # One large app, many smaller apps and a mix of background tasks.
        leader = 0 if i < large else i - i % 10 if i < count // 2 else None
        parent, group = 1, "/system.slice"
        if leader is not None:
            group = f"/app.slice/app-tool{leader}.scope"
            if i == leader:
                windows.append(dict(pid=pid, app=f"org.example.Tool{leader}", title=f"File {i}", workspace="2"))
            else:
                parent = leader + 100
        uid = 1001 if leader is None and i % 2 else 1000
        processes[pid] = workloads._Process(
            pid, i + 1, parent, uid, f"worker-{i % 97}".encode(), "S", 3, i * 173 % 127 * 4096,
            0, 0, group, uid == 1000, cpu=0.0 if i % 7 else i % 13 / 10,
            io=None if i % 11 else i * 1024)
    # Session supplies at most 96 distinct PID and app ID pairs. The
    # remaining synthetic apps still have launch scopes, like a live list.
    return processes, windows[:96]


def cases(count, windows):
    for mode in ("apps", "processes"):
        base = dict(mode=mode, windows=windows, limit=50, frozen=True)
        yield mode + "-refresh", base, base
        search = dict(base, search="worker-93")
        yield mode + "-search-refresh", search, search
        yield mode + "-sort", dict(base, sort="name"), dict(base, sort="memory")
        yield mode + "-search", dict(base, search="worker-9"), search
        # Include the broad first match and clearing the filter. These can
        # both visit all tasks even when the final search is very selective.
        yield (mode + "-type-clear", base, dict(base, search="worker"),
               dict(base, search="worker-9"), search)
        yield mode + "-sort-matches", dict(search, sort="name"), dict(search, sort="memory")
        if mode == "apps":
            expanded = dict(base, expanded="app:1000:org.example.tool0")
            yield "expand", base, expanded
            yield "expand-search", dict(base, search="worker"), dict(expanded, search="worker")
            yield ("collapsed-selection", dict(base, selected=f"{count + 99}:{count}"),
                   dict(base, selected=f"{count + 98}:{count - 1}"))
            base = expanded
        else:
            yield ("visible-selection", dict(base, sort="pid", selected="100:1"),
                   dict(base, sort="pid", selected="101:2"))
            # Move beyond the two cached relation reports on every pass.
            yield ("selection-walk", *(dict(base, sort="pid", selected=f"{100 + i}:{i + 1}")
                                       for i in range(1, 13)))
        yield mode + "-page", base, dict(base, offset=count // 8)
        if mode == "processes":
            # Traverse more than the two rendered pages retained for back
            # and forward navigation. Include the cost of rebuilding rows.
            yield (mode + "-traverse", *(dict(base, offset=i * base["limit"]) for i in range(6)))


def service_cases(processes):
    # After timing the app and process cases, group the background half of
    # the same snapshot into services with twenty tasks apiece.
    for i, task in enumerate(processes.values()):
        if i >= len(processes) // 2:
            task.cgroup = f"/system.slice/worker-{i // 20}.service"
    base = dict(mode="services", frozen=True)
    yield "services-refresh", base, base
    yield "services-search", dict(base, search="worker"), dict(base, search="worker 3")
    yield "services-reverse", base, dict(base, serviceAsc=True)
    yield ("services-sort", *(dict(base, serviceSort=field) for field in ("cpu", "memory", "io", "name")))


def measure(processes, case, *queries, samples):
    tasks = workloads.Workloads()
    refresh = case.endswith("-refresh")

    def request(query):
        if refresh or not tasks._processes:
            tasks.clear()
            tasks._processes = processes
        tasks.view(query)

    def run():
        for query in queries:
            request(query)

    run()
    wall, cpu = [], []
    for _ in range(samples):
        start, clock = time.perf_counter_ns(), time.process_time_ns()
        run()
        cpu.append((time.process_time_ns() - clock) / len(queries))
        wall.append((time.perf_counter_ns() - start) / len(queries))

    tasks.clear()
    gc.collect()
    tracemalloc.start()
    try:
        run()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return dict(case=case, processes=len(processes), median_ms=round(statistics.median(wall) / 1e6, 3),
                cpu_ms=round(statistics.median(cpu) / 1e6, 3), peak_kib=round(peak / 1024))


def service_snapshot(rows):
    # Ten tasks per service. Leave an incomplete trailing group outside
    # the ranking so the last full service always leads on memory and I/O.
    for i, process in enumerate(rows.values()):
        if i < len(rows) // 10 * 10:
            process.cgroup = f"/system.slice/queue-{i // 10:04d}.service"
            process.cpu, process.memory, process.io = 0, 4096, 0


def rotate_leaders(rows, sample):
    # Separate the memory and I/O leaders. Leave one whole unit unmeasured.
    for group in range(len(rows) // 10):
        pid = 100 + group * 10
        for i in (0, 1):
            leads = i == sample % 2
            rows[pid + i].memory = (group + 1) * 4096 if leads else 4096
            rows[pid + i].cpu = 10 if group == 0 and leads else 0
            rows[pid + i + 2].io = group * 1024 if leads else 0
    for pid in range(110, 120):
        rows[pid].io = None


def frames(count, rounds, stress=False, services=False, navigation=False):
    from tools.benchmark_panel import capture, private_runtime, stage

    with tempfile.TemporaryDirectory(dir=private_runtime()) as directory:
        folder = Path(directory)
        stage(folder)
        engine = folder / "plugin/engine"
        # Reuse the same synthetic sample in the disposable helper. The
        # installed package and the user's task list are never involved.
        shutil.copyfile(__file__, engine / "benchmark_listing.py")
        with (engine / "__init__.py").open("a") as stream:
            stream.write("""
import time
from .benchmark_listing import snapshot, service_snapshot, rotate_leaders
rows, _ = snapshot(int(os.environ["SYSTEMS_BENCH_TASKS"]))
services = os.environ["SYSTEMS_BENCH_SERVICES"] == "1"
if services:
    service_snapshot(rows)
def fixed_sample(self, now, group_uid=None):
    if os.environ["SYSTEMS_BENCH_STRESS"] == "1":
        time.sleep(.08)
        self.samples = getattr(self, "samples", 0) + 1
    if services:
        rotate_leaders(rows, self.samples)
    elif os.environ["SYSTEMS_BENCH_STRESS"] == "1":
        # The first search result also belongs to the large app. Give both
        # its process row and the collapsed total a distinct value each scan.
        rows[193].threads = 3 + self.samples
        for i in (0, 1):
            rows[100 + i].cpu = 10 if i == self.samples % 2 else 0
            rows[100 + i].memory = 1 << 30 if i == self.samples % 2 else 0
    self.clear()
    self._processes = rows
    self._now, self._uptime = now, 90000
workloads.Workloads._sample = fixed_sample
workloads.task_listing.user_name = lambda uid: f"user{uid}"
def reject_signal(*args):
    raise AssertionError("Unexpected process action in the frame benchmark")
workloads.Workloads.signal = reject_signal
# Chart history can coalesce nearby samples. Tag each returned page with
# the actual scan that supplied its rows, including subsequent views.
view = workloads.Workloads.view
def tagged_view(self, query):
    return dict(view(self, query), sample=getattr(self, "samples", 0))
workloads.Workloads.view = tagged_view
""")
        samples = capture(folder, "Service" if services else "Task", timeout=10 + (14 if stress else 10) * rounds,
                          SYSTEMS_BENCH_TASKS=str(count), SYSTEMS_BENCH_ROUNDS=str(rounds),
                          SYSTEMS_BENCH_NAV=str(int(navigation)),
                          SYSTEMS_BENCH_STRESS=str(int(stress or services)), SYSTEMS_BENCH_SERVICES=str(int(services)))
        per_round = 15 if services else 13 if navigation else 28 if stress else 18
        if len(samples) != per_round * rounds:
            raise SystemExit(f"Expected {per_round * rounds} task frames, received {len(samples)}.")
        return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", type=int, default=5000)
    parser.add_argument("--samples", type=int, default=5)
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--frames", action="store_true", help="Measure paused tasks on a private display")
    display.add_argument("--navigation", action="store_true", help="Filter and navigate a paused CPU ranking")
    display.add_argument("--stress", action="store_true", help="Measure refreshing tasks on a private display")
    display.add_argument("--service-stress", action="store_true", help="Exercise Services on a private display")
    args = parser.parse_args()
    if not 1000 <= args.processes <= 20000 or not 1 <= args.samples <= 20:
        parser.error("Choose 1000–20000 processes and 1–20 samples")
    if args.frames or args.stress or args.service_stress or args.navigation:
        for sample in frames(args.processes, args.samples, args.stress, args.service_stress, args.navigation):
            print(json.dumps(dict(processes=args.processes, **sample)))
        return
    processes, windows = snapshot(args.processes)
    with patch.object(workloads.task_listing, "user_name", lambda uid: f"user{uid}"):
        for case in cases(args.processes, windows):
            print(json.dumps(measure(processes, *case, samples=args.samples)), flush=True)
    for case in service_cases(processes):
        print(json.dumps(measure(processes, *case, samples=args.samples)), flush=True)


if __name__ == "__main__":
    main()
