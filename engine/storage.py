"""Per-drive intervals from Linux /proc/diskstats, sampled in monotonic seconds."""

from pathlib import Path


def _read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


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
        self._block = sys / "block"
        self._last = None
        self._previous = {}
        self.totals = {}

    def sample(self, now):
        seconds = now - self._last if self._last is not None else 0
        rows, snapshot = [], {}
        self.totals = {}
        for line in _read(self._stats).splitlines():
            fields = line.split()
            if len(fields) < 3 or not fields[0].isdecimal() or not fields[1].isdecimal():
                continue
            major, minor, name, *stats = fields
            if "/" in name or name in (".", ".."):
                continue
            disk = self._block / name
            # Only whole, hardware-backed leaves. Stacked volumes count the
            # same transfers as their underlying devices.
            if (not (disk / "device").exists() or (disk / "partition").exists()
                    or any((disk / "slaves").glob("*"))):
                continue
            key = major, minor, name, _read(disk / "diskseq")
            if len(stats) >= 7 and stats[2].isdecimal() and stats[6].isdecimal():
                self.totals[key] = int(stats[2]) * 512, int(stats[6]) * 512
            pending = int(stats[8]) if len(stats) > 8 and stats[8].isdecimal() else None
            row = dict(name=name, read=None, write=None, busy=None, latency=None, queue=None, pending=pending)
            if len(stats) >= 11 and all(value.isdecimal() for value in stats[:11]):
                # A replacement can reuse both the name and device numbers.
                snapshot[key] = tuple(map(int, stats[:11]))
                _interval(row, snapshot[key], self._previous.get(key), seconds)
            rows.append(row)
        self._last, self._previous = now, snapshot
        return rows
