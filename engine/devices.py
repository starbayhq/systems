"""Match mounted filesystems to their backing disks without opening block devices."""

from hashlib import sha256
import json
from pathlib import Path
import re


_BASIC = {"ID_BUS", "ID_MODEL", "ID_FS_TYPE"}
_ACTION = _BASIC | {
    "ID_FS_USAGE", "ID_FS_UUID", "ID_PART_TABLE_TYPE", "ID_PART_ENTRY_TYPE",
    "ID_PART_ENTRY_UUID", "ID_PART_ENTRY_DISK", "ID_PART_ENTRY_NUMBER",
    "ID_PART_ENTRY_OFFSET", "ID_PART_ENTRY_SIZE", "ID_PART_ENTRY_FLAGS",
    "UDISKS_IGNORE", "UDISKS_SYSTEM", "DISKSEQ",
}
_DATA_TYPES = {
    "0fc63daf-8483-4772-8e79-3d69d8477de4",  # Linux filesystem data
    "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",  # Microsoft basic data
    "0x1", "0x4", "0x6", "0x7", "0xb", "0xc", "0xe", "0x83",
}
_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "f2fs", "vfat", "exfat", "ntfs", "ntfs3"}


def _text(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _entries(path):
    try:
        return list(path.iterdir())
    except OSError:
        return []


def _properties(udev, number, actions=False, aliases=()):
    # Private identity fields are only used to recheck a proposed operation.
    fields = {}
    if udev is not None and number:
        try:
            with (udev / ("b" + number)).open(errors="replace") as stream:
                for line in stream:
                    if aliases and line.startswith("S:") and line[2:].rstrip() in aliases:
                        # A device symlink can be the only clue for a FUSE mount.
                        fields["aliasMounted"] = True
                    key, _, value = line.rstrip().partition("=")
                    if key.startswith("E:") and key[2:] in (_ACTION if actions else _BASIC):
                        fields[key[2:]] = value
        except OSError:
            return {}
    return fields


def _usb(disk):
    # USB enclosures can report non-removable media.
    try:
        return any(re.fullmatch(r"usb[0-9]+", part) for part in disk.readlink().parts)
    except OSError:
        return False


def _model(disk, properties):
    # SCSI's model field can truncate the name. Keep meaningful punctuation
    # from sysfs when the longer name in udev supplies just the missing suffix.
    model = " ".join(_text(disk / "device/model").split())
    prefix = " ".join(model.replace("_", " ").split())
    hint = " ".join(properties.get("ID_MODEL", "").replace("_", " ").split())
    if hint.startswith(prefix):
        model += hint[len(prefix):]
    return model[:96]


def _decimal(value):
    return int(value) if re.fullmatch(r"[1-9][0-9]{0,19}", value) else 0


def _direct(node, number, props):
    if props.get("aliasMounted") or not re.fullmatch(r"[1-9][0-9]{0,3}:(?:0|[1-9][0-9]{0,6})", number):
        return False
    major, minor = map(int, number.split(":"))
    if major >= 1 << 12 or minor >= 1 << 20:
        return False
    if any(props.get(key, "0").lower() not in ("0", "false", "no")
           for key in ("UDISKS_IGNORE", "UDISKS_SYSTEM")):
        return False
    try:
        return not any((node / "holders").iterdir())
    except OSError:
        return False


def _media(path):
    # Lexical checks only. No path from mountinfo is opened or resolved here.
    if not isinstance(path, str) or not path.startswith("/") or not path.isprintable():
        return False
    parts = path[1:].split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return (parts[0] == "mnt" or (parts[0] == "media" and len(parts) >= 2)
            or (parts[:2] == ["run", "media"] and len(parts) >= 4))


def _matches(mounts, name, number, props):
    aliases = {"/dev/" + name}
    for key, prefix in (("ID_FS_UUID", "UUID"), ("ID_PART_ENTRY_UUID", "PARTUUID")):
        if value := props.get(key):
            aliases.update((prefix + "=" + value, "/dev/disk/by-" + prefix.lower() + "/" + value))
    return [m for m in mounts if m[0] == number or m[1] in aliases]


def _unmountable(mount, mounts, volumes, name, number, fs):
    if len(mount) not in (4, 5, 6) or (len(mount) >= 5 and mount[4] is not True):
        return False
    if len(mount) == 6 and not _decimal(str(mount[5])):
        return False
    if mount[:2] != (number, "/dev/" + name):
        return False
    _, _, index, path = mount[:4]
    if not volumes or type(index) is not int or not 0 <= index < len(volumes) or not _media(path):
        return False
    volume = volumes[index]
    if volume.get("path") != path or volume.get("home") is not False or volume.get("root") is not False:
        return False
    actual = volume.get("fs")
    if actual != fs and {actual, fs} != {"ntfs", "ntfs3"}:
        return False
    # A nested mount can be unmeasurable or a bind of the same filesystem.
    for other in mounts:
        if other is mount:
            continue
        if len(other) not in (4, 5, 6) or not isinstance(other[3], str):
            return False
        point = other[3]
        if (other[2] == index or point == path or point.startswith(path + "/")
                or (_media(point) and path.startswith(point + "/"))):
            return False
    return True


def _bounds(parts, size):
    # A partition overlapping another (even a different device number) might
    # contain a live filesystem. Require a coherent layout for the whole disk.
    bounds = {}
    for node, _, _ in parts:
        start = _decimal(_text(node / "start"))
        sectors = _decimal(_text(node / "size"))
        if not start or not sectors or (start + sectors) * 512 > size:
            return {}
        bounds[node] = start, sectors
    end = 0
    for start, sectors in sorted(bounds.values()):
        if start < end:
            return {}
        end = start + sectors
    return bounds


def _actions(nodes, size, blocked, mounts, volumes):
    disk, device, parent = nodes[0]
    if (not size or size >= 1 << 64 or disk.name in blocked or not _direct(disk, device, parent)
            or not re.fullmatch(r"(?:sd|vd|xvd)[a-z]{1,3}|nvme[0-9]+n[1-9][0-9]*|mmcblk[0-9]+", disk.name)):
        return []
    sequence = _text(disk / "diskseq")
    if not 0 < _decimal(sequence) < 1 << 64 or parent.get("DISKSEQ", sequence) != sequence:
        return []
    parts = nodes[1:]
    if parts and (parent.get("ID_FS_USAGE") or parent.get("ID_FS_TYPE")
                  or _matches(mounts, disk.name, device, parent)):
        return []
    bounds = _bounds(parts, size)
    if parts and not bounds:
        return []
    result = []
    for node, number, props in parts or nodes:
        name, fs = node.name, props.get("ID_FS_TYPE")
        if (name in blocked or fs not in _FILESYSTEMS or props.get("ID_FS_USAGE") != "filesystem"
                or not _direct(node, number, props) or props.get("DISKSEQ", sequence) != sequence
                or not (props.get("ID_FS_UUID") or props.get("ID_PART_ENTRY_UUID"))):
            continue
        start, length = 0, size
        if parts:
            part = _text(node / "partition")
            prefix = disk.name + ("p" if disk.name[-1].isdigit() else "")
            start, sectors = bounds[node]
            length = sectors * 512
            if (not _decimal(part) or name != prefix + part or number == device
                    or props.get("ID_PART_ENTRY_TYPE", "").lower() not in _DATA_TYPES
                    or props.get("ID_PART_ENTRY_FLAGS", "0") not in ("0", "0x0")):
                continue
            expected = {"DISK": device, "NUMBER": part, "OFFSET": str(start), "SIZE": str(sectors)}
            if any(props.get("ID_PART_ENTRY_" + key, value) != value for key, value in expected.items()):
                continue
        elif "ID_PART_TABLE_TYPE" in props or "ID_PART_ENTRY_TYPE" in props:
            continue

        matches = _matches(mounts, name, number, props)
        if matches and (len(matches) != 1 or not _unmountable(matches[0], mounts, volumes, name, number, fs)):
            continue
        op = "unmount" if matches else "mount"
        index = matches[0][2] if matches else None
        # Recompute before acting. A reused name, reformatted disk, changed
        # partition boundary or different mount must invalidate the old choice.
        identity = [op, disk.name, device, sequence, size, name, number, start, length,
                    fs, props.get("ID_FS_UUID"), props.get("ID_PART_ENTRY_UUID"),
                    props.get("ID_PART_ENTRY_TYPE"), matches]
        if matches:
            identity.extend([volumes[index]["fs"], volumes[index].get("readOnly")])
        token = sha256(json.dumps(identity).encode()).hexdigest()
        result.append(dict(op=op, name=name, fs=fs, size=length, token=token, volume=index))
    return sorted(result, key=lambda a: a["name"])


def inventory(mounts, *, sys=Path("/sys"), udev=Path("/run/udev/data"), actions=False, volumes=()):
    """Return one row per attached disk. Link space readings by volume index.

    Mounts are (major:minor, source, index) triples. A missing index means
    mounted but unmeasured. For actions the fourth field is the mounted path
    and an optional fifth indicates a direct, unambiguous mount. A sixth
    mount ID lets a remount at the same path invalidate a pending operation.
    A missing mount table provides no mount evidence and disables all actions.
    """
    rows = {}
    numbers, sources = {}, {}
    backing = {}
    held, encrypted, unavailable = set(), set(), set()
    candidates = {}
    actions = actions and mounts is not None and udev is not None
    aliases = {m[1][5:] for m in mounts if m[1].startswith("/dev/")} if actions else set()
    for disk in _entries(sys / "block"):
        name = disk.name
        # Skip RAM, loop and network devices before walking any children.
        if re.fullmatch(r"(?:loop|ram|zram|nbd|rbd|drbd|fd|nullb)[0-9]+"
                        r"|mmcblk[0-9]+(?:boot[0-9]+|rpmb)", name) or (disk / "partition").exists():
            continue
        slaves = {entry.name for entry in _entries(disk / "slaves")}
        backing[name] = slaves
        held.update(slaves)
        if name.startswith("dm-") and (mapper := _text(disk / "dm/name")):
            sources["/dev/mapper/" + mapper] = name
        physical = not slaves and not re.fullmatch(r"(?:md|dm-)[0-9]+", name) and (disk / "device").exists()
        if physical:
            sectors = _text(disk / "size")
            size = int(sectors) * 512 if re.fullmatch(r"[0-9]{1,20}", sectors) else None
            if size == 0:  # Empty readers and optical drives without media.
                continue
            if size is None:
                unavailable.add(name)
            rows[name] = dict(name=name, size=size, model="", usb=False)

        # Partitions can sit on top of a RAID array as well as a physical disk.
        parts = [p for p in _entries(disk) if p.name.startswith(name) and (p / "partition").exists()]
        for node in [disk, *parts]:
            if node != disk:
                backing[node.name] = {name}
            sources["/dev/" + node.name] = node.name
            number = _text(node / "dev")
            if re.fullmatch(r"[0-9]+:[0-9]+", number):
                if number in numbers:
                    held.update((node.name, numbers[number]))
                numbers[number] = node.name
            else:
                unavailable.add(name)
                number = ""
            if not physical:
                continue
            if _entries(node / "holders"):
                held.add(node.name)
            properties = _properties(udev, number, actions, aliases)
            if actions:
                candidates.setdefault(name, []).append((node, number, properties))
            if node == disk:
                rows[name]["model"] = _model(disk, properties)
                rows[name]["usb"] = properties.get("ID_BUS") == "usb" or _usb(disk)
            kind = properties.get("ID_FS_TYPE")
            if kind == "crypto_LUKS":
                encrypted.add(node.name)
            elif kind in ("swap", "linux_raid_member", "LVM2_member"):
                unavailable.add(name)

    def disks(nodes):
        # Follow partitions and arbitrary stacks (e.g. LVM over dm-crypt).
        remaining = set(nodes)
        visited = set()
        while remaining:
            node = remaining.pop()
            visited.add(node)
            remaining.update(backing.get(node, set()) - visited)
        return visited.intersection(rows)

    # Btrfs can use anonymous device numbers and name only one of its members
    # in mountinfo. The mounted filesystem exposes links to all live members.
    peers = {}
    for filesystem in _entries(sys / "fs/btrfs"):
        members = {entry.name for entry in _entries(filesystem / "devices")}
        for member in members:
            peers[member] = members
    unavailable.update(disks(held | peers.keys()))
    locked = disks(encrypted - held)
    linked = {name: set() for name in rows}
    for link in mounts or ():
        number, source, index = link[:3]
        # Treat mount sources purely as lookup keys. Never follow source paths.
        node = numbers.get(number) or sources.get(source)
        if not node:
            continue
        for name in disks(peers.get(node, {node})):
            if index is None:
                unavailable.add(name)
            else:
                linked[name].add(index)

    blocked = held | peers.keys()
    for name, row in rows.items():
        if actions:
            choices = _actions(candidates[name], row["size"], blocked, mounts, volumes)
            if choices:
                row["actions"] = choices
        row["volumes"] = sorted(linked[name])
        if row["volumes"]:
            row["state"] = "mounted"
        elif mounts is None or name in unavailable:
            row["state"] = "unavailable"
        elif name in locked:
            row["state"] = "locked"
        else:
            row["state"] = "unmounted"
    return [rows[name] for name in sorted(rows)]
