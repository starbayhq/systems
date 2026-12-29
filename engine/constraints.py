"""Evidence of recent resource constraints in a bounded set of cgroup v2 jobs."""

from functools import lru_cache
from math import isfinite
import os
from pathlib import Path
import re


_MAX_GROUPS = 192
_MIN_PRESSURE = 5.0  # Some task stalled for at least 5% of the 10-second PSI average.
_MEMORY = {"high": b"high", "max": b"max", "oomKill": b"oom_kill"}
_THROTTLED = re.compile(rb"^[ \t]*nr_throttled[ \t]+([0-9]{1,20})[ \t]*$", re.M)
_AVERAGE = re.compile(rb"^some[ \t]+avg10=(\d{1,3}(?:\.\d+)?)(?=\s|$)", re.M)
_PRIORITY = {"oomKill": 4, "max": 3, "high": 2, "throttled": 1, "pressure": 0}
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_COUNTER = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _tree(paths, previous):
    """Give live groups first claim on the read budget, including shared ancestors."""
    tree, nodes, final = {}, {}, set()
    skipped = False
    for index, path in enumerate(paths):
        if index == 8192:
            return tree, True, final
        if path == "/":
            continue
        if not isinstance(path, str) or len(path) > 4096 or not path.startswith("/") or not path.isprintable():
            skipped = True
            continue
        parts = path[1:].split("/")
        if len(parts) > 32 or any(p in ("", ".", "..") or len(p) > 255 for p in parts):
            skipped = True
            continue
        branch, group = tree, ""
        for part in parts:
            group += "/" + part
            if part not in branch:
                if len(nodes) == _MAX_GROUPS:
                    return tree, True, final
                branch[part] = nodes[group] = {}
            branch = branch[part]

    # The last process can be killed between scans. Revisit its group at
    # most once, with spare slots only. _walk recorded children before
    # parents, so traversing in reverse makes each parent available first.
    for path, _, _ in reversed(previous):
        if len(nodes) == _MAX_GROUPS:
            break
        if path in nodes:
            continue
        parent, _, name = path.rpartition("/")
        branch = nodes[parent] if parent else tree
        branch[name] = nodes[path] = {}
        final.add(path)
    return tree, skipped, final


def _walk(parent, tree, path=""):
    # Directory-relative reads stay in one cgroup incarnation during churn.
    for part, children in tree.items():
        group = path + "/" + part
        try:
            fd = os.open(part, _DIRECTORY, dir_fd=parent)
        except (FileNotFoundError, ProcessLookupError):
            # Jobs can finish between the process scan and the group walk.
            continue
        except OSError:
            yield group, None
            continue
        try:
            if children:
                yield from _walk(fd, children, group)
            yield group, fd
        finally:
            os.close(fd)


def _read(fd, name):
    try:
        file = os.open(name, _COUNTER, dir_fd=fd)
        try:
            return os.read(file, 4096)
        finally:
            os.close(file)
    except OSError:
        return None


def _number(raw):
    value = (raw or b"").strip()
    if value.isdigit() and len(value) <= 20:
        return int(value)
    return None


@lru_cache(maxsize=16)
def _memory_events(data):
    # Most groups have identical zero event counts. Reuse the parsed
    # result only for exact matches, never cache files or their freshness.
    fields = {pair[0]: _number(pair[1]) for line in (data or b"").splitlines()
              if len(pair := line.split()) == 2}
    return {key: fields.get(field) for key, field in _MEMORY.items()}


def _pressure(fd, name):
    data = _read(fd, name) or b""
    if data.startswith(b"some avg10=0.00 "):
        return 0.0
    match = _AVERAGE.search(data)
    if match and (value := float(match[1])) <= 100:
        return value
    return None


def _limits(fd):
    fields = (_read(fd, "cpu.max") or b"").split()
    quota = None
    if len(fields) == 2:
        budget, period = map(_number, fields)
        if budget and period:
            quota = budget / period
    return dict(current=_number(_read(fd, "memory.current")), high=_number(_read(fd, "memory.high")),
                limit=_number(_read(fd, "memory.max")), quota=quota)


def _label(path):
    leaf = path.rsplit("/", 1)[1]
    name = re.sub(r"\.(scope|service|slice)$", "", leaf)
    if name.startswith("app-"):
        name = re.sub(r"^app-(?:flatpak-|gnome-|kde-)?", "", name)
        name = re.sub(r"-(?:\d+|[a-fA-F0-9]{16,})$", "", name)
    return name.replace(r"\x2d", "-").replace(r"\x20", " ").strip() or leaf


def _rank(row):
    reason = row["reason"]
    return (-_PRIORITY[reason], -row["events"].get(reason, 0), -(row["pressure"] or 0),
            -row["path"].count("/"), row["path"], row["resource"])


class Constraints:
    def __init__(self, root=Path("/sys/fs/cgroup")):
        self.root = root
        self.clear()

    def clear(self):
        self._previous = {}
        self._time = None
        self.observed = 0
        self.partial = False

    def sample(self, now, paths):
        """Use adjacent samples for events. PSI is independently time-averaged by Linux."""
        if not isfinite(now):
            self.clear()
            return []
        elapsed = now - self._time if self._time is not None and now > self._time else None
        try:
            root = os.open(self.root, _DIRECTORY)
        except OSError:
            self.clear()
            return []
        rows, fresh, inherited = [], {}, {}
        self.observed = 0
        try:
            tree, self.partial, final = _tree(paths, self._previous)
            for path, fd in _walk(root, tree):
                if fd is None:
                    if path not in final:
                        self.partial = True
                    continue
                stat = os.fstat(fd)
                identity = (path, stat.st_dev, stat.st_ino)
                prior = self._previous.get(identity)
                ended = path in final
                children = inherited.pop(path, {})
                if ended and (not prior or not elapsed or
                              b"populated 0" not in (_read(fd, "cgroup.events") or b"").splitlines()):
                    # Don't read this group's counters. A verified child's
                    # event still contributes to every ancestor above it.
                    if children:
                        parent = inherited.setdefault(path.rpartition("/")[0], {})
                        for key, count in children.items():
                            parent[key] = parent.get(key, 0) + count
                    continue
                mem = _read(fd, "memory.events.local")
                local = mem is not None
                values = _memory_events(mem if local else _read(fd, "memory.events")).copy()
                count = _THROTTLED.search(_read(fd, "cpu.stat") or b"")
                values["throttled"] = int(count[1]) if count else None
                counters = (local, values)
                if ended:
                    # Only an event delta is new evidence. A lingering PSI
                    # average describes past work and must not renew a delay.
                    memory = cpu = disk = None
                else:
                    fresh[identity] = counters
                    memory = _pressure(fd, "memory.pressure")
                    cpu = _pressure(fd, "cpu.pressure")
                    disk = _pressure(fd, "io.pressure")
                    if (memory is not None or cpu is not None or disk is not None
                            or any(v is not None for v in values.values())):
                        self.observed += 1

                # Quiet groups still need a fresh baseline and must pass any
                # descendant events up to ancestors with hierarchical counters.
                if (not children and (not elapsed or prior is None or prior == counters)
                        and max(memory or 0, cpu or 0, disk or 0) < _MIN_PRESSURE):
                    continue

                was_local, previous = prior or (local, {})
                deltas = {}
                for key, current in values.items():
                    old = previous.get(key)
                    comparable = elapsed and (key == "throttled" or local == was_local)
                    deltas[key] = (current - old if comparable and current is not None
                                   and old is not None and current >= old else None)

                # memory.events includes descendants. Subtract the measured subtree
                # on older kernels without local counters, never sum it twice.
                parent = inherited.setdefault(path.rpartition("/")[0], {})
                for key in _MEMORY:
                    below = children.get(key, 0)
                    if not local and deltas[key] is not None:
                        deltas[key] = max(0, deltas[key] - below)
                    parent[key] = parent.get(key, 0) + below + (deltas[key] or 0)

                seconds = elapsed if any(v is not None for v in deltas.values()) else None
                limits = None
                for resource, pressure, keys in (("memory", memory, ("oomKill", "max", "high")),
                                                 ("cpu", cpu, ("throttled",)), ("disk", disk, ())):
                    reason = next((k for k in keys if deltas[k]), "pressure")
                    # PSI rolls up the waits of every child. A busy parent
                    # must not hide two independent stalled branches behind
                    # one broad task list. Keep explicit parent limits.
                    branches = children.get(resource, 0)
                    waiting = pressure is not None and pressure >= _MIN_PRESSURE
                    if branches or waiting or reason != "pressure":
                        parent[resource] = parent.get(resource, 0) + max(1, branches)
                    if reason == "pressure" and (not waiting or branches > 1):
                        continue
                    if limits is None:
                        limits = _limits(fd)
                        if ended:
                            limits["empty"] = True
                    rows.append(dict(path=path, name=_label(path), resource=resource, pressure=pressure,
                                     events=deltas, seconds=seconds, reason=reason, **limits))
        finally:
            os.close(root)
        self._previous, self._time = fresh, now
        self.partial = self.partial or self.observed < len(fresh)

        # PSI also includes descendants. Prefer one explanation along a shared
        # branch per resource, retaining independently measured local events.
        result = []
        for row in sorted(rows, key=_rank):
            path = row["path"]
            if row["reason"] == "pressure" and any(
                    other["resource"] == row["resource"] and
                    (other["path"].startswith(path + "/") or path.startswith(other["path"] + "/"))
                    for other in result):
                continue
            result.append(row)
            if len(result) == 5:
                break
        return result
