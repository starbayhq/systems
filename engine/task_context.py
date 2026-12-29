"""Read-only navigation and service totals from one Tasks snapshot."""

from functools import lru_cache
from heapq import nlargest, nsmallest
from itertools import islice
from math import fsum, isfinite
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


def _rank(values, pid, metric=0, asc=False):
    # Only the primary column changes direction. Break ties by CPU, memory,
    # disk activity and then the lowest PID, independent of scan order.
    cpu, memory, io = values
    standard = (cpu if cpu is not None else -1, memory if memory is not None else -1,
                io if io is not None else -1, -pid)
    if metric == 0 and not asc:
        return standard
    value = standard[metric]
    # Unavailable readings follow measured zeros in either direction.
    return value >= 0, -value if asc else value, standard


def set_usage(row, cpu, memory, io):
    """Fill one app or service row. Return whether any readings are missing."""
    # A change of scan order must not move a second-place service ahead
    # of a tie. Keep byte counts integral and sum fractional rates once.
    row["cpu"] = min(100, fsum(cpu)) if cpu else None
    row["memory"] = sum(memory) if memory else None
    row["io"] = fsum(io) if io else None
    count = row["members"]
    partial = False
    for field, readings in (("cpu", cpu), ("memory", memory), ("io", io)):
        if len(readings) < count:
            partial = True
            # No readings at all already yield a plain dash. Include counts
            # only with mixed totals, keeping ordinary rows small.
            if readings:
                row[field + "Partial"] = True
                row[field + "Measured"] = len(readings)
    return partial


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

    if len(processes) > _TASKS:
        result["partial"] = True

    def children():
        for child_pid, child in islice(processes.items(), _TASKS):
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


def _service_groups(processes, members, user, scope):
    groups, seen = {}, set()
    partial = getattr(processes, "incomplete", False)
    candidates = processes.items() if members is None else members
    for position, member in enumerate(candidates):
        if position >= _TASKS:
            partial = True
            break
        if members is None:
            pid, process = member
        else:
            if not isinstance(member, dict):
                continue
            pid = member.get("pid")
            if type(pid) is not int or pid in seen:
                continue
            process = processes.get(pid)
        if process is None:
            continue
        # Kernel threads often account for most of the snapshot. The root
        # cgroup and missing paths cannot contain a service boundary.
        path = process.cgroup
        if path is None:
            # Scope membership is unknown. Still respect the ownership
            # filter and the caller's explicit PID and start tick.
            if (_visible(process, pid, user, "")
                    and (members is None or member.get("key") == process.key)):
                partial = True
            continue
        if not path or path == "/" or not _visible(process, pid, user, scope):
            continue
        if members is not None:
            if member.get("key") != process.key:
                continue
            seen.add(pid)
        if not isinstance(path, str) or len(path) > 4096 or not (unit := _service(path)):
            continue
        key, name = unit
        row = groups.get(key)
        if row is None and len(groups) >= _UNITS:
            partial = True
            continue
        values = _value(process.cpu), _value(process.memory), _value(process.io)
        rank = _rank(values, pid)
        if row is None:
            row = groups[key] = dict(unit=name, serviceId=hash(key), members=0, leaders=[rank] * 3,
                                     readings=([], [], []))
        else:
            # Each resource breaks ties by the same CPU, memory, I/O and PID order.
            leaders = row["leaders"]
            if rank > leaders[0]:
                leaders[0] = rank
            for i in (1, 2):
                best = leaders[i]
                if rank[i] > best[i] or (rank[i] == best[i] and rank > best):
                    leaders[i] = rank
        row["members"] += 1
        for readings, value in zip(row["readings"], values):
            if value is not None:
                readings.append(value)

    for row in groups.values():
        row["partial"] = set_usage(row, *row.pop("readings"))
    return tuple(groups.values()), partial


class ServiceListing:
    """One snapshot and at most one set of visibility filters."""

    def __init__(self, processes, members=None):
        self.processes = processes
        # A filter change may traverse an explicit iterator again. Retain
        # one extra entry so a truncated scan still reports partial totals.
        self.members = None if members is None else tuple(islice(members, _TASKS + 1))
        self.filters = None

    def view(self, *, mine=False, scope="", search="", limit=_ROWS, sort="cpu", asc=False):
        user = os.getuid() if mine or scope else None
        if self.filters != (user, scope):
            self.groups, self.partial = _service_groups(self.processes, self.members, user, scope)
            self.filters = user, scope
        if sort != "name" and sort not in _FIELDS:
            sort, asc = "cpu", False
        metric = 0 if sort == "name" else _FIELDS.index(sort)

        def score(row):
            # Open the highest contributor even when sorting lowest first.
            pid = -row["leaders"][metric][-1]
            if sort == "name":
                return _label(row["unit"]).casefold(), pid if asc else -pid
            return _rank((row["cpu"], row["memory"], row["io"]), pid, metric, asc)

        groups = self.groups
        if search:
            folded = search.casefold()
            groups = [row for row in groups if folded in row["unit"].casefold()
                      or folded in _label(row["unit"]).casefold()]
        first = nsmallest if sort == "name" and asc else nlargest
        rows = []
        for group in first(min(32, max(1, limit)), groups, key=score):
            row = group.copy()
            pid = -row.pop("leaders")[metric][-1]
            row["key"] = self.processes[pid].key
            # Only compare service identity within this helper. Keep paths
            # private and preserve the full hash across JavaScript's number boundary.
            row["serviceId"] = str(row["serviceId"])
            row["name"] = _label(row["unit"])
            rows.append(row)
        result = dict(rows=rows, total=len(groups), partial=self.partial or any(row["partial"] for row in rows))
        if self.partial:
            result["incomplete"] = True
        return result


def services(processes, members=None, *, mine=False, scope="", search="", limit=_ROWS,
             sort="cpu", asc=False):
    """Summarize a fresh snapshot or an explicit list of PID and start-tick pairs."""
    return ServiceListing(processes, members).view(mine=mine, scope=scope, search=search,
                                                    limit=limit, sort=sort, asc=asc)
