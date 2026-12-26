"""Opt-in live TCP rates for this user's apps. No packets or endpoint lookups.

Only established sockets present in consecutive readings contribute. Received
and acknowledged TCP bytes include local traffic. They omit protocol headers,
short-lived connections and other transports such as UDP/QUIC. They do not
add up to the physical interface counters.
"""

from collections import defaultdict
import os
import socket
from struct import Struct, unpack_from
import time
from typing import NamedTuple

from . import workloads


# Linux userspace ABI, linux/{netlink,inet_diag,tcp}.h. Fixed-width fields
# use native byte order. Skip the entire endpoint portion of inet_diag_msg.
_HEADER = Struct("=IHHII")
_REQUEST = Struct("=BBBBI48x")
_NETLINK_SOCK_DIAG, _SOCK_DIAG_BY_FAMILY = 4, 20
_REQUEST_DUMP, _DUMP_INTR, _DONE = 0x301, 0x10, 3
_ESTABLISHED, _INFO = 1, 2
_DIAG_SIZE = 72
_COUNTERS = Struct("=QQ")
_ACKED_OFFSET = 120
_MAX_SOCKETS = 4096
_MAX_ACTIVE = 96
_MAX_FDS = 32768
_ROWS = 8


class _Counts(NamedTuple):
    cookie: int
    received: int
    acked: int


class _Owner(NamedTuple):
    pid: int
    fd: str
    start: int
    comm: bytes


def _counts(data, start, end):
    cookie, = unpack_from("=Q", data, start + 44)
    if cookie in (0, 2**64 - 1):
        return None
    pos = start + _DIAG_SIZE
    while pos + 4 <= end:
        length, kind = unpack_from("=HH", data, pos)
        if length < 4 or pos + length > end:
            break
        if kind == _INFO:
            if length < 4 + _ACKED_OFFSET + _COUNTERS.size:
                break
            acked, received = _COUNTERS.unpack_from(data, pos + 4 + _ACKED_OFFSET)
            return _Counts(cookie, received, acked)
        pos += (length + 3) & ~3
    return None


def _messages(data, family, uid, rows):
    """Consume a single kernel datagram. Return completion and coverage flags."""
    pos, partial = 0, False
    while pos + _HEADER.size <= len(data):
        size, kind, flags, seq, _ = _HEADER.unpack_from(data, pos)
        start, end = pos + _HEADER.size, pos + size
        if size < _HEADER.size or end > len(data) or seq != family or flags & _DUMP_INTR:
            raise ValueError
        if kind == _DONE:
            if end != start and (end - start < 4 or unpack_from("=i", data, start)[0]):
                raise ValueError
            return True, partial
        if kind != _SOCK_DIAG_BY_FAMILY or end - start < _DIAG_SIZE or data[start] != family:
            raise ValueError
        owner, inode = unpack_from("=II", data, start + 64)
        if owner == uid and data[start + 1] == _ESTABLISHED:
            reading = _counts(data, start, end)
            if inode in rows:
                # Never guess which observation survived an inode reuse race.
                rows[inode] = None
                partial = True
            elif not inode or reading is None:
                partial = True
            elif len(rows) >= _MAX_SOCKETS:
                return True, True
            else:
                rows[inode] = reading
        pos = (end + 3) & ~3
    if pos != len(data):
        raise ValueError
    return False, partial


def _family(family, uid):
    # A fresh kernel-only datagram socket per family avoids retaining state
    # across refreshes and lets one family work when the other is unavailable.
    request = _REQUEST.pack(family, socket.IPPROTO_TCP, 1 << (_INFO - 1), 0, 1 << _ESTABLISHED)
    header = _HEADER.pack(_HEADER.size + len(request), _SOCK_DIAG_BY_FAMILY, _REQUEST_DUMP, family, 0)
    rows, partial = {}, False
    deadline = time.monotonic() + .025
    with socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, _NETLINK_SOCK_DIAG) as channel:
        channel.settimeout(.025)
        channel.sendto(header + request, (0, 0))
        for _ in range(256):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            channel.settimeout(left)
            data, _, flags, sender = channel.recvmsg(65536)
            if not data or sender != (0, 0) or flags & socket.MSG_TRUNC:
                raise ValueError
            done, skipped = _messages(data, family, uid, rows)
            partial |= skipped
            if done:
                return rows, partial
    return rows, True


def _snapshot():
    rows, partial, available = {}, False, False
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            current, skipped = _family(family, os.getuid())
        except (OSError, ValueError):
            partial = True
            continue
        available = True
        partial |= skipped
        for inode, reading in current.items():
            if inode in rows and rows[inode] != reading:
                del rows[inode]
                partial = True
            else:
                rows[inode] = reading
    if not available:
        return None, True
    return {key: value for key, value in rows.items() if value is not None}, partial


def _find(wanted, deadline):
    """Find candidate process descriptors. Never open an application's files."""
    found, scanned = {}, 0
    uid = os.getuid()
    with os.scandir(workloads._PROC) as entries:
        for number, entry in enumerate(entries):
            if number >= 8192 or time.monotonic() >= deadline:
                return found, True
            if not entry.name.isdecimal() or int(entry.name) <= 1:
                continue
            pid = int(entry.name)
            try:
                if entry.stat(follow_symlinks=False).st_uid != uid:
                    continue
                directory = os.open(entry.path + "/fd", os.O_RDONLY | os.O_DIRECTORY)
                try:
                    with os.scandir(directory) as fds:
                        for fd in fds:
                            scanned += 1
                            if scanned > _MAX_FDS or (scanned % 128 == 0 and time.monotonic() >= deadline):
                                return found, True
                            try:
                                target = os.readlink(fd.name, dir_fd=directory)
                            except OSError:
                                continue
                            if not target.startswith("socket:[") or not target.endswith("]"):
                                continue
                            value = target[8:-1]
                            if not value.isdecimal() or len(value) > 10:
                                continue
                            inode = int(value)
                            if inode in wanted:
                                # Duped descriptors in one process count once.
                                # A socket shared across PIDs cannot be split.
                                if inode not in found:
                                    found[inode] = pid, fd.name
                                elif found[inode] and found[inode][0] != pid:
                                    found[inode] = None
                finally:
                    os.close(directory)
            except OSError:
                continue
    return found, False


def _verified(pid, process, links):
    """Bracket the final descriptor check with two process identity readings."""
    verified = {}
    for inode, fd in links:
        try:
            if os.readlink(workloads._PROC / str(pid) / "fd" / fd) == f"socket:[{inode}]":
                verified[inode] = _Owner(pid, fd, process.start, process.comm)
        except OSError:
            pass
    if verified:
        try:
            fresh = workloads._read_process(pid, counters=False)
            if (fresh.owned and fresh.uid == process.uid and fresh.start == process.start
                    and fresh.comm == process.comm and fresh.state not in "ZXx"):
                return verified
        except (OSError, ValueError, IndexError):
            pass
    return {}


class AppNetwork:
    def __init__(self):
        self.clear()

    def clear(self):
        self._previous = {}
        self._partial = False
        self._last = None
        self._owners = {}
        self._scan = None

    def _groups(self, now, active, windows):
        # Reuse only verified hints. Rescan periodically to catch descriptors
        # shared after the initial lookup. Idle intervals never walk procfs.
        cached = self._scan is not None and now - self._scan < 10 and active.keys() <= self._owners.keys()
        if cached:
            found = {inode: self._owners[inode][:2] for inode in active}
            partial = False
        else:
            try:
                found, partial = _find(active, time.monotonic() + .045)
            except OSError:
                self._owners.clear()
                return [], True
            self._scan = None if partial else now
        by_pid = defaultdict(list)
        for inode, match in found.items():
            if match:
                pid, fd = match
                by_pid[pid].append((inode, fd))
        windows = workloads._windows(windows)
        processes, limited, _ = workloads._gpu_processes(by_pid, windows)
        scopes = workloads._scope_apps(processes, windows)
        owners, groups = {}, {}
        for pid, links in by_pid.items():
            process = processes.get(pid)
            if not process:
                continue
            owner, app, identity = workloads._app_context(process, processes, windows, scopes)
            name = workloads._app_label(app or process.name)
            if not name or name == str(owner or pid):
                continue
            for inode, verified in _verified(pid, process, links).items():
                prior = self._owners.get(inode)
                if prior and (prior.pid, prior.start, prior.comm) != (pid, verified.start, verified.comm):
                    continue
                owners[inode] = verified
                key = identity or (pid, process.start)
                row = groups.setdefault(key, dict(name=name, download=0, upload=0))
                if owner:
                    row["name"] = name
                down, up = active[inode]
                row["download"] += down
                row["upload"] += up
        partial |= limited or len(owners) != len(active)
        if cached:
            owners.update((inode, owner) for inode, owner in self._owners.items() if inode not in active)
        self._owners = owners
        return list(groups.values()), partial

    def sample(self, now, windows=None):
        current, partial = _snapshot()
        report = dict(available=current is not None, warming=False, partial=partial, rows=[], total=0, flows=0)
        if current is None:
            self.clear()
            return report
        previous, last, incomplete = self._previous, self._last, self._partial
        self._previous, self._last, self._partial = current, now, partial
        if last is None or now <= last:
            self._owners.clear()
            self._scan = None
            report["warming"] = True
            return report
        # Each rate depends on both snapshots, even when no flow could be paired.
        report["partial"] |= incomplete
        elapsed, active = now - last, {}
        for inode, counts in current.items():
            old = previous.get(inode)
            if old is None or counts.cookie != old.cookie:
                continue
            down, up = counts.received - old.received, counts.acked - old.acked
            if min(down, up) < 0:
                report["partial"] = True
                continue
            report["flows"] += 1
            if down or up:
                active[inode] = down / elapsed, up / elapsed
        self._owners = {i: owner for i, owner in self._owners.items()
                        if i in current and current[i].cookie == previous[i].cookie}
        if active:
            if len(active) > _MAX_ACTIVE:
                active = dict(sorted(active.items(), key=lambda item: -sum(item[1]))[:_MAX_ACTIVE])
                report["partial"] = True
            groups, skipped = self._groups(now, active, windows)
            groups.sort(key=lambda row: (-(row["download"] + row["upload"]), row["name"].casefold()))
            report.update(rows=groups[:_ROWS], total=len(groups), partial=report["partial"] or skipped)
        return report
