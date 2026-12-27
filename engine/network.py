"""Per-interface traffic and system-wide TCP retransmissions."""

import time
from datetime import date
from pathlib import Path


def _lines(path):
    try:
        return path.read_text(errors="replace").splitlines()
    except OSError:
        return []


def _counter(fields, index):
    if index < len(fields) and fields[index].isdecimal():
        return int(fields[index])


def _retransmits(path):
    lines = _lines(path)
    for header, values in zip(lines, lines[1:]):
        if header.startswith("Tcp:") and values.startswith("Tcp:"):
            names, fields = header.split(), values.split()
            if "RetransSegs" in names and len(fields) == len(names):
                return _counter(fields, names.index("RetransSegs"))


def _links(lines, sys):
    physical, links = {}, {}
    for line in lines:
        name, _, data = line.rpartition(":")
        name = name.strip()
        if not name or name == "lo":
            continue
        fields = data.split()
        # RX/TX bytes, errors and drops. A short line may still have both byte counts.
        counters = tuple(_counter(fields, i) for i in (0, 8, 2, 10, 3, 11))
        if None in counters[:2]:
            continue
        links[name] = counters
        if (sys / "class/net" / name / "device").exists():
            physical[name] = counters
    return physical or links


def _delta(value, previous):
    if value is not None and previous is not None and value >= previous:
        return value - previous


def _combined(rx, tx):
    # A reset in one direction can be hidden by growth in the other.
    if rx is not None and tx is not None:
        return rx + tx


class Network:
    def __init__(self, proc=Path("/proc"), sys=Path("/sys")):
        self.proc, self.sys = proc, sys
        self.totals = {}
        self.read_start = self.sampled_at = self.wall = None
        self._previous = {}
        self._last = self._tcp = None

    def _read(self):
        # A counter fetched before sleep or midnight cannot take the date
        # of a later timestamp. Retry once, timing the new read independently
        # so writers can still reject an overlapping checkpoint.
        for _ in range(2):
            boot = time.clock_gettime(time.CLOCK_BOOTTIME)
            wall = time.time()
            day = date.fromtimestamp(wall)
            start = time.monotonic()
            lines = _lines(self.proc / "net/dev")
            end, stamp = time.monotonic(), time.time()
            uptime = time.clock_gettime(time.CLOCK_BOOTTIME) - boot
            elapsed = end - start
            if elapsed > 20 or uptime - elapsed > .25 or abs(stamp - wall - elapsed) > .25:
                self._last = None
            elif date.fromtimestamp(stamp) == day:
                self.read_start, self.sampled_at, self.wall = start, end, stamp
                break
        else:
            # Neither read was reliable. An absent timestamp lets both
            # accounting paths keep their previous baseline for the next poll.
            self.read_start = self.sampled_at = self.wall = self._last = None
            self.totals = {}
            return {}
        links = _links(lines, self.sys)
        self.totals = {name: counters[:2] for name, counters in links.items()}
        return links

    def counters(self):
        """Read only byte counters, without advancing live rate baselines."""
        self._read()
        return self.totals

    def sample(self):
        current = self._read()
        # Storage or a driver may have delayed the request. Measure the
        # interval between counter reads, not between starts of requests.
        now = self.sampled_at
        tcp = _retransmits(self.proc / "net/snmp")
        seconds = float(now - self._last) if self._last is not None and now > self._last else None
        rows = []
        for name, counters in current.items():
            row = dict(name=name, read=None, write=None, errors=None, drops=None)
            if seconds and name in self._previous:
                rx, tx, rx_err, tx_err, rx_drop, tx_drop = map(_delta, counters, self._previous[name])
                row.update(read=rx / seconds if rx is not None else None,
                           write=tx / seconds if tx is not None else None,
                           errors=_combined(rx_err, tx_err), drops=_combined(rx_drop, tx_drop))
            rows.append(row)
        rows.sort(key=lambda row: (-((row["read"] or 0) + (row["write"] or 0)), row["name"]))
        retransmits = _delta(tcp, self._tcp) if seconds else None
        self._last, self._previous, self._tcp = now, current, tcp
        return dict(interfaces=rows[:8], retransmits=retransmits, seconds=seconds)
