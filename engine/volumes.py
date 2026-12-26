"""Space available to the desktop user on local filesystems."""

from collections import Counter
import os
from pathlib import Path
import re
from typing import NamedTuple

from .devices import inventory


# An allowlist keeps statvfs away from remote, automounted and FUSE paths.
_LOCAL = frozenset("""
    ext2 ext3 ext4 xfs btrfs f2fs bcachefs zfs jfs nilfs2 reiserfs
    vfat msdos exfat ntfs ntfs3 hfs hfsplus udf
""".split())
_TRAVERSABLE = _LOCAL | {"tmpfs", "ramfs", "overlay", "rootfs"}


class _Mount(NamedTuple):
    device: str
    fs: str
    source: str
    read_only: bool
    direct: bool
    mount_id: str


def _unescape(field):
    return re.sub(rb"\\(040|011|012|134)", lambda m: bytes([int(m[1], 8)]), field)


def _mounts(file):
    mounts, btrfs, records = {}, {}, []
    with file.open("rb") as stream:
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
    def __init__(self, proc=Path("/proc"), home=Path.home(), *, sys=Path("/sys"), statvfs=None):
        self._file = Path(proc) / "self/mountinfo"
        self._sys = sys
        self._home = Path(home)
        self._stat = statvfs or os.statvfs
        self._last = None
        self._viewing = False
        self._rows = []
        self.devices = []

    def sample(self, now, *, viewing=False, changed=False):
        # Check again on entry and hotplug. Space changes more slowly than I/O.
        refresh = changed or (viewing and not self._viewing)
        self._viewing = viewing
        if not refresh and self._last is not None and 0 <= now - self._last < (5 if viewing else 25):
            return self._rows
        self._last = now
        try:
            self._rows, links = self._sample(viewing)
        except OSError:
            self._rows, links = [], None
        # Refresh the links and their target rows together, even if a device
        # disappeared while we were reading its filesystem.
        try:
            devices = inventory(links, sys=self._sys, udev=Path("/run/udev/data") if self._sys == Path("/sys") else None,
                                actions=viewing, volumes=self._rows)
        except OSError:
            devices = []
        self.devices = sorted(devices, key=lambda d: (min(d["volumes"], default=len(self._rows)), d["name"]))
        return self._rows

    def _sample(self, viewing):
        mounts, records = _mounts(self._file)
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
