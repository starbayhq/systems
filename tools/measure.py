"""Measure a single monitor session using live local readings.

Wall time covers request write through reply line, including the helper's JSON
work and pipe transfers. It excludes the caller's JSON work and sample gaps.
CPU is the helper's process clock over each series, including any work in gaps.
Each case gets one unmeasured warmup. P95 uses nearest rank. Bytes are mean
reply sizes with newline. RSS is sampled after each case, not peak memory.
The first Tasks warmup seeds up to 96 synthetic windows from the largest
resident processes. Apps reuses these synthetic windows. Apps selection cycles
through visible keys from the final Apps snapshot, checking the inspector reply.
With --track-apps, cpu_apps measures attribution on the processor detail page
using the same windows. Its last_matches counts resources with an attributed app.
No compositor window data, QML rendering, graphs or user actions are measured.
"""

import argparse
import ctypes
import itertools
import json
import math
from pathlib import Path
import statistics
import subprocess
import time


def request(helper, seq, case, windows, selection):
    cached = case in ("view", "apps_select")
    message = dict(seq=seq, op="view" if cached else "tick")
    if case == "insights":
        message["insights"] = True
    elif case == "cpu_apps":
        message.update(detail="cpu", trackApps=True, windows=windows)
    elif case == "tasks":
        message["query"] = (dict(mode="processes", sort="cpu", limit=50) if windows else
                            dict(mode="processes", sort="memory", limit=96))
    elif case == "view":
        search, sort = ("a", "memory") if seq % 2 else ("e", "name")
        message["query"] = dict(mode="processes", search=search, sort=sort, limit=50)
    elif case in ("apps", "apps_select"):
        message["query"] = dict(mode="apps", sort="cpu", limit=50, windows=windows)
        if cached:
            message["query"]["selected"] = next(selection)

    packet = (json.dumps(message) + "\n").encode()
    start = time.perf_counter_ns()
    helper.stdin.write(packet)
    helper.stdin.flush()
    line = helper.stdout.readline()
    elapsed = (time.perf_counter_ns() - start) / 1e6
    try:
        reply = json.loads(line)
        if (reply["seq"] != seq or ("meters" in reply) != (not cached)
                or ("jobs" in reply) != ("query" in message)
                or isinstance(reply.get("insights"), dict) != (case == "insights")):
            raise ValueError
        if case == "cpu_apps":
            if not isinstance(reply.get("apps"), dict):
                raise ValueError
            return (elapsed, len(line), len(reply["apps"])), []
        jobs = reply.get("jobs", {})
        if case == "apps_select":
            detail = jobs["detail"]
            if not detail["visible"] or detail["key"] != message["query"]["selected"]:
                raise ValueError
        return (elapsed, len(line), jobs.get("count")), jobs.get("rows", [])
    except (ValueError, KeyError, TypeError):
        raise SystemExit(f"Invalid {case} reply") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=12)
    parser.add_argument("--gap", type=float, default=0.05, help="seconds between requests")
    parser.add_argument("--track-apps", action="store_true",
                        help="also measure app attribution on the processor detail page")
    args = parser.parse_args()
    if args.samples <= 0 or not 0 <= args.gap < math.inf:
        parser.error("Expected a positive sample count and a nonnegative gap")

    monitor = Path(__file__).resolve().parents[1] / "monitor.py"
    seq = itertools.count(1)
    with subprocess.Popen(["/usr/bin/python3", "-IBS", monitor], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as helper:
        # POSIX process CPU clock counts every helper thread at finer resolution
        # than /proc/PID/stat, important for short overview requests.
        clock = ctypes.c_int()
        if ctypes.CDLL(None).clock_getcpuclockid(helper.pid, ctypes.byref(clock)):
            raise SystemExit("Cannot read sampler CPU clock")
        windows, selection = [], None
        cases = ("overview", "insights", "tasks", "view", "apps", "apps_select")
        if args.track_apps:
            cases += ("cpu_apps",)
        for case in cases:
            _, rows = request(helper, next(seq), case, windows, selection)
            if case == "tasks":
                # Only the warmup uses a larger page. Discard real names and titles.
                windows = [dict(pid=row["pid"], app=f"org.example.App{i % 24}",
                                workspace=str(i % 8 + 1), title=f"Example document {i}")
                           for i, row in enumerate(rows[:96]) if row.get("pid")]
                if not windows:
                    raise SystemExit("No processes available to seed synthetic windows")
            results = []
            start = time.clock_gettime_ns(clock.value)
            for _ in range(args.samples):
                time.sleep(args.gap)
                sample, rows = request(helper, next(seq), case, windows, selection)
                results.append(sample)
            cpu = (time.clock_gettime_ns(clock.value) - start) / 1e6
            if case == "apps":
                if not rows:
                    raise SystemExit("No visible rows for Apps selection")
                selection = itertools.cycle([row["key"] for row in rows])
            wall, sizes, matches = zip(*results)
            status = Path(f"/proc/{helper.pid}/status").read_text()
            rss = next((int(row.split()[1]) for row in status.splitlines() if row.startswith("VmRSS:")), None)
            print(json.dumps(dict(case=case, samples=args.samples, gap_s=args.gap,
                                  median_ms=round(statistics.median(wall), 3),
                                  p95_ms=round(sorted(wall)[math.ceil(.95 * args.samples) - 1], 3),
                                  cpu_ms_per_sample=round(cpu / args.samples, 3),
                                  reply_bytes=round(statistics.mean(sizes)), rss_kib=rss,
                                  synthetic_windows=len(windows) if case in ("apps", "apps_select", "cpu_apps") else 0,
                                  last_matches=matches[-1])), flush=True)


if __name__ == "__main__":
    main()
