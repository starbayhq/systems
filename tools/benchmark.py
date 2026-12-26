"""Compare steady-state costs for separate live monitor processes on Linux.

Systems uses its normal --bar helper protocol (Overview, then Tasks in the
Processes view with 50 rows). No QML, compositor or window list is involved.
top and btop format their normal interactive views on a private 132 x 57
pseudo-terminal, with no terminal emulator. btop's independent clock is hidden
so that a screen update corresponds to its monitoring refresh.

Each case gets fresh private state and two unmeasured refreshes. The harness
discards output as it arrives. It measures the child process CPU clock across
complete refresh intervals, including all threads and work between frames.
100% CPU means one logical CPU. Memory is median post-refresh VmRSS from
/proc/PID/status in MiB for every case. Proportional set size (PSS) is
additional context when smaps_rollup is readable. CPU ms per refresh is
mean processor time spent per update. It does not measure UI response time.
"""

import argparse
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import select
import signal
import statistics
import subprocess
import tempfile
import termios
import time
from typing import NamedTuple


MONITOR = Path(__file__).resolve().parents[1] / "monitor.py"
CASES = ("systems-overview", "systems-processes", "top", "btop")
WARMUPS = 2


def environment(home):
    env = dict(HOME=str(home), PATH="/usr/bin", LC_ALL="C.UTF-8", TERM="xterm-256color",
               XDG_SESSION_ID="benchmark")
    for key in ("XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                "XDG_CACHE_HOME", "TMPDIR"):
        directory = home / key
        directory.mkdir(mode=0o700)
        env[key] = str(directory)
    return env


def command(case, interval_ms, home):
    if case == "top":
        return ["/usr/bin/top", "-d", str(interval_ms / 1000)]
    if case == "btop":
        config = home / "btop.conf"
        config.write_text('clock_format = ""\n')
        return ["/usr/bin/btop", "-c", str(config), "-u", str(interval_ms)]
    return ["/usr/bin/python3", "-IBS", str(MONITOR), "--bar"]


def packet(case, seq):
    message = dict(seq=seq, op="tick", detail="")
    if case == "systems-processes":
        message["query"] = dict(mode="processes", sort="cpu", limit=50)
    return (json.dumps(message) + "\n").encode()


@contextmanager
def monitor(case, interval_ms):
    cache = Path.home() / ".cache"
    with tempfile.TemporaryDirectory(dir=cache if cache.is_dir() else None) as directory:
        home = Path(directory)
        params = dict(cwd=home, env=environment(home), stderr=subprocess.DEVNULL,
                      start_new_session=True, bufsize=0)
        argv = command(case, interval_ms, home)
        master = slave = child = None
        try:
            if case.startswith("systems-"):
                child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **params)
                output = child.stdout.fileno()
            else:
                master, slave = os.openpty()
                termios.tcsetwinsize(slave, (57, 132))
                child = subprocess.Popen(argv, stdin=slave, stdout=slave, **params)
                os.close(slave)
                slave = None
                output = master
            yield child, output
        finally:
            if child:
                if child.stdin:
                    child.stdin.close()
                    child.stdout.close()
                else:
                    child.terminate()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=1)
            for fd in (master, slave):
                if fd is not None:
                    os.close(fd)


def drain(fd, seq, timeout):
    # No process lists or terminal captures. The helper delimits replies with
    # a newline. A CLI update is a burst of screen writes followed by 40 ms of
    # quiet. Ignore the short escape sequence that switches terminal modes.
    deadline = time.monotonic() + timeout
    count = 0
    while (remaining := deadline - time.monotonic()) > 0:
        screen = seq is None and count >= 256
        if not select.select([fd], [], [], min(.04, remaining) if screen else remaining)[0]:
            if screen:
                return
            break
        data = os.read(fd, 32768)
        if not data:
            raise RuntimeError("Monitor stopped before completing a refresh")
        if seq is not None:
            if not count and not data.startswith(b'{"seq":' + str(seq).encode() + b','):
                raise RuntimeError("Unexpected Systems response")
            if data.endswith(b"\n"):
                return
        count += len(data)
    raise RuntimeError("Refresh timed out")


class Sample(NamedTuple):
    wall: int
    cpu: int
    rss: int
    pss: int | None


def kib(path, label):
    with path.open() as stream:
        for line in stream:
            if line.startswith(label):
                return int(line.split()[1])
    raise RuntimeError("Memory reading missing")


def sample(clock, proc):
    wall, cpu = time.monotonic_ns(), time.clock_gettime_ns(clock)
    rss = kib(proc / "status", "VmRSS:")
    try:
        pss = kib(proc / "smaps_rollup", "Pss:")
    except (PermissionError, FileNotFoundError):
        pss = None
    return Sample(wall, cpu, rss, pss)


def summary(case, interval_ms, readings):
    intervals = [(b.wall - a.wall) / 1e6 for a, b in zip(readings, readings[1:])]
    # Refuse skipped updates or incidental UI writes instead of assuming that
    # each monitor honored the requested refresh rate.
    if not all(.75 * interval_ms <= elapsed <= 1.25 * interval_ms for elapsed in intervals):
        raise RuntimeError("Observed refresh cadence differs from the request")
    cpu_ns = readings[-1].cpu - readings[0].cpu
    wall_ns = readings[-1].wall - readings[0].wall
    pss = [r.pss for r in readings[1:]]
    return dict(case=case, refreshes=len(intervals), requested_ms=interval_ms,
                actual_ms=round(statistics.mean(intervals), 1),
                cpu_percent=round(100 * cpu_ns / wall_ns, 3),
                cpu_ms_per_refresh=round(cpu_ns / 1e6 / len(intervals), 3),
                rss_mib=round(statistics.median(r.rss for r in readings[1:]) / 1024, 2),
                pss_mib=None if None in pss else round(statistics.median(pss) / 1024, 2))


def measure(case, interval_ms, samples):
    with monitor(case, interval_ms) as (child, fd):
        clock = ctypes.c_int()
        if ctypes.CDLL(None).clock_getcpuclockid(child.pid, ctypes.byref(clock)):
            raise RuntimeError("Child CPU clock unavailable")
        proc = Path(f"/proc/{child.pid}")
        readings = []
        interval = interval_ms / 1000
        sent = None
        for seq in range(1, samples + WARMUPS + 1):
            if child.stdin:
                if sent is not None:
                    time.sleep(max(0, sent + interval - time.monotonic()))
                sent = time.monotonic()
                child.stdin.write(packet(case, seq))
            drain(fd, seq if child.stdin else None, 6 if seq == 1 else interval + 2)
            if seq >= WARMUPS:
                readings.append(sample(clock.value, proc))
        return summary(case, interval_ms, readings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=8, help="measured intervals per case (2–30)")
    parser.add_argument("--interval-ms", type=int, default=2000, choices=(500, 1000, 2000, 3000, 5000))
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    args = parser.parse_args()
    if not 2 <= args.samples <= 30 or len(args.cases) != len(set(args.cases)):
        parser.error("Choose 2–30 samples and specify each case at most once")

    def stop(*_):
        raise SystemExit(1)

    signal.signal(signal.SIGTERM, stop)
    for case in args.cases:
        try:
            result = measure(case, args.interval_ms, args.samples)
        except (OSError, RuntimeError, subprocess.TimeoutExpired, KeyError) as error:
            reason = str(error) if isinstance(error, RuntimeError) else type(error).__name__
            raise SystemExit(f"{case} unavailable: {reason}") from None
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
