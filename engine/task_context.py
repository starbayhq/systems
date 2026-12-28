"""Read-only navigation and service totals from one Tasks snapshot."""

from functools import lru_cache
from heapq import nlargest
from math import isfinite
import os
import re


_ROWS = 8
_TASKS = 32768
_UNITS = 2048
_FIELDS = ("cpu", "memory", "io")
_UNIT = re.compile(r"(?:[a-zA-Z0-9_.:-]|\\x[0-9a-fA-F]{2})+"
                   r"(?:@(?:[a-zA-Z0-9_.:-]|\\x[0-9a-fA-F]{2})+)?\.service")
_NAMES = {
    "dbus": "D-Bus", "dbus-broker": "D-Bus Broker", "pipewire": "PipeWire",
    "pipewire-pulse": "PipeWire PulseAudio", "wireplumber": "WirePlumber",
    "systemd-journald": "System journal", "systemd-logind": "Login manager",
    "systemd-udevd": "Device manager", "systemd-resolved": "DNS resolver",
    "sshd": "SSH server",
}


def _visible(process, pid, user, scope):
    if (process is None or type(pid) is not int or not 0 < pid < 2**31 or process.pid != pid
            or type(process.start) is not int or not 0 <= process.start < 2**64):
        return False
    if user is not None and (process.uid != user or not process.owned):
        return False
    return not scope or (isinstance(scope, str) and isinstance(process.cgroup, str)
                         and (process.cgroup == scope or process.cgroup.startswith(scope + "/")))


def visible_processes(processes, *, mine=False, scope=""):
    """Limit both task rows and the ancestors and aliases used to label them."""
    if not (mine or scope):
        return processes
    user = os.getuid()
    return {pid: item for pid, item in processes.items() if _visible(item, pid, user, scope)}


def _reference(process):
    return dict(key=process.key, pid=process.pid, name=process.name)


def _value(value):
    if type(value) in (int, float) and value >= 0 and isfinite(value):
        return value
    return None


def _rank(values, pid):
    return (*(v if v is not None else -1 for v in values), -pid)


def relationships(processes, selected_key, *, mine=False, scope=""):
    """Resolve a PID and start tick together. Never follow a bare PID jump."""
    result = dict(parent=None, ancestors=[], children=[], childCount=0, partial=False)
    if not isinstance(selected_key, str) or not re.fullmatch(r"[1-9][0-9]{0,9}:[0-9]{1,20}", selected_key):
        return result
    user = os.getuid() if mine or scope else None
    pid = int(selected_key.split(":")[0])
    selected = processes.get(pid)
    if not _visible(selected, pid, user, scope) or selected.key != selected_key:
        return result

    chain, seen = [], {pid}
    current = selected
    # Walk beyond the displayed chain so a short cycle cannot be followed by
    # repeatedly jumping to the next parent. Cap even a corrupt, deep chain.
    while current.parent and len(seen) <= 32:
        parent = processes.get(current.parent)
        if not _visible(parent, current.parent, user, scope):
            break
        if parent.pid in seen:
            chain.clear()
            result["partial"] = True
            break
        if parent.start > current.start:
            # An exited parent's PID may now belong to a younger process.
            result["partial"] = True
            break
        seen.add(parent.pid)
        if len(chain) < 4:
            chain.append(_reference(parent))
        current = parent
    if chain:
        result.update(parent=chain[0], ancestors=chain[1:])

    def children():
        for position, (child_pid, child) in enumerate(processes.items()):
            if position >= _TASKS:
                result["partial"] = True
                break
            if child is None or child.parent != pid or not _visible(child, child_pid, user, scope):
                continue
            if child_pid in seen or child.start < selected.start:
                result["partial"] = True
                continue
            result["childCount"] += 1
            yield child

    busiest = nlargest(_ROWS, children(), key=lambda p: _rank(
        (_value(p.cpu), _value(p.memory), _value(p.io)), p.pid))
    result["children"] = [_reference(child) for child in busiest]
    return result


@lru_cache(maxsize=512)
def _service(path):
    """Find the nearest service boundary. Never collapse a login's whole subtree."""
    if not path.startswith("/") or not path.isprintable() or path.endswith(" (deleted)"):
        return None
    parts = path[1:].split("/")
    if len(parts) > 64 or any(p in ("", ".", "..") or len(p) > 255 for p in parts):
        return None
    for i in reversed(range(len(parts))):
        part = parts[i]
        if part.endswith((".scope", ".slice")):
            return None
        if part.endswith(".service"):
            if not _UNIT.fullmatch(part) or re.fullmatch(r"user@[0-9]+\.service", part):
                return None
            # The same unit name may be active in several independent managers.
            return "/".join(parts[:i + 1]), part
    return None


@lru_cache(maxsize=256)
def _label(unit):
    stem, _, instance = unit.removesuffix(".service").partition("@")
    label = _NAMES.get(stem)
    if not label:
        stem = re.sub(r"\\x(?:2[dD]|20|5[fF])", " ", stem)
        stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)
        words = [word for word in re.split(r"[ ._-]+", stem) if word]
        label = " ".join(word[0].upper() + word[1:] for word in words) or unit
    return f"{label} ({instance})" if instance else label


def services(processes, members=None, *, mine=False, scope="", search="", limit=_ROWS):
    """Summarize visible service members. None selects the full snapshot.

    An explicit member list contains existing Tasks rows. Stale rows cannot
    redirect the jump to another process that happens to have the same PID.
    Only unit parsing is cached, never membership, jump targets or values.
    """
    user = os.getuid() if mine or scope else None
    groups, leaders, seen = {}, {}, set()
    partial = False
    for position, member in enumerate(processes if members is None else members):
        if position >= _TASKS:
            partial = True
            break
        if members is not None and not isinstance(member, dict):
            continue
        pid = member if members is None else member.get("pid")
        if type(pid) is not int or pid in seen:
            continue
        process = processes.get(pid)
        if not _visible(process, pid, user, scope):
            continue
        if members is not None and member.get("key") != process.key:
            continue
        if members is not None:
            seen.add(pid)
        path = process.cgroup
        if not isinstance(path, str) or len(path) > 4096 or not (unit := _service(path)):
            continue
        key, name = unit
        if key not in groups:
            if len(groups) >= _UNITS:
                partial = True
                continue
            groups[key] = dict(unit=name, members=0, partial=False, cpu=None, memory=None, io=None)
        row = groups[key]
        row["members"] += 1
        values = _value(process.cpu), _value(process.memory), _value(process.io)
        rank = _rank(values, pid)
        if key not in leaders or rank > leaders[key]:
            leaders[key] = rank
            row["key"] = process.key
        for field, value in zip(_FIELDS, values):
            if value is None:
                row["partial"] = True
            else:
                row[field] = (row[field] or 0) + value

    def score(row):
        return _rank((row["cpu"], row["memory"], row["io"]), int(row["key"].split(":")[0]))

    if search:
        folded = search.casefold()
        groups = {key: row for key, row in groups.items() if folded in row["unit"].casefold()
                  or folded in _label(row["unit"]).casefold()}
    rows = nlargest(min(32, max(1, limit)), groups.values(), key=score)
    for row in rows:
        row["name"] = _label(row["unit"])
        if row["cpu"] is not None:
            row["cpu"] = min(100, row["cpu"])
    return dict(rows=rows, total=len(groups), partial=partial or any(row["partial"] for row in rows))
