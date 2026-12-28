"""Process samples from Linux procfs. Only individual, visible tasks are actionable."""

from copy import deepcopy
from dataclasses import dataclass
import errno
from functools import lru_cache
from heapq import nlargest
import os
from pathlib import Path
import pwd
import re
import signal
import time

from . import process_reader
from .constraints import Constraints
from .task_context import relationships, services, visible_processes

_LINUX_PROC = _PROC = Path("/proc")
_CGROUP = Path("/sys/fs/cgroup")
_BACKGROUND = "background"
_HZ = os.sysconf("SC_CLK_TCK")
_PAGE = process_reader.PAGE_SIZE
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
        return os.read(fd, 4096 if name in (b"stat", b"io") else 65536)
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
    stat = process_reader.Stat(_file(directory, b"stat"))
    # /status can contain many unrelated lines. Parse the identity field
    # without allocating a copy of every subsequent line for each PID.
    status = _file(directory, "status")
    ids = list(map(int, _field(status, b"\nUid:").split()))
    return stat, ids[0], process_reader.owned(ids[0], ids == [ids[0]] * 4, os.getuid(), stat.kernel)


def _io_bytes(data):
    # Match whole keys. cancelled_write_bytes is a different counter.
    lines = b"\n" + data + b"\n"
    return int(_field(lines, b"\nread_bytes:")) + int(_field(lines, b"\nwrite_bytes:"))


def _cgroup(directory, *, retry_emfile=False):
    try:
        for line in _file(directory, "cgroup").splitlines():
            if line.startswith(b"0::/"):
                return os.fsdecode(line[3:])
    except OSError as error:
        if retry_emfile and error.errno == errno.EMFILE:
            raise
    return ""


def _shared_group(directory, group, groups, candidates):
    # Many groups have just one member. Wait until a second process needs
    # the path before checking its kernel ID. Only share a verified path
    # within this scan, since a group can move or be renamed at any time.
    if group and (path := candidates.get(group)):
        try:
            if os.stat(os.fspath(_CGROUP) + path, follow_symlinks=False).st_ino == group:
                groups[group] = path
                return path
        except OSError as error:
            if error.errno == errno.EMFILE:
                raise
    path = _cgroup(directory, retry_emfile=True)
    if group and path and ".." not in path.split("/"):
        candidates[group] = path
    return path


def _read_pinned(pid, reader, user, group_uid, groups, candidates):
    directory = reader.directory
    stat, uid, owned, group = reader.sample(pid, user, _file(directory, b"stat"))
    last = reader.previous
    disk, cgroup = None, ""
    # A denial is never cached. Only skip parsing when the current read
    # exactly matches the bytes that supplied the previous disk total.
    if uid == user or os.access("io", os.R_OK, dir_fd=directory, effective_ids=True):
        try:
            data = _file(directory, b"io")
            if last is not None and data == reader.io_data:
                disk = last.disk
            else:
                disk = _io_bytes(data)
                reader.io_data = data
        except (OSError, ValueError) as error:
            if isinstance(error, OSError) and error.errno == errno.EMFILE:
                raise
    if disk is None:
        reader.io_data = None
    if group_uid is None or uid == group_uid:
        if not group or (cgroup := groups.get(group)) is None:
            cgroup = _shared_group(directory, group, groups, candidates)
    # sample() has already invalidated the record on a stat, identity or
    # credential change. The ancestor walk needs an unprotected record.
    if last is not None and disk == last.disk and cgroup == last.cgroup and not last.protected:
        return last
    reader.previous = _Process(pid, stat.start, stat.parent, uid, stat.comm, stat.state, stat.threads,
                               stat.memory, stat.ticks, disk, cgroup, owned)
    return reader.previous


def _read_process(pid, *, counters=True, scope=False, path=None, group_uid=None, retry_emfile=False):
    # A single directory descriptor prevents mixing recycled PIDs.
    directory = os.open(path or _PROC / str(pid), os.O_RDONLY | os.O_DIRECTORY)
    try:
        stat, uid, owned = _status(directory)
        disk, cgroup = None, ""
        if counters:
            try:
                disk = _io_bytes(_file(directory, b"io"))
            except (OSError, ValueError) as error:
                if retry_emfile and isinstance(error, OSError) and error.errno == errno.EMFILE:
                    raise
        if (counters or (scope and owned)) and (group_uid is None or uid == group_uid):
            cgroup = _cgroup(directory, retry_emfile=retry_emfile)
        return _Process(pid, stat.start, stat.parent, uid, stat.comm, stat.state, stat.threads,
                        stat.memory, stat.ticks, disk, cgroup, owned)
    finally:
        os.close(directory)


def _process_pss(process):
    """Count only a verified process's proportional resident bytes."""
    def matches(directory):
        stat, uid, owned = _status(directory)
        return (owned and uid == process.uid and stat.start == process.start
                and stat.comm == process.comm and stat.state not in ("X", "x", "Z"))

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


def _close_readers(readers):
    for reader in readers.values():
        reader.close()
    readers.clear()


def _snapshot(group_uid=None, readers=None, limit=0):
    processes, groups, candidates = {}, {}, {}
    user = os.getuid()
    # Pinned readers only need the PID. Build paths for new or uncached
    # tasks and release the enumeration descriptor before opening any files.
    root = os.fsencode(_PROC) + b"/"
    for name in os.listdir(root):
        if not name.isdigit():
            continue
        pid = int(name)
        if limit:
            try:
                reader = readers.get(pid)
                temporary = False
                if reader is None:
                    reader = process_reader.ProcessFiles(pid, root + name)
                    temporary = len(readers) >= limit
                    if not temporary:
                        readers[pid] = reader
                # Beyond the cache limit, use the same fresh identity and
                # shared group lookup but hold the pair for just this PID.
                try:
                    processes[pid] = _read_pinned(pid, reader, user, group_uid, groups, candidates)
                finally:
                    if temporary:
                        reader.close()
                continue
            except (OSError, ValueError, IndexError) as error:
                if isinstance(error, OSError) and error.errno == errno.EMFILE:
                    raise
                # The old process may have exited and the number may
                # already be back in use. Retry from a fresh directory.
                if failed := readers.pop(pid, None):
                    failed.close()
        try:
            processes[pid] = _read_process(pid, path=root + name, group_uid=group_uid, retry_emfile=bool(limit))
        except (OSError, ValueError, IndexError) as error:
            if limit and isinstance(error, OSError) and error.errno == errno.EMFILE:
                raise
    if readers:
        for pid in tuple(readers):
            if pid not in processes:
                readers.pop(pid).close()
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
        with (_PROC / "stat").open("rb", buffering=4096) as stream:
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


def _app_context(process, processes, windows, scopes, contexts=None):
    aliases, leaders, owners = scopes
    owner = _window(process, processes, owners)
    # Descendants of the same window share its name and identity. This
    # cache is only valid for the current filtered snapshot and window list.
    if owner and contexts is not None and owner in contexts:
        return contexts[owner]
    leader = processes[owner] if owner else process
    desktop = _text(windows[owner].get("app")) if owner else ""
    scope, name = _app_scope(leader.cgroup)
    if not owner and not scope:
        return None, "", None
    key = process.uid, scope
    identity = desktop.casefold() or aliases.get(key) or scope.casefold() or leader.key
    context = owner, desktop or name or leaders.get(key, leader).name, identity
    if owner and contexts is not None:
        contexts[owner] = context
    return context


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


@dataclass(slots=True)
class _Member:
    process: _Process
    owner: int | None
    app: str
    caption: tuple
    parent: str | None = None
    name: str = ""

    def row(self):
        """Text shared by search and display. Leave collapsed members unformatted."""
        if not self.name:
            self.name = self.process.name
        return self.name, _user(self.process.uid), self.app, *self.caption

    def matches(self, search):
        name, user, app, workspace, title = self.row()
        return (search in name.casefold() or search in str(self.process.pid) or search in user.casefold()
                or search in app.casefold() or search in workspace.casefold() or search in title.casefold())

    def order(self):
        if not self.name:
            self.name = self.process.name
        return self.name.casefold(), self.process.key


def _group(key, members, label=None):
    # A change in procfs scan order must not switch an app's title or window.
    leader = members[0]
    memory = threads = 0
    cpu, io = [], []
    for member in members:
        member.parent = key  # Share one group key, also for collapsed selections.
        if member.owner and (not leader.owner or member.owner < leader.owner):
            leader = member
        p = member.process
        memory += p.memory
        threads += p.threads
        if p.cpu is not None:
            cpu.append(p.cpu)
        if p.io is not None:
            io.append(p.io)
    workspace, title = leader.caption
    group = dict(key=key, pid=None, group=True, child=False, members=len(members), background=key == _BACKGROUND,
                 app=leader.app, windowPid=leader.owner, workspace=workspace, title=title, uid=leader.process.uid,
                 name=leader.app if leader.owner else label or leader.app, canEnd=False, state="", age=None,
                 memory=memory, threads=threads, cpu=min(100, sum(cpu)) if cpu else None, io=sum(io) if io else None)
    if key == _BACKGROUND:
        group.update(name="Background tasks", user="", uid=None, windowPid=None)
    else:
        group["displayName"] = _app_label(group["name"])
    return group


def _window_owners(members, windows, app):
    """Identify actual window owners, never descendants or scope aliases."""
    owners = {m.owner for m in members if m.owner is not None}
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
    result = [dict(pid=m.process.pid, key=m.process.key, app=app) for m in members
              if m.process.pid in owners and m.process.actionable()]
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


class _Listing:
    """One filtered sample, with just the latest ordering and rendered rows."""

    def __init__(self, filters, roots, groups, members):
        self.filters = filters
        self.roots = roots
        self.groups = groups
        self.members = members
        self.order = None
        self.search = ""
        self.matches = groups
        self.relations = {}

    @staticmethod
    def remember(cache, key, value):
        # Back-and-forth navigation needs only two pages or selections.
        if len(cache) == 2:
            del cache[next(iter(cache))]
        cache[key] = value

    def related(self, processes, key):
        # Finding the children can visit the whole snapshot. Cache the
        # read-only links for this selection, never the action or visibility.
        if key not in self.relations:
            links = relationships(processes, key, mine=self.filters.get("mine"), scope=self.filters.get("scope"))
            self.remember(self.relations, key, links)
        return deepcopy(self.relations[key])

    def _matching_groups(self, search):
        if not search:
            return self.groups
        # Refining a search can only narrow the previous matches. Keep a
        # whole app if any member matches, but filter background tasks singly.
        candidates = self.matches if self.search in search else self.groups
        matches = {}
        fields = ("name", "displayName", "user", "title", "app", "workspace")
        for key, members in candidates.items():
            group = self.roots[key]
            if group["background"]:
                if found := [m for m in members if m.matches(search)]:
                    matches[key] = found
            elif any(search in group[k].casefold() for k in fields) or any(m.matches(search) for m in members):
                matches[key] = members
        return matches

    def arrange(self, query):
        field = query.get("sort")
        if field not in ("cpu", "memory", "io", "name", "pid"):
            field = "cpu"
        asc = bool(query.get("asc", field in ("name", "pid")))
        search = _text(query.get("search")).casefold()
        expanded = query.get("expanded")
        if not isinstance(expanded, str):
            expanded = None
        order = field, asc, search, expanded
        if self.order == order:
            return

        # A column change keeps the same members and tie order. There can
        # be an expanded app and matching background tasks on the same page.
        if not self.order or self.order[2:] != (search, expanded):
            self.by_name = {}

        def ordered(members, group=None):
            if field == "pid":
                return sorted(members, key=lambda m: m.process.pid, reverse=not asc)
            # Stable ties always use ascending name and then the full text
            # key, even when the primary value is descending.
            if group not in self.by_name:
                self.by_name[group] = sorted(members, key=_Member.order)
            items = self.by_name[group]
            if field == "name":
                return items if asc else sorted(items, key=lambda m: m.name.casefold(), reverse=True)
            # Measured counters are nonnegative. Unknowns go last in
            # either direction, after measured zeros.
            missing = float("inf") if asc else float("-inf")

            def reading(member):
                value = getattr(member.process, field)
                return missing if value is None else value

            return sorted(items, key=reading, reverse=not asc)

        def name(group):
            return group.get("displayName", group["name"]).casefold()

        if not self.groups:
            members = self.members.values()
            if search:
                # Extending a substring can only narrow this snapshot's
                # results. The previous rows include every page.
                if self.order and self.search and self.search in search:
                    members = self.rows
                if not self.order or self.search != search:
                    members = (m for m in members if m.matches(search))
            rows = ordered(members)
        else:
            if self.search != search:
                self.matches = self._matching_groups(search)
            roots = (self.roots[k] for k in self.matches) if search else self.roots.values()
            roots = sorted(roots, key=lambda r: (name(r), r["key"]))
            roots.sort(key=name if field == "name" else lambda r: r[field] or 0, reverse=not asc)
            roots.sort(key=lambda r: (r["background"], r[field] is None))
            rows = []
            for group in roots:
                key = group["key"]
                members = self.matches[key]
                if search and group["background"]:
                    rows.extend(ordered(members, key))
                    continue
                rows.append(group)
                if key == expanded:
                    rows.extend(ordered(members, key))
        self.rows = rows
        self.positions = {item.process.pid if isinstance(item, _Member) else item["key"]: index
                          for index, item in enumerate(rows)}
        self.pages = {}
        self.search = search
        self.order = order

    def selected(self, key):
        if isinstance(key, str):
            if key in self.roots:
                return self.roots[key]
            # The index covers filtered members only. Always check the start
            # tick as well, including for off-page and collapsed selections.
            pid = _number(key.partition(":")[0], None)
            if pid is None:
                return None
            if pid in self.positions:
                member = self.rows[self.positions[pid]]
            else:
                # Only the first selection outside the ordered rows needs a
                # reverse lookup for collapsed groups in this sample.
                if self.groups and not self.members:
                    self.members = {m.process.pid: m for group in self.groups.values() for m in group}
                member = self.members.get(pid)
            if member and member.process.key == key:
                return member
        return None


def _busiest(readings):
    # A snapshot has one entry per PID. Break ties by the smaller PID,
    # regardless of the order procfs returned the entries.
    return [dict(key=p.key, name=p.name, pid=p.pid, value=value)
            for value, _, p in nlargest(3, readings)]


class Workloads:
    def __init__(self):
        self.constraints = Constraints(_CGROUP)
        self._readers = {}
        self.clear()

    def release_readers(self):
        """Release live handles while keeping the last sample available for browsing."""
        _close_readers(self._readers)
        self._capacity = None

    def clear(self):
        self.release_readers()
        self._startup = self._login_items = None
        self._processes = {}
        self._listing = None
        self._visible = {}
        self._facts = {}
        self._pss = {}
        self._now = self._ticks = self._uptime = None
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
        self._sample(now)
        return self.view(query)

    def app_leaders(self, now, windows):
        """Show only the busiest named apps for this user's resource graphs."""
        self.constraints.clear()
        self._sample(now, group_uid=os.getuid())
        roots, _, _ = self._rows(dict(mode="apps", mine=True, windows=windows), leaders_only=True)
        apps = roots.values()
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
        busiest = dict(
            cpu=_busiest((p.cpu, -p.pid, p) for p in items if (p.cpu or 0) > 0),
            memory=_busiest((p.memory, -p.pid, p) for p in items if (p.memory or 0) > 0),
            io=_busiest((p.io, -p.pid, p) for p in items if (p.io or 0) > 0),
        )
        # Graph history only needs the single highest reading.
        leaders = {field: rows[0] for field, rows in busiest.items() if rows}
        return dict(leaders=leaders, busiest=busiest, constraints=constraints, count=len(items),
                    observed=self.constraints.observed, partial=self.constraints.partial)

    def _scan(self, group_uid):
        # A missing GET_INFO or a small descriptor budget still allows actions
        # on a local mount. An unverified PID must never identify an action target.
        if not process_reader.local_pids(_PROC):
            self.release_readers()
            processes = _snapshot(group_uid)
            for process in processes.values():
                process.protected = True
            return processes
        if self._capacity is None:
            self._capacity = process_reader.capacity() if _PROC == _LINUX_PROC else 0
        if self._capacity:
            try:
                return _snapshot(group_uid, self._readers, self._capacity)
            except OSError as error:
                if error.errno != errno.EMFILE:
                    raise
                # Even an uncached task can run out of descriptors while we
                # hold other tasks open. Retry once without the stale budget.
                self.release_readers()
        return _snapshot(group_uid)

    def _sample(self, now, group_uid=None):
        self._startup = self._login_items = None
        processes = self._scan(group_uid)
        ticks, self._uptime = _host_ticks(), _uptime()
        elapsed = now - self._now if self._now is not None else 0
        capacity = ticks - self._ticks if ticks is not None and self._ticks is not None else 0
        same_cpu = 0.0 if elapsed > 0 and capacity > 0 else None
        same_io = 0.0 if elapsed > 0 else None
        for pid, process in processes.items():
            old = self._processes.get(pid)
            if process is old:
                # Matching records still need fresh rates and availability.
                process.cpu = same_cpu
                process.io = same_io if process.disk is not None else None
                continue
            # Even identical counters can lose their rate when an interval
            # or the host tick reading is missing.
            process.cpu = process.io = None
            if old is None or old.start != process.start or elapsed <= 0:
                continue
            if capacity > 0 and process.ticks >= old.ticks:
                delta = process.ticks - old.ticks
                process.cpu = min(100, delta * 100 / capacity) if delta else 0.0
            if process.disk is not None and old.disk is not None and process.disk >= old.disk:
                process.io = 0.0 if process.disk == old.disk else (process.disk - old.disk) / elapsed
        self._processes, self._now, self._ticks = processes, now, ticks
        self._listing = None
        self._visible = {}
        self._facts.clear()
        self._pss.clear()

    def _members(self, query, leaders_only):
        windows = _windows(query.get("windows"))
        apps = query.get("mode") == "apps"
        # A window and its descendants share the same display metadata.
        captions = {} if leaders_only else {
            pid: (_text(window.get("workspace")), _text(window.get("title"))) for pid, window in windows.items()
        }
        processes = visible_processes(self._processes, mine=query.get("mine"), scope=query.get("scope"))
        groups, labels, members, contexts = {}, {}, {}, {}
        scopes = _scope_apps(processes, windows)
        for process in processes.values():
            owner, app, identity = _app_context(process, processes, windows, scopes, contexts)
            background = not (owner or app)
            # A blank process name falls back to its PID in the task list.
            if leaders_only and (background or (owner is not None and app == str(owner))):
                continue
            member = _Member(process, owner, app, captions.get(owner, ("", "")))
            if not apps:
                members[process.pid] = member
                continue
            key = _BACKGROUND if background else f"app:{process.uid}:{identity}"
            groups.setdefault(key, []).append(member)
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
        return groups, labels, members

    def _rows(self, query, *, leaders_only=False):
        groups, labels, members = self._members(query, leaders_only)
        roots = {}
        for key, group in groups.items():
            row = _group(key, group, labels.get(key))
            if not leaders_only and key != _BACKGROUND:
                row["user"] = _user(row["uid"])
            roots[key] = row

        return roots, groups, members

    def _build_listing(self, filters):
        # Keep the window metadata independent of later edits by the caller.
        return _Listing(deepcopy(filters), *self._rows(filters))

    def _complete_row(self, item):
        if not isinstance(item, _Member):
            return item
        p = item.process
        name, user, app, workspace, title = item.row()
        background = item.parent == _BACKGROUND
        child = item.parent is not None and not (background and self._listing.search)
        age = max(0, self._uptime - p.start / _HZ) if self._uptime is not None else None
        return dict(cpu=p.cpu, memory=p.memory, io=p.io, key=p.key, pid=p.pid, name=name,
                    child=child, threads=p.threads, windowPid=item.owner, app=app, uid=p.uid, user=user,
                    group=False, members=1, workspace=workspace, title=title, background=background,
                    state=p.state, age=age, canEnd=p.actionable())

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
        filters = {key: query[key] for key in ("mode", "windows", "mine", "scope") if key in query}
        if self._listing is None or self._listing.filters != filters:
            self._listing = self._build_listing(filters)
        listing = self._listing
        listing.arrange(query)
        rows, positions = listing.rows, listing.positions

        limit = min(200, max(1, _number(query.get("limit"), 50)))
        offset = max(0, _number(query.get("offset"), 0))
        if offset >= len(rows):
            offset = max(0, len(rows) - 1) // limit * limit
        # Keep back-and-forth paging cheap without retaining a full display
        # dictionary for every task after a long scroll through a frozen list.
        page = listing.pages.get((offset, limit))
        if page is None:
            page = {}
            for item in rows[offset:offset + limit]:
                row = self._complete_row(item)
                page[row["key"]] = row
            listing.remember(listing.pages, (offset, limit), page)
        self._visible = {key: self._processes[row["pid"]] if row["canEnd"] else None
                         for key, row in page.items()}
        result = dict(rows=[row.copy() for row in page.values()], count=len(rows), offset=offset)
        if page and result["rows"][0]["child"]:
            parent = query["expanded"]
            result["parent"] = listing.roots[parent].copy()
            result["parentOffset"] = positions[parent] // limit * limit
        key = query.get("selected")
        if isinstance(key, str) and key in page:
            result["detail"] = self._detail(page[key], listing.groups, query)
        elif (item := listing.selected(key)) is not None:
            selected = self._complete_row(item)
            result["detail"] = self._detail(selected, listing.groups, query)
            position = positions.get(key if selected["group"] else selected["pid"])
            if position is not None:
                result["selectedOffset"] = position // limit * limit
            elif selected["child"] and item.parent in positions:
                result["selectedParent"] = item.parent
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
            paths = {m.process.cgroup for m in members}
            if visible and selected["uid"] == os.getuid() != 0:
                if not frozen and not query.get("scope"):
                    detail["windowOwners"] = _window_owners(members, query.get("windows"), selected["app"])
                detail["canMeasureMemory"] = True
                if query.get("pss") == selected["key"]:
                    # Window metadata can regroup processes within one snapshot.
                    pids = tuple(m.process.pid for m in members)
                    if pids not in self._pss and not frozen:
                        self._pss[pids] = _app_pss([self._processes[pid] for pid in pids])
                    if pids in self._pss:
                        detail["pss"] = self._pss[pids].copy()
        else:
            process = self._processes[selected["pid"]]
            paths = {process.cgroup}
            facts.insert(0, ["State", process.state, ""])
            if selected["age"] is not None:
                facts.append(["Age", selected["age"], "s"])
            if visible:
                detail["relations"] = self._listing.related(self._processes, selected["key"])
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
        if (not process or not process.actionable() or not isinstance(force, bool)
                or not process_reader.local_pids(_PROC)):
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
