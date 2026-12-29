"""Measure Linux process scans and verify coverage under controlled churn.

Run under Deck's resource limits. Only counts and timings are reported.
--workers N starts N disposable pipe readers per scan. Each batch spans two
scans, then exits on EOF. Worker setup and verification are outside timings.
--fd-limit changes only this command's soft limit.
"""

import argparse
from contextlib import contextmanager, ExitStack
import json
import math
import os
from pathlib import Path
import resource
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import workloads


class Probe(workloads.Workloads):
    def _scan(self, group_uid):
        start = time.process_time_ns()
        processes = super()._scan(group_uid)
        self.scan_ms = (time.process_time_ns() - start) / 1e6
        return processes


@contextmanager
def workers(count):
    with ExitStack() as children:
        reader, writer = os.pipe()
        try:
            batch = [children.enter_context(subprocess.Popen(
                ["/usr/bin/cat"], stdin=reader, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin"})) for _ in range(count)]
            # Compare with independent, uncached reads of just our workers.
            yield {p.pid: workloads._read_process(p.pid) for p in batch}
        finally:
            os.close(writer)
            os.close(reader)


def verify(probe, active, expired):
    for pid, old in expired.items():
        current = probe._processes.get(pid)
        if (current and current.key == old.key) or (pid in probe._readers and not current):
            raise SystemExit("An exited worker survived in the snapshot or reader cache.")
    for _, batch in active:
        for pid, ref in batch.items():
            item = probe._processes.get(pid)
            if not item or (item.key, item.uid, item.owned, item.cgroup) != (ref.key, ref.uid, ref.owned, ref.cgroup):
                raise SystemExit("Worker identity or group coverage differed from procfs.")
            if (item.disk is None) != (ref.disk is None) or (item.read_bytes is None) != (ref.disk is None):
                raise SystemExit("Worker disk coverage differed from procfs.")
            if batch is active[-1][1]:
                if item.cpu is not None or item.io is not None or item.io_rates is not None:
                    raise SystemExit("A new worker inherited a rate.")
            elif ref.disk is not None:
                if item.io is None or item.io_rates is None:
                    raise SystemExit("A surviving worker lost its disk baseline.")
                read, written = item.io_rates
                if min(read, written) < 0 or not math.isclose(read + written, item.io):
                    raise SystemExit("Worker disk speeds disagreed with their combined rate.")


def measure(mode, samples, interval_ms, count):
    initial = len(os.listdir("/proc/self/fd"))
    probe = Probe()
    active, scans, totals, tasks, cached = [], [], [], [], []
    with ExitStack() as stack:
        stack.callback(probe.clear)
        for index in range(samples + 1):
            due = time.monotonic() + interval_ms / 1000
            expired = {}
            if count:
                if len(active) == 2:
                    handles, expired = active.pop(0)
                    handles.close()
                handles = stack.enter_context(ExitStack())
                active.append((handles, handles.enter_context(workers(count))))

            now = time.monotonic()
            start = time.process_time_ns()
            if mode == "insights":
                probe.inspect(now)
            else:
                probe.poll(now, dict(mode=mode, limit=50, sort="cpu"))
            elapsed = (time.process_time_ns() - start) / 1e6
            verify(probe, active, expired)
            if index:  # Warm up the reader and rate baselines once.
                scans.append(probe.scan_ms)
                totals.append(elapsed)
                tasks.append(len(probe._processes))
                cached.append(len(probe._readers))
            if index < samples:
                time.sleep(max(0, due - time.monotonic()))
    if len(os.listdir("/proc/self/fd")) != initial:
        raise SystemExit("Descriptor count did not return to baseline.")
    return dict(mode=mode, samples=samples, interval_ms=interval_ms, workers_per_scan=count,
                fd_limit=resource.getrlimit(resource.RLIMIT_NOFILE)[0],
                processes=[min(tasks), max(tasks)], cached=[min(cached), max(cached)],
                scan_cpu_ms=round(statistics.median(scans), 3), total_cpu_ms=round(statistics.median(totals), 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("apps", "processes", "services", "insights"), default="processes")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--interval-ms", type=int, default=2000)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--fd-limit", type=int)
    args = parser.parse_args()
    if not 2 <= args.samples <= 60 or not 100 <= args.interval_ms <= 5000 or not 0 <= args.workers <= 32:
        parser.error("Choose 2–60 samples, 100–5000 ms and 0–32 workers.")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if args.fd_limit is not None:
        if args.fd_limit < 32 or (soft != resource.RLIM_INFINITY and args.fd_limit > soft):
            parser.error("Use at least 32 descriptors and stay within the current soft limit.")
        resource.setrlimit(resource.RLIMIT_NOFILE, (args.fd_limit, hard))
    try:
        print(json.dumps(measure(args.mode, args.samples, args.interval_ms, args.workers)))
    finally:
        if args.fd_limit is not None:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


if __name__ == "__main__":
    main()
