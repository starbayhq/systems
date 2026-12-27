"""Per-drive intervals from Linux /proc/diskstats, sampled in monotonic seconds."""

import os
from pathlib import Path


def _read(path):
    try:
        with open(path, errors="replace") as file:
            return file.read().strip()
    except OSError:
        return ""


def _physical(disk):
    # Recheck the live topology, even for a familiar name. Stacked devices
    # count the same transfers as their underlying disks.
    if not os.path.exists(disk + "/device") or os.path.exists(disk + "/partition"):
        return False
    try:
        return not os.listdir(disk + "/slaves")
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _interval(row, current, previous, seconds):
    if previous is None or seconds <= 0:
        return
    # Field 9 is a gauge. It can fall without a counter reset.
    delta = [a - b for a, b in zip(current, previous)]
    if any(change < 0 for i, change in enumerate(delta) if i != 8):
        return
    reads, _, sectors_in, read_ms, writes, _, sectors_out, write_ms, _, active, weighted = delta
    # Linux always counts 512-byte sectors, including on 4K drives.
    row["read"] = sectors_in * 512 / seconds
    row["write"] = sectors_out * 512 / seconds
    row["busy"] = min(100, 100 * active / (1000 * seconds))
    row["queue"] = weighted / (1000 * seconds)
    if reads + writes:
        row["latency"] = (read_ms + write_ms) / (reads + writes)


class Storage:
    def __init__(self, proc=Path("/proc"), sys=Path("/sys")):
        self._stats = proc / "diskstats"
        self._block = str(sys / "block") + "/"
        self._last = None
        self._previous = {}
        self.totals = {}

    def sample(self, now):
        seconds = now - self._last if self._last is not None else 0
        rows, snapshot = [], {}
        self.totals = {}
        self.resets = set()
        for line in _read(self._stats).splitlines():
            fields = line.split()
            if len(fields) < 3 or not fields[0].isdecimal() or not fields[1].isdecimal():
                continue
            major, minor, name, *stats = fields
            if "/" in name or name in (".", ".."):
                continue
            # eMMC boot and replay-protected regions are not separate drives.
            if name.startswith("mmcblk") and ("boot" in name or name.endswith("rpmb")):
                continue
            disk = self._block + name
            if not _physical(disk):
                continue
            key = major, minor, name, _read(disk + "/diskseq")
            row = dict(name=name, read=None, write=None, busy=None, latency=None, queue=None, pending=None)
            if len(stats) >= 11 and all(value.isdecimal() for value in stats[:11]):
                # A replacement can reuse both the name and device numbers.
                current = snapshot[key] = tuple(map(int, stats[:11]))
                self.totals[key] = current[2] * 512, current[6] * 512
                row["pending"] = current[8]
                previous = self._previous.get(key)
                _interval(row, current, previous, seconds)
                if previous is not None and row["read"] is None:
                    # A reset in an operation or time counter invalidates
                    # sector deltas too, even if the sector counts grew.
                    self.resets.add(key)
            else:
                # Older kernels and short reads can still supply byte totals.
                if len(stats) >= 7 and stats[2].isdecimal() and stats[6].isdecimal():
                    self.totals[key] = int(stats[2]) * 512, int(stats[6]) * 512
                if len(stats) > 8 and stats[8].isdecimal():
                    row["pending"] = int(stats[8])
            rows.append(row)
        self._last, self._previous = now, snapshot
        return rows
