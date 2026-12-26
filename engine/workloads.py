"""Process samples from Linux procfs. Only individual, visible tasks are actionable."""

from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from heapq import nlargest
import os
from pathlib import Path
import pwd
import re
import signal
import time

from .constraints import Constraints
from .task_context import relationships, services, visible_processes

_PROC = Path("/proc")
_CGROUP = Path("/sys/fs/cgroup")
_BACKGROUND = "background"
_HZ = os.sysconf("SC_CLK_TCK")
_PAGE = os.sysconf("SC_PAGE_SIZE")
_PSS_LIMIT = 128
_PSS_SECONDS = 0.075
_GPU_CLIENTS = 96
_GPU_ANCESTORS = 96
_GPU_ROWS = 8
_HAS_PIDFD = hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal")
# Linux comm is commonly limited to 15 bytes.
_SESSION = {name[:15] for name in """
    systemd systemd-logind (sd-pam) dbus-daemon dbus-broker dbus-broker-launch
    hyprland hyprlock hypridle xwayland xorg sway niri kwin_wayland gnome-shell
    plasmashell quickshell qs waybar xdg-desktop-portal pipewire pipewire-pulse
    wireplumber polkit-agent-helper-1 hyprpolkitagent ssh-agent gpg-agent
""".split()}


@lru_cache(maxsize=256)
def _user(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except (KeyError, OSError):
        return str(uid)


def _file(directory, name):
    fd = os.open(name, os.O_RDONLY, dir_fd=directory)
    try:
        return os.read(fd, 65536)
    finally:
        os.close(fd)


def _text(value):
    return " ".join(str(value).split())[:512] if value is not None else ""


@dataclass(slots=True)
class _Process:
    pid: int
    start: int
    parent: int
    uid: int
    comm: bytes
    state: str
    threads: int
    memory: int
    ticks: int
    disk: int | None
    cgroup: str
    owned: bool
    cpu: float | None = None
    io: float | None = None
    age: float | None = None
    protected: bool = False

    @property
    def key(self):
        return f"{self.pid}:{self.start}"

    @property
    def name(self):
        return _text(self.comm.decode(errors="replace")) or str(self.pid)

    def actionable(self):
        return (_HAS_PIDFD and self.owned and not self.protected and self.pid > 1 and self.state not in "ZXx"
                and self.name.casefold()[:15] not in _SESSION)


def _field(data, key):
    begin = data.index(key) + len(key)
    return data[begin:data.index(b"\n", begin)]


def _status(directory):
    before, _, after = _file(directory, "stat").rpartition(b")")
    comm = before.split(b"(", 1)[1]
    # RSS is the last field we consume. Keep the rest of stat unsplit.
    fields = after.split(None, 22)
    # /status can contain many unrelated lines. Parse the identity field
    # without allocating a copy of every subsequent line for each PID.
    status = _file(directory, "status")
    ids = list(map(int, _field(status, b"\nUid:").split()))
    kernel_thread = int(fields[6]) & 0x200000  # PF_KTHREAD
    owned = ids[0] != 0 and not kernel_thread and ids == [os.getuid()] * 4
    return comm, fields, ids[0], owned


def _io_bytes(data):
    # Match whole keys. cancelled_write_bytes is a different counter.
    lines = b"\n" + data + b"\n"
    return int(_field(lines, b"\nread_bytes:")) + int(_field(lines, b"\nwrite_bytes:"))


def _read_process(pid, *, counters=True, scope=False, path=None, group_uid=None):
    # Reading relative to one directory descriptor prevents mixing recycled PIDs.
    directory = os.open(path or _PROC / str(pid), os.O_RDONLY | os.O_DIRECTORY)
    try:
        comm, fields, uid, owned = _status(directory)
        disk, cgroup = None, ""
        if counters:
            try:
                disk = _io_bytes(_file(directory, "io"))
            except (OSError, ValueError):
                pass
        if (counters or scope) and (group_uid is None or uid == group_uid):
            try:
                for line in _file(directory, "cgroup").splitlines():
                    if line.startswith(b"0::/"):
                        cgroup = os.fsdecode(line[3:])
            except OSError:
                pass
        return _Process(pid, int(fields[19]), int(fields[1]), uid, comm,
                        fields[0].decode(), int(fields[17]), int(fields[21]) * _PAGE,
                        int(fields[11]) + int(fields[12]), disk, cgroup, owned)
    finally:
        os.close(directory)


def _process_pss(process):
    """Count only a verified process's proportional resident bytes."""
    def matches(directory):
        comm, fields, uid, owned = _status(directory)
        return (owned and uid == process.uid and int(fields[19]) == process.start
                and comm == process.comm and fields[0] not in (b"X", b"x", b"Z"))

    try:
        directory = os.open(_PROC / str(process.pid), os.O_RDONLY | os.O_DIRECTORY)
        try:
            if not matches(directory):
                return None
            data = _file(directory, "smaps_rollup")
            if not matches(directory):
                return None
        finally:
            os.close(directory)
        for line in data.splitlines():
            if line.startswith(b"Pss:"):
                match = re.fullmatch(rb"Pss:\s+([0-9]{1,17})\s+kB", line)
                return int(match[1]) * 1024 if match else None
    except (OSError, ValueError, IndexError):
        pass
    return None


def _app_pss(processes):
    # The kernel's page walk can be costly. Prioritize large members and
    # stop starting new reads at the deadline. Never fill missing PSS with RSS.
    deadline = time.monotonic() + _PSS_SECONDS
    total = measured = 0
    processes.sort(key=lambda p: p.memory, reverse=True)
    for process in processes[:_PSS_LIMIT]:
        if time.monotonic() >= deadline:
            break
        size = _process_pss(process)
        if size is not None:
            measured += 1
            total += size
    return dict(bytes=total if measured else None, measured=measured, total=len(processes))


def _snapshot(group_uid=None):
    processes = {}
    with os.scandir(_PROC) as entries:
        for entry in entries:
            if entry.name.isdecimal():
                pid = int(entry.name)
                try:
                    processes[pid] = _read_process(pid, path=entry.path, group_uid=group_uid)
                except (OSError, ValueError, IndexError):
                    continue
    # The monitor and its launcher still belong in this user's readings.
    # Protect them from actions without changing who owns them.
    pid, seen = os.getpid(), set()
    while pid in processes and pid not in seen:
        seen.add(pid)
        processes[pid].protected = True
        pid = processes[pid].parent
    return processes


def _host_ticks():
    # The guest fields already contribute to user and nice.
    try:
        with (_PROC / "stat").open("rb") as stream:
            return sum(map(int, stream.readline().split()[1:9]))
    except (OSError, ValueError):
        return None


def _uptime():
    try:
        return float((_PROC / "uptime").read_bytes().split()[0])
    except (OSError, IndexError, ValueError):
        return None


@lru_cache(maxsize=512)
def _image_id(cgroup):
    match = re.search(r"/app\.slice/([^/]+)-appimage-[0-9]+\.scope$", cgroup)
    return _text(match[1].replace(r"\x2d", "-")) if match else ""


@lru_cache(maxsize=512)
def _app_scope(cgroup):
    """Return the grouping ID and, when meaningful, the app name."""
    if image := _image_id(cgroup):
        return image, image
    for part in reversed(cgroup.split("/")):
        if part.startswith("app-") and part.endswith((".scope", ".service")):
            unit = part[4:].rsplit(".", 1)[0]
            # uwsm prefixes the command with the desktop and appends a
            # random instance ID. A dash in the command is usually escaped.
            launch = re.fullmatch(r"[^-]+-(.+)[-@][a-fA-F0-9]{8}", unit)
            if launch:
                name = launch[1]
            else:
                name = re.sub(r"^(?:flatpak|gnome|kde)-", "", unit.split("@", 1)[0])
                name = re.sub(r"-(?:\d+|[a-f\d]{16,})$", "", name)
            name = _text(name.replace(r"\x2d", "-"))
            # Omarchy starts unrelated menu entries through gtk-launch.
            # Keep their unit IDs distinct, even if the processes share a name.
            return (part, "") if name == "gtk-launch" else (name, name)
    return "", ""


def _windows(supplied):
    windows, ids = {}, {}
    if isinstance(supplied, list):
        for item in supplied:
            if isinstance(item, dict) and isinstance(item.get("pid"), (int, float)):
                windows.setdefault(item["pid"], item)
                ids.setdefault(item["pid"], set()).add(_text(item.get("app")))
    for pid, apps in ids.items():
        if len(apps) > 1:
            # Switching visits the first window. For grouping, keep the
            # browser's own ID when Chromium adds web app IDs to the same
            # process. If there's no unique desktop ID, use the launch scope.
            desktop = [app for app in apps if not re.fullmatch(r"chrome-(?:.+__|[a-p]{32})-.+", app)]
            windows[pid] = dict(windows[pid], app=desktop[0] if len(desktop) == 1 else "")
    return windows


def _scope_apps(processes, windows):
    # Link a scope to a desktop ID only when its windows agree. Never assign
    # a sibling's window PID to a process that does not own that window.
    aliases, leaders, owners = {}, {}, {}
    for process in processes.values():
        window = windows.get(process.pid)
        if window is not None:
            owners[process.pid] = process.pid
        scope, name = _app_scope(process.cgroup)
        if not scope:
            continue
        key = process.uid, scope
        if window is not None:
            app = _text(window.get("app")).casefold() or None
            if aliases.setdefault(key, app) != app:
                aliases[key] = None
        if not name and process.comm != b"gtk-launch":
            # Use the oldest remaining member as the menu app's label.
            old = leaders.get(key)
            if old is None or (process.start, process.pid) < (old.start, old.pid):
                leaders[key] = process
    return aliases, leaders, owners


def _window(process, processes, owners):
    # Each chain is valid only for this filtered snapshot. Remember both hits
    # and misses so nested helpers don't repeatedly walk the same ancestors.
    if not owners:
        return None
    uid, path = process.uid, []
    while process and process.uid == uid:
        if process.pid in owners:
            owner = owners[process.pid]
            if owner is not None:
                for pid in path:
                    owners[pid] = owner
            return owner
        owners[process.pid] = None  # Also stops cycles.
        path.append(process.pid)
        parent = processes.get(process.parent)
        if parent and parent.start > process.start:
            break  # The original parent exited and its PID was reused.
        process = parent
    return None


def _app_context(process, processes, windows, scopes):
    aliases, leaders, owners = scopes
    owner = _window(process, processes, owners)
    leader = processes[owner] if owner else process
    desktop = _text(windows[owner].get("app")) if owner else ""
    scope, name = _app_scope(leader.cgroup)
    if not owner and not scope:
        return None, "", None
    key = process.uid, scope
    identity = desktop.casefold() or aliases.get(key) or scope.casefold() or leader.key
    return owner, desktop or name or leaders.get(key, leader).name, identity


def _total(rows, field):
    known = [row[field] for row in rows if row[field] is not None]
    if not known:
        return None
    return min(100, sum(known)) if field == "cpu" else sum(known)


def _app_label(name):
    """A readable label for the Apps list. Never use it as a grouping key."""
    label = re.sub(r"\.desktop$", "", name, flags=re.I) or name
    if label == "starbay.systems":
        return "Systems"
    if re.fullmatch(r"(?:org|com|net|io|dev)\.[^.]+\..+", label, re.I):
        label = label.rsplit(".", 1)[-1] or label
    if re.fullmatch(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)+", label):
        return " ".join(part.capitalize() for part in re.split("[-_]", label))
    return label


def _gpu_processes(pids, windows):
    """Resolve only graphics clients and short parent chains, never all of procfs."""
    processes, seen, other_users = {}, set(), set()
    pending = set(pids)
    budget = len(pending) + _GPU_ANCESTORS
    for _ in range(13):  # Clients, then at most twelve generations of parents.
        if not pending:
            break
        parents = set()
        for pid in pending:
            if len(seen) >= budget:
                return processes, True, other_users
            seen.add(pid)
            try:
                process = _read_process(pid, counters=False, scope=True)
            except (OSError, ValueError, IndexError):
                continue
            if process.state in "ZXx":
                continue
            if not process.owned:
                # Only a card client counts here. An app may have a system
                # service as an ancestor without that service using this GPU.
                if pid in pids and process.uid != os.getuid():
                    other_users.add(pid)
                continue
            processes[pid] = process
            scope, name = _app_scope(process.cgroup)
            if (windows or (scope and not name)) and pid not in windows and process.parent > 1:
                parents.add(process.parent)
        pending = parents - seen
    return processes, bool(pending), other_users


def gpu_groups(readings, windows):
    """Summarize one card's measured clients without creating a task listing."""
    if not isinstance(readings, dict):
        return dict(rows=[], partial=True)
    clients = {}
    for pid, counts in readings.items():
        if type(pid) is not int or pid <= 1 or not isinstance(counts, dict):
            continue
        memory, activity = counts.get("memory"), counts.get("activity")
        if type(memory) is not int or not 0 <= memory < 2**64 - 1:
            memory = None
        if type(activity) not in (int, float) or not 0 <= activity <= 100:
            activity = None
        if memory is not None or activity is not None:
            clients[pid] = memory, activity

    # In an exceptionally busy system prefer the largest measurable clients.
    if len(clients) > _GPU_CLIENTS:
        largest = sorted(clients, key=lambda pid: (clients[pid][0] is None, -(clients[pid][0] or 0),
                                                   -(clients[pid][1] or 0)))
        clients = {pid: clients[pid] for pid in largest[:_GPU_CLIENTS]}
    windows = _windows(windows)
    processes, limited, other_users = _gpu_processes(clients, windows)
    partial = limited or len(clients) != len(readings)
    for pid in clients:
        if pid in other_users:
            continue
        process = processes.get(pid)
        if process:
            try:
                fresh = _read_process(pid, counters=False)
                if (fresh.owned and fresh.start == process.start and fresh.comm == process.comm
                        and fresh.uid == process.uid and fresh.state not in "ZXx"):
                    continue
            except (OSError, ValueError, IndexError):
                pass
            del processes[pid]
        partial = True

    scopes = _scope_apps(processes, windows)
    groups = {}
    for pid, (memory, activity) in clients.items():
        if pid not in processes:
            continue
        process = processes[pid]
        owner, app, identity = _app_context(process, processes, windows, scopes)
        name = _app_label(app) if app else process.name
        if not name or name == str(owner or pid):
            partial = True
            continue
        # A process name alone does not establish that two clients are related.
        row = groups.setdefault(identity or (pid, process.start),
                                dict(name=name, members=0, memory=None, activity=None, partial=False))
        if owner:
            row["name"] = name
        row["members"] += 1
        if memory is None:
            row["partial"] = partial = True
        else:
            row["memory"] = (row["memory"] or 0) + memory
        # Busy intervals can overlap. Only the busiest member's sample is meaningful.
        if activity is not None and (row["activity"] is None or activity > row["activity"]):
            row["activity"] = activity

    rows = sorted(groups.values(), key=lambda r: (r["memory"] is None, -(r["memory"] or 0),
                                                 -(r["activity"] or 0), r["name"].casefold()))
    report = dict(rows=rows[:_GPU_ROWS], partial=partial)
    if len(rows) > _GPU_ROWS:
        report["total"] = len(rows)
    if other_users:
        report["otherUsers"] = True
    return report


def _group(key, members, label=None):
    # A change in procfs scan order must not switch an app's title or window.
    row = members[0]
    if key != _BACKGROUND and len(members) > 1:
        for item in members:
            owner = item["windowPid"]
            if owner and (not row["windowPid"] or owner < row["windowPid"]):
                row = item
    group = dict(row, key=key, pid=None, group=True, child=False, members=len(members),
                 name=row["app"] if row["windowPid"] else label or row["app"],
                 canEnd=False, state="", age=None,
                 **{field: _total(members, field) for field in ("cpu", "memory", "io", "threads")})
    if key == _BACKGROUND:
        group.update(name="Background tasks", user="", uid=None, windowPid=None)
    else:
        group["displayName"] = _app_label(group["name"])
    return group


def _window_owners(members, windows, app, processes):
    """Identify actual window owners, never descendants or scope aliases."""
    owners = {row["windowPid"] for row in members if row["windowPid"] is not None}
    if not owners or not app or not isinstance(windows, list):
        return []
    for window in windows:
        if not isinstance(window, dict):
            continue
        pid = window.get("pid")
        if isinstance(pid, (float, int)) and pid in owners:
            if type(pid) is not int or window.get("app") != app:
                return []
        elif _text(window.get("app")).casefold() == app.casefold():
            return []  # Another process also owns a window with this app ID.
    result = [dict(pid=row["pid"], key=row["key"], app=app) for row in members
              if row["pid"] in owners and processes[row["pid"]].actionable()]
    # One protected, missing or ambiguous owner disables the entire request.
    return sorted(result, key=lambda owner: owner["pid"]) if len(result) == len(owners) else []


def _cgroup_facts(path):
    if not path.startswith("/") or ".." in path.split("/"):
        return []
    directory = _CGROUP / path.lstrip("/")
    facts, limits = [], []
    try:
        current = int((directory / "memory.current").read_text())
        facts.append(["Cgroup memory", current, "B"])
    except (OSError, ValueError):
        pass
    level = directory
    while level != _CGROUP:
        try:
            limits.append(int((level / "memory.max").read_text()))
        except (OSError, ValueError):
            pass
        level = level.parent
    if limits:
        facts.append(["Memory limit", min(limits), "B"])
    try:
        for line in (directory / "memory.pressure").read_text().splitlines():
            if line.startswith("some avg10="):
                facts.append(["Memory pressure (10 s)", float(line.split()[1][6:]), "%"])
    except (OSError, ValueError, IndexError):
        pass
    return facts


def _number(value, default):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


class Workloads:
    def __init__(self):
        self.constraints = Constraints(_CGROUP)
        self.clear()

    def clear(self):
        self._startup = self._login_items = None
        self._processes = {}
        self._listing = None
        self._visible = {}
        self._facts = {}
        self._pss = {}
        self._now = self._ticks = None
        self.constraints.clear()

    def poll(self, now, query):
        self.constraints.clear()
        if query.get("mode") == "startup":
            # A sign-in inventory doesn't need window titles, process scans,
            # disk counters or a target that could still receive a signal.
            if self._startup is None:
                from .startup import Startup
                self.clear()
                self._startup = Startup()
            self._login_items = self._startup.sample(now)
            return self.view(query)
        self._startup = self._login_items = None
        self._sample(now)
        return self.view(query)

    def app_leaders(self, now, windows):
        """Show only the busiest named apps for this user's resource graphs."""
        self.constraints.clear()
        self._sample(now)
        apps, _ = self._rows(dict(mode="apps", mine=True, windows=windows), leaders_only=True)
        leaders = {}
        for field in ("cpu", "memory", "io"):
            top = max(apps, key=lambda row: row[field] or 0, default=None)
            if top and (top[field] or 0) > 0:
                leaders[field] = dict(name=top["displayName"], value=top[field])
        return leaders

    def inspect(self, now):
        """Keep only anonymous counts, the busiest processes and measured constraints."""
        # Rank every process. Only this user's groups contribute limits.
        user = os.getuid()
        self._sample(now, group_uid=user)
        items = self._processes.values()
        paths = dict.fromkeys(p.cgroup for p in items if p.uid == user and p.cgroup)
        constraints = self.constraints.sample(now, paths)
        busiest = {}
        for field in ("cpu", "memory", "io"):
            # Keep only three candidates, and use PID to break ties consistently
            # even if procfs returns the entries in a different order.
            active = (p for p in items if (getattr(p, field) or 0) > 0)
            top = nlargest(3, active, key=lambda p: (getattr(p, field), -p.pid))
            busiest[field] = [dict(key=p.key, name=p.name, pid=p.pid, value=getattr(p, field)) for p in top]
        # Graph history only needs the single highest reading.
        leaders = {field: rows[0] for field, rows in busiest.items() if rows}
        return dict(leaders=leaders, busiest=busiest, constraints=constraints, count=len(items),
                    observed=self.constraints.observed, partial=self.constraints.partial)

    def _sample(self, now, group_uid=None):
        processes, ticks, uptime = _snapshot(group_uid), _host_ticks(), _uptime()
        elapsed = now - self._now if self._now is not None else 0
        capacity = ticks - self._ticks if ticks is not None and self._ticks is not None else 0
        for pid, process in processes.items():
            if uptime is not None:
                process.age = max(0, uptime - process.start / _HZ)
            old = self._processes.get(pid)
            if old is None or old.start != process.start or elapsed <= 0:
                continue
            if capacity > 0 and process.ticks >= old.ticks:
                process.cpu = min(100, (process.ticks - old.ticks) * 100 / capacity)
            if process.disk is not None and old.disk is not None and process.disk >= old.disk:
                process.io = (process.disk - old.disk) / elapsed
        self._processes, self._now, self._ticks = processes, now, ticks
        self._listing = None
        self._visible = {}
        self._facts.clear()
        self._pss.clear()

    def _rows(self, query, *, leaders_only=False):
        windows = _windows(query.get("windows"))
        apps = query.get("mode") == "apps"
        # A window and its descendants share the same display metadata.
        captions = {} if leaders_only else {
            pid: (_text(window.get("workspace")), _text(window.get("title"))) for pid, window in windows.items()
        }
        search = bool(_text(query.get("search")))
        expanded = query.get("expanded")
        processes = visible_processes(self._processes, mine=query.get("mine"), scope=query.get("scope"))
        roots, groups, labels = [], {}, {}
        scopes = _scope_apps(processes, windows)
        for process in processes.values():
            owner, app, identity = _app_context(process, processes, windows, scopes)
            background = apps and not (owner or app)
            key = None
            if apps:
                key = _BACKGROUND if background else f"app:{process.uid}:{identity}"
            if leaders_only:
                # A blank process name falls back to its PID in the task list.
                if background or (owner is not None and app == str(owner)):
                    continue
                row = dict(cpu=process.cpu, memory=process.memory, io=process.io, threads=process.threads,
                           windowPid=owner, app=app)
            else:
                # Sorting needs a name, but only for processes that can appear
                # in this listing. A search can match any collapsed child.
                workspace, title = captions.get(owner, ("", ""))
                row = dict(cpu=process.cpu, memory=process.memory, io=process.io, threads=process.threads,
                           windowPid=owner, app=app, key=process.key, pid=process.pid, uid=process.uid,
                           group=False, child=apps, members=1, background=background, workspace=workspace,
                           title=title)
                if not apps or search or expanded == key:
                    row["name"] = process.name
                if search:
                    row["user"] = _user(process.uid)
            if not apps:
                roots.append(row)
                continue
            groups.setdefault(key, []).append(row)
            if background:
                continue
            # An AppImage launcher and its actual app can occupy separate
            # scopes. Use the app scope leader for spelling, never for identity.
            if not owner and process.cgroup.endswith(f"-{process.pid}.scope"):
                parent = processes.get(process.parent)
                if (parent and parent.uid == process.uid and parent.start <= process.start
                        and parent.cgroup.endswith(f"-appimage-{parent.pid}.scope")
                        and _image_id(parent.cgroup) == app and not _image_id(process.cgroup)):
                    labels[key] = process.name
        for key, members in groups.items():
            group = _group(key, members, labels.get(key))
            if not leaders_only and key != _BACKGROUND:
                group["user"] = _user(group["uid"])
            roots.append(group)

        return roots, groups

    def _build_listing(self, query):
        roots, groups = self._rows(query)
        field = query.get("sort")
        if field not in ("cpu", "memory", "io", "name", "pid"):
            field = "cpu"
        asc = query.get("asc", field in ("name", "pid"))
        search = _text(query.get("search")).casefold()

        def matches(row):
            return any(search in str(row[k]).casefold() for k in
                       ("pid", "name", "displayName", "user", "title", "app", "workspace") if row.get(k) is not None)

        def name(row):
            return row.get("displayName", row["name"]).casefold()

        def ordered(items):
            items = sorted(items, key=lambda r: (name(r), r["key"]))
            items.sort(key=name if field == "name" else lambda r: r[field] or 0, reverse=not asc)
            items.sort(key=lambda r: r[field] is None)
            return items

        # Keep off-page and collapsed selections inspectable, but never actionable.
        rows, by_key = [], {}
        roots = ordered(roots)
        if _BACKGROUND in groups:
            roots.sort(key=lambda row: row["background"])
        for row in roots:
            children = groups.get(row["key"], ())
            by_key[row["key"]] = row
            for child in children:
                by_key[child["key"]] = child
            if search and row["background"]:
                # A search presents only matching tasks, without a second
                # expansion state or the combined totals for unrelated work.
                for child in children:
                    child["child"] = False
                rows.extend(ordered(child for child in children if matches(child)))
                continue
            if search and not (matches(row) or any(map(matches, children))):
                continue
            rows.append(row)
            if children and query.get("expanded") == row["key"]:
                rows.extend(ordered(children))
        return rows, groups, by_key, {row["key"]: index for index, row in enumerate(rows)}

    def _complete_row(self, row):
        # Fill in a process once per listing, when a page or selection needs
        # it. Visibility and signal authorization are still checked per view.
        process = self._processes[row["pid"]]
        if "name" not in row:
            row["name"] = process.name
        if "user" not in row:
            row["user"] = _user(process.uid)
        row.update(state=process.state, age=process.age, canEnd=process.actionable())

    def view(self, query):
        """Reuse one ordered listing while moving through the latest sample."""
        if query.get("mode") in ("services", "startup"):
            self._visible = {}
            result = dict(rows=[], count=0, offset=0)
            if query["mode"] == "startup":
                result["startup"] = self._login_items
            else:
                result["services"] = services(self._processes, mine=query.get("mine"),
                                              scope=query.get("scope"), limit=32,
                                              search=_text(query.get("search")))
            return result
        fields = ("mode", "windows", "mine", "scope", "search", "sort", "asc", "expanded")
        options = {key: query[key] for key in fields if key in query}
        if self._listing is None or self._listing[0] != options:
            # Keep the window metadata independent of later edits by the caller.
            self._listing = deepcopy(options), self._build_listing(options)
        rows, groups, by_key, positions = self._listing[1]

        limit = min(200, max(1, _number(query.get("limit"), 50)))
        offset = max(0, _number(query.get("offset"), 0))
        if offset >= len(rows):
            offset = max(0, len(rows) - 1) // limit * limit
        page, visible, processes = [], {}, self._processes
        for row in rows[offset:offset + limit]:
            if "canEnd" not in row:
                self._complete_row(row)
            visible[row["key"]] = processes[row["pid"]] if row["canEnd"] else None
            page.append(row.copy())
        self._visible = visible
        result = dict(rows=page, count=len(rows), offset=offset)
        if page and page[0]["child"]:
            result["parent"] = by_key[query["expanded"]].copy()
            result["parentOffset"] = positions[query["expanded"]] // limit * limit
        key = query.get("selected")
        if isinstance(key, str) and key in by_key:
            selected = by_key[key]
            if "canEnd" not in selected:
                self._complete_row(selected)
            result["detail"] = self._detail(selected, groups, query)
            if key not in self._visible:
                if key in positions:
                    result["selectedOffset"] = positions[key] // limit * limit
                elif selected["child"]:
                    # A window change can move a process into a collapsed group.
                    # Only search for its parent on this uncommon path, and never
                    # direct the UI to a group excluded by the current filter.
                    for parent, members in groups.items():
                        if parent in positions and any(member is selected for member in members):
                            result["selectedParent"] = parent
                            break
        return result

    def _detail(self, selected, groups, query):
        frozen = query.get("frozen", False)
        visible = selected["key"] in self._visible
        detail = dict(selected, visible=visible, canEnd=visible and selected["canEnd"],
                      canMeasureMemory=False, windowOwners=[])
        facts = [["Threads", selected["threads"], ""]]
        if selected["uid"] is not None:
            facts.append(["User ID", selected["uid"], ""])
        if selected["group"] and selected["background"]:
            paths = set()
        elif selected["group"]:
            members = groups[selected["key"]]
            paths = {self._processes[r["pid"]].cgroup for r in members}
            if visible and selected["uid"] == os.getuid() != 0:
                if not frozen and not query.get("scope"):
                    detail["windowOwners"] = _window_owners(members, query.get("windows"), selected["app"],
                                                            self._processes)
                detail["canMeasureMemory"] = True
                if query.get("pss") == selected["key"]:
                    # Window metadata can regroup processes within one snapshot.
                    pids = tuple(row["pid"] for row in members)
                    if pids not in self._pss and not frozen:
                        self._pss[pids] = _app_pss([self._processes[pid] for pid in pids])
                    if pids in self._pss:
                        detail["pss"] = self._pss[pids].copy()
        else:
            process = self._processes[selected["pid"]]
            paths = {process.cgroup}
            facts.insert(0, ["State", process.state, ""])
            if process.age is not None:
                facts.append(["Age", process.age, "s"])
            if visible:
                detail["relations"] = relationships(self._processes, selected["key"],
                                                     mine=query.get("mine"), scope=query.get("scope"))
            if not query.get("mine") and not query.get("scope") and not detail.get("relations", {}).get("parent"):
                facts.append(["Parent PID", process.parent, ""])
        if len(paths) == 1:
            path = paths.pop()
            if path not in self._facts and not frozen:
                self._facts[path] = _cgroup_facts(path)
            facts.extend(self._facts.get(path, ()))
        detail["facts"] = facts
        return detail

    def signal(self, key, force):
        if not isinstance(key, str) or key not in self._visible:
            return "missing"
        process = self._visible[key]
        if not process or not process.actionable() or not isinstance(force, bool):
            return "denied"
        try:
            # Pin the PID before rechecking its identity. Never fall back to kill(pid).
            fd = os.pidfd_open(process.pid)
            try:
                fresh = _read_process(process.pid, counters=False)
                if (fresh.start, fresh.uid, fresh.comm) != (process.start, process.uid, process.comm):
                    return "missing"
                if not fresh.actionable():
                    return "denied"
                signal.pidfd_send_signal(fd, signal.SIGKILL if force else signal.SIGTERM)
            finally:
                os.close(fd)
        except (FileNotFoundError, ProcessLookupError, ValueError, IndexError):
            return "missing"
        except OSError:
            return "denied"
        return "sent"
