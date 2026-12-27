"""Space available to the desktop user on local filesystems."""

from collections import Counter
import os
from pathlib import Path
import re
import select
from threading import Event, Thread
from time import monotonic
from typing import NamedTuple

from .devices import inventory


# An allowlist keeps statvfs away from remote, automounted and FUSE paths.
_LOCAL = frozenset("""
    ext2 ext3 ext4 xfs btrfs f2fs bcachefs zfs jfs nilfs2 reiserfs
    vfat msdos exfat ntfs ntfs3 hfs hfsplus udf
""".split())
_TRAVERSABLE = _LOCAL | {"tmpfs", "ramfs", "overlay", "rootfs"}
_WAIT = .020  # Give a normal local scan time to populate even the first reply.


class _Mount(NamedTuple):
    device: str
    fs: str
    source: str
    read_only: bool
    direct: bool
    mount_id: str


def _unescape(field):
    return re.sub(rb"\\(040|011|012|134)", lambda m: bytes([int(m[1], 8)]), field)


def _mount_guard(stream):
    # Watch the descriptor we read, independently of the panel's poll. An
    # event consumed by either reader must still be visible to the other.
    initial = os.fstat(stream.fileno())
    if initial.st_size:
        # Regular mount table snapshots don't signal POLLPRI like procfs.
        def changed():
            current = os.stat(stream.name)
            return (current.st_ino, current.st_size, current.st_ctime_ns) != (
                initial.st_ino, initial.st_size, initial.st_ctime_ns)
        return changed
    poll = select.poll()
    poll.register(stream, select.POLLPRI)
    return lambda: bool(poll.poll(0))


def _mounts(stream):
    mounts, btrfs, records = {}, {}, []
    for line in stream:
        fields = line.split()
        try:
            sep = fields.index(b"-", 6)
        except ValueError:
            continue
        if len(fields) < sep + 4 or not re.fullmatch(rb"\d+:\d+", fields[2]):
            continue
        raw = _unescape(fields[4])
        if not raw.startswith(b"/") or b".." in raw.split(b"/") or b"\0" in raw:
            continue
        point = Path(os.fsdecode(raw))
        fs = fields[sep + 1].decode("ascii", errors="replace")
        source = os.fsdecode(_unescape(fields[sep + 2]))
        # Btrfs can expose different anonymous device numbers for subvolumes.
        device = fields[2].decode("ascii")
        if fs == "btrfs" and source.startswith("/dev/"):
            device = btrfs.setdefault(source, device)
        read_only = any(b"ro" in flags.split(b",") for flags in (fields[5], fields[sep + 3]))
        mount = _Mount(device, fs, source, read_only, fields[3] == b"/", fields[0].decode("ascii", "replace"))
        records.append((point, mount))
        if point not in mounts or mounts[point].fs in _LOCAL:
            mounts[point] = mount
    return mounts, records


def _usage(stat):
    size = stat.f_frsize or stat.f_bsize
    if size <= 0 or not 0 <= stat.f_bfree <= stat.f_blocks or not stat.f_blocks:
        return None
    used = (stat.f_blocks - stat.f_bfree) * size
    available = max(0, stat.f_bavail) * size
    # Reserved blocks do not contribute to space usable by this user.
    percent = 100 * used / (used + available) if used + available else None
    return dict(total=stat.f_blocks * size, used=used, available=available, percent=percent)


class Volumes:
    def __init__(self, proc=Path("/proc"), home=Path.home(), *, sys=Path("/sys"), statvfs=None, background=False):
        self._file = Path(proc) / "self/mountinfo"
        self._sys = sys
        self._home = Path(home)
        self._stat = statvfs or os.statvfs
        self._background = background
        self._worker = self._watch = None
        self._cancel = Event()
        self.reset()

    def reset(self):
        # A blocked statvfs cannot be interrupted. Keep its worker slot until
        # it exits, even across repeated workspace changes.
        if self._watch:
            self._watch.close()
            self._watch = None
        self._viewing = False
        self._invalidate()

    def _invalidate(self):
        self._cancel.set()
        self._last = None
        self._rows, self.devices = [], []

    @property
    def pending(self):
        # A discarded scan can leave a gap before a replacement starts.
        return self._worker is not None or self._last is None

    def _mount_changed(self):
        # Linux signals mount namespace changes on a poll of mountinfo.
        # The capacity timer still works when notifications are unavailable.
        watching = self._watch is not None
        try:
            if not watching:
                self._watch = self._file.open("rb")
                self._poll = select.poll()
                self._poll.register(self._watch, select.POLLPRI)
            return bool(self._poll.poll(0))
        except OSError:
            if self._watch:
                self._watch.close()
                self._watch = None
            # Losing a live watch may have hidden a change since the scan.
            return watching

    def _drop_actions(self):
        # Do not mutate any previous reply.
        if any("actions" in d for d in self.devices):
            self.devices = [{k: v for k, v in d.items() if k != "actions"} for d in self.devices]

    def sample(self, now, *, viewing=False, changed=False):
        interval = 5 if viewing else 25
        # Only publish a worker that was already done before our final poll.
        running = self._worker and self._worker.is_alive()
        if ((self._background and self._mount_changed()) or changed or (viewing and not self._viewing)
                or (self._last is not None and now < self._last)):
            self._invalidate()
        elif not viewing and self._viewing:
            self._drop_actions()
        self._viewing = viewing

        if running:
            # Expire the previous display without cancelling a slow scan.
            if self._last is not None and now - self._last > interval + 5:
                self._rows, self.devices = [], []
            return self._rows
        if self._worker:
            self._finish(now, interval)
        if self._last is not None and now - self._last < interval:
            return self._rows
        self._last = now
        self._cancel.clear()
        if not self._background:
            # The separate drive helper always needs a complete fresh recheck.
            self._rows, self.devices = self._collect(viewing)
            return self._rows
        self._worker = Thread(target=self._scan, args=(viewing,), daemon=True)
        try:
            self._worker.start()
        except RuntimeError:
            self._worker = None
            self._invalidate()
            return self._rows
        self._worker.join(_WAIT)
        running = self._worker.is_alive()
        if self._mount_changed():
            self._invalidate()
        if not running:
            self._finish(now, interval)
        elif viewing:
            self._drop_actions()
        return self._rows

    def _scan(self, viewing):
        # Only publish a complete snapshot. Malformed input must not leave
        # a worker traceback with local paths or revive an earlier result.
        self._result = [], []
        try:
            self._result = self._collect(viewing)
        except (OSError, ValueError, OverflowError):
            self._cancel.set()
        finally:
            self._completed = monotonic()

    def _finish(self, now, interval):
        # Allow a slow UI tick to collect the completed snapshot. Time spent
        # waiting for a filesystem is not time spent waiting for collection.
        if self._cancel.is_set() or monotonic() - self._completed > interval + 5:
            self._invalidate()
        else:
            self._last = now
            self._rows, self.devices = self._result
            if not self._viewing:
                self._drop_actions()
        self._worker = self._result = None

    def _collect(self, viewing):
        try:
            with self._file.open("rb") as stream:
                changed = _mount_guard(stream)
                snapshot = self._sample(viewing, stream, changed)
                if snapshot is not None and not self._cancel.is_set() and not changed():
                    result = self._inventory(viewing, *snapshot)
                    if not changed():
                        return result
                self._cancel.set()
                return [], []
        except OSError:
            return self._inventory(viewing, [], None)

    def _inventory(self, viewing, rows, links):
        # Refresh the links and their target rows together, even if a device
        # disappeared while we were reading its filesystem.
        try:
            devices = inventory(links, sys=self._sys, udev=Path("/run/udev/data") if self._sys == Path("/sys") else None,
                                actions=viewing, volumes=rows)
        except OSError:
            self._cancel.set()
            devices = []
        return rows, sorted(devices, key=lambda d: (min(d["volumes"], default=len(rows)), d["name"]))

    def _sample(self, viewing, stream, changed):
        mounts, records = _mounts(stream)
        # Match mount boundaries lexically. Resolving home could trigger an automount.
        home = next((p for p in (self._home, *self._home.parents) if p in mounts), None)
        root = Path("/")
        groups = {}
        for path, mount in mounts.items():
            if mount.fs not in _LOCAL or any(p in mounts and mounts[p].fs not in _TRAVERSABLE for p in path.parents):
                continue
            groups.setdefault(mount.device, []).append(path)

        def priority(paths):
            return home not in paths, root not in paths, min(paths)

        rows, indices = [], {}
        for paths in sorted(groups.values(), key=priority):
            for path in sorted(paths, key=lambda p: (p != root, p != home, len(p.parts), p)):
                # A prior statvfs may have blocked across a remount. Check
                # even on bind fallbacks and before the panel's next tick.
                if self._cancel.is_set() or changed():
                    return None
                try:
                    values = _usage(self._stat(path))
                except OSError:
                    continue
                if values:
                    mount = mounts[path]
                    indices[mount.device] = len(rows)
                    rows.append(dict(path=str(path), fs=mount.fs, home=home in paths,
                                     root=root in paths, readOnly=mount.read_only, **values))
                    break
        # Even a mount we cannot safely measure is evidence that the drive
        # is in use. Its source is only an identifier, never a path to probe.
        if root not in mounts:
            # An empty or incomplete mount table cannot prove a disk is idle.
            links = None
        elif viewing:
            # Keep covered mounts and bind aliases visible to the action checks.
            counts = Counter(path for path, _ in records)
            links = [(m.device, m.source, indices.get(m.device), str(path), m.direct and counts[path] == 1, m.mount_id)
                     for path, m in records]
        else:
            links = [(m.device, m.source, indices.get(m.device)) for m in mounts.values()]
        return rows, links
