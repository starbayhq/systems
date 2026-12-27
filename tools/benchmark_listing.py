"""Measure task listing work on one synthetic snapshot, without procfs or a GUI.

Run with /usr/bin/python3 -IBS tools/benchmark_listing.py. Refresh drops the
listing and installs the same raw sample again. Other cases traverse two or
six requests within a sample. Report median per-request time across runs.
Python allocation peaks cover a full run, measured separately from timings.
Fixture setup and serialization are excluded.
"""

import argparse
import gc
import json
from pathlib import Path
import statistics
import sys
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
    return processes, windows


def cases(count, windows):
    for mode in ("apps", "processes"):
        base = dict(mode=mode, windows=windows, limit=50, frozen=True)
        yield mode + "-refresh", base, base
        search = dict(base, search="worker-93")
        yield mode + "-search-refresh", search, search
        yield mode + "-sort", dict(base, sort="name"), dict(base, sort="memory")
        yield mode + "-search", dict(base, search="worker-9"), search
        if mode == "apps":
            expanded = dict(base, expanded="app:1000:org.example.tool0")
            yield "expand", base, expanded
            yield ("collapsed-selection", dict(base, selected=f"{count + 99}:{count}"),
                   dict(base, selected=f"{count + 98}:{count - 1}"))
            base = expanded
        else:
            yield ("visible-selection", dict(base, sort="pid", selected="100:1"),
                   dict(base, sort="pid", selected="101:2"))
        yield mode + "-page", base, dict(base, offset=count // 8)
        if mode == "processes":
            # Traverse more than the two rendered pages retained for back
            # and forward navigation. Include the cost of rebuilding rows.
            yield (mode + "-traverse", *(dict(base, offset=i * base["limit"]) for i in range(6)))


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", type=int, default=5000)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if not 1000 <= args.processes <= 20000 or not 1 <= args.samples <= 20:
        parser.error("Choose 1000–20000 processes and 1–20 samples")
    processes, windows = snapshot(args.processes)
    with patch.object(workloads, "_user", lambda uid: f"user{uid}"):
        for case in cases(args.processes, windows):
            print(json.dumps(measure(processes, *case, samples=args.samples)), flush=True)


if __name__ == "__main__":
    main()
