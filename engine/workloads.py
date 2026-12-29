"""Process samples from Linux procfs. Only individual, visible tasks are actionable."""

from dataclasses import dataclass
import errno
from heapq import nlargest
from math import fsum
import os
from pathlib import Path
import re
import signal
import time

from . import process_reader, task_listing
from .applications import Applications, app_label, app_scope, clean_text, window_items, window_apps
from .constraints import Constraints
from .task_context import ServiceListing, visible_processes

_LINUX_PROC = _PROC = Path("/proc")
_UNPROBED = object()
_CGROUP = Path("/sys/fs/cgroup")
_HZ = os.sysconf("SC_CLK_TCK")
_PAGE = process_reader.PAGE_SIZE
_PSS_LIMIT = 128
_PSS_SECONDS = 0.075
_IDLE_IO = (0.0, 0.0)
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


def _file(directory, name):
    fd = os.open(name, os.O_RDONLY, dir_fd=directory)
    try:
        return os.read(fd, 4096 if name in (b"stat", b"io") else 65536)
    finally:
        os.close(fd)


@dataclass(slots=True)
class _Process:
    pid: int
    start: int
    parent: int
    uid: int
    comm: bytes
    state: str
    threads: int
    memory: int | None
    ticks: int | None
    disk: int | None
    cgroup: str | None
    owned: bool
    cpu: float | None = None
    io: float | None = None
    protected: bool = False
    read_bytes: int | None = None
    io_rates: tuple[float, float] | None = None
    user_ticks: int = 0

    @property
    def key(self):
        return f"{self.pid}:{self.start}"

    @property
    def name(self):
        return clean_text(self.comm.decode(errors="replace")) or str(self.pid)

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
    read = int(_field(lines, b"\nread_bytes:"))
    written = int(_field(lines, b"\nwrite_bytes:"))
    if read < 0 or written < 0:
        raise ValueError
    return read + written, read


def _cgroup(directory, *, retry_emfile=False):
    try:
        for line in _file(directory, "cgroup").splitlines():
            if line.startswith(b"0::/"):
                return os.fsdecode(line[3:])
    except OSError as error:
        if retry_emfile and error.errno == errno.EMFILE:
            raise
        # Distinguish inaccessible membership from a readable non-service
        # path or a process that exited between stat and cgroup.
        if not isinstance(error, (FileNotFoundError, ProcessLookupError)):
            return None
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
    previous = reader.previous
    stat, uid, owned, group = reader.sample(pid, user, _file(directory, b"stat"))
    disk, read_bytes, cgroup = None, None, ""
    # A denial is never cached. Only skip parsing when the current read
    # matches the bytes that supplied the last total, even if CPU time changed.
    if uid == user or os.access("io", os.R_OK, dir_fd=directory, effective_ids=True):
        try:
            data = _file(directory, b"io")
            if previous is not None and data == reader.io_data:
                disk, read_bytes = previous.disk, previous.read_bytes
            else:
                disk, read_bytes = _io_bytes(data)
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
    last = reader.previous
    if (last is not None and disk == last.disk and read_bytes == last.read_bytes
            and cgroup == last.cgroup and not last.protected):
        return last
    reader.previous = _Process(pid, stat.start, stat.parent, uid, stat.comm, stat.state, stat.threads,
                               stat.memory, stat.ticks, disk, cgroup, owned, read_bytes=read_bytes,
                               user_ticks=stat.user_ticks)
    return reader.previous


def _read_process(pid, *, counters=True, scope=False, path=None, group_uid=None, retry_emfile=False):
    # A single directory descriptor prevents mixing recycled PIDs.
    directory = os.open(path or _PROC / str(pid), os.O_RDONLY | os.O_DIRECTORY)
    try:
        stat, uid, owned = _status(directory)
        disk, read_bytes, cgroup = None, None, ""
        if counters:
            try:
                disk, read_bytes = _io_bytes(_file(directory, b"io"))
            except (OSError, ValueError) as error:
                if retry_emfile and isinstance(error, OSError) and error.errno == errno.EMFILE:
                    raise
        if (counters or (scope and owned)) and (group_uid is None or uid == group_uid):
            cgroup = _cgroup(directory, retry_emfile=retry_emfile)
        return _Process(pid, stat.start, stat.parent, uid, stat.comm, stat.state, stat.threads,
                        stat.memory, stat.ticks, disk, cgroup, owned, read_bytes=read_bytes,
                        user_ticks=stat.user_ticks)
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
    # Keep ineligible members in the coverage count, outside the read
    # budget. Break ties consistently even if procfs changes enumeration order.
    eligible = (p for p in processes if p.owned)
    for process in nlargest(_PSS_LIMIT, eligible, key=lambda p: (p.memory if p.memory is not None else -1, -p.pid)):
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


class _Snapshot(dict):
    """Required reads can fail even while the process is still present."""

    incomplete = False


def _snapshot(group_uid=None, readers=None, limit=0):
    processes, groups, candidates = _Snapshot(), {}, {}
    user = os.getuid()
    # Pinned readers only need the PID. Build paths for new or uncached
    # tasks and release the enumeration descriptor before opening any files.
    root = os.fsencode(_PROC) + b"/"
    for name in os.listdir(root):
        if not name.isdigit():
            continue
        pid = int(name)
        if readers is not None:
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
            processes[pid] = _read_process(pid, path=root + name, group_uid=group_uid,
                                           retry_emfile=readers is not None)
        except (FileNotFoundError, ProcessLookupError):
            continue  # The task exited between enumeration and the read.
        except (OSError, ValueError, IndexError) as error:
            if readers is not None and isinstance(error, OSError) and error.errno == errno.EMFILE:
                raise
            processes.incomplete = True
    if readers:
        for pid in tuple(readers):
            if pid not in processes:
                readers.pop(pid).close()
    # The monitor and its launcher still belong in this user's readings.
    # Protect them from actions without changing who owns them.
    current = processes.get(os.getpid())
    while current and not current.protected:
        current.protected = True
        parent = processes.get(current.parent)
        if parent and parent.start > current.start:
            break  # A younger process has taken the original parent's PID.
        current = parent
    return processes


def _host_ticks():
    # The guest fields already contribute to user and nice.
    try:
        with (_PROC / "stat").open("rb", buffering=4096) as stream:
            fields = stream.readline().split()
            if len(fields) < 5 or fields[0] != b"cpu":
                return None
            return sum(map(int, fields[1:9]))
    except (OSError, ValueError):
        return None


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
            scope, name = app_scope(process.cgroup)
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
    windows = window_apps(windows)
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

    apps = Applications(processes, windows)
    groups = {}
    for pid, (memory, activity) in clients.items():
        if pid not in processes:
            continue
        process = processes[pid]
        owner, app, identity = apps.context(process)
        name = app_label(app) if app else process.name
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


def _window_owners(members, windows, app, listing):
    """Identify actual window owners, never descendants or scope aliases."""
    owners = {p.pid for p in members if p.pid in listing.apps.windows}
    if not owners or not app or not isinstance(windows, list) or owners & listing.stale_owners:
        return []
    for window in windows:
        if not isinstance(window, dict):
            continue
        pid = window.get("pid")
        if isinstance(pid, (float, int)) and pid in owners:
            if type(pid) is not int or window.get("app") != app:
                return []
        elif clean_text(window.get("app")).casefold() == app.casefold():
            return []  # Another process also owns a window with this app ID.
    result = [dict(pid=p.pid, key=p.key, app=app) for p in members if p.pid in owners and p.actionable()]
    # One protected, missing or ambiguous owner disables the entire request.
    return sorted(result, key=lambda owner: owner["pid"]) if len(result) == len(owners) else []


def _cgroup_facts(path):
    if not path or not path.startswith("/") or ".." in path.split("/"):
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


def _busiest(readings):
    # A snapshot has one entry per PID. Break ties by the smaller PID,
    # regardless of the order procfs returned the entries.
    return [dict(key=p.key, name=p.name, pid=p.pid, value=value)
            for value, _, p in nlargest(3, readings)]


class Workloads:
    def __init__(self, *, host_ticks=None):
        # The panel has already read /proc/stat for this refresh. Standalone
        # callers can still sample it here. A missing total breaks the baseline.
        self._host_ticks = host_ticks if host_ticks is not None else _host_ticks
        self.constraints = Constraints(_CGROUP)
        self._readers = {}
        self._window_keys = {}
        self.clear()

    def release_readers(self):
        """Release live handles while keeping the last sample available for browsing."""
        _close_readers(self._readers)
        self._capacity = _UNPROBED

    def clear(self):
        self.release_readers()
        self._startup = None
        self._processes = {}
        self._listing = self._services = None
        self._visible = {}
        self._facts = {}
        self._pss = {}
        self._now = self._ticks = self._uptime = None
        self._first_sample = False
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
            self._startup.sample(now)
            return self.view(query)
        self._sample(now)
        return self.view(query)

    def app_leaders(self, now, windows):
        """Show only the busiest named apps for this user's resource graphs."""
        self.constraints.clear()
        self._sample(now, group_uid=os.getuid())
        source = Applications(visible_processes(self._processes, mine=True), window_apps(windows))
        roots, _ = source.groups(leaders_only=True)
        # Use the same tie order as the Apps list for graph attribution.
        apps = sorted(roots.values(), key=lambda row: (row["displayName"].casefold(), row["key"]))
        leaders = {}
        for field in ("cpu", "memory", "io"):
            top = max(apps, key=lambda row: row[field] or 0, default=None)
            if top and (top[field] or 0) > 0:
                leaders[field] = dict(name=top["displayName"], value=top[field])
                if top.get(field + "Partial"):
                    leaders[field]["partial"] = True
        return leaders

    def inspect(self, now):
        """Keep only anonymous counts, the busiest processes and measured constraints."""
        # Rank every process. Only this user's groups contribute limits.
        user = os.getuid()
        self._sample(now, group_uid=user)
        items = self._processes.values()
        paths = dict.fromkeys(p.cgroup for p in items if p.uid == user and p.cgroup != "")
        missing_groups = None in paths
        paths.pop(None, None)
        constraints = self.constraints.sample(now, paths)
        busiest = dict(
            cpu=_busiest((p.cpu, -p.pid, p) for p in items if (p.cpu or 0) > 0),
            memory=_busiest((p.memory, -p.pid, p) for p in items if (p.memory or 0) > 0),
            io=_busiest((p.io, -p.pid, p) for p in items if (p.io or 0) > 0),
        )
        # Graph history only needs the single highest reading.
        leaders = {field: rows[0] for field, rows in busiest.items() if rows}
        # An empty ranking can mean no access or simply no activity. Only
        # check the empty columns, stopping at the first measured zero.
        unavailable = [field for field, rows in busiest.items()
                       if not rows and not any(getattr(p, field) is not None for p in items)]
        return dict(leaders=leaders, busiest=busiest, constraints=constraints, count=len(items),
                    observed=self.constraints.observed, unavailable=unavailable,
                    partial=self.constraints.partial or missing_groups or getattr(self._processes, "incomplete", False))

    def _scan(self, group_uid):
        # A missing GET_INFO or a small descriptor budget still allows actions
        # on a local mount. An unverified PID must never identify an action target.
        if not process_reader.local_pids(_PROC):
            self.release_readers()
            processes = _snapshot(group_uid)
            for process in processes.values():
                process.protected = True
            return processes
        if self._capacity is _UNPROBED:
            self._capacity = process_reader.capacity() if _PROC == _LINUX_PROC else None
        if self._capacity is not None:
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
        self._startup = None
        processes = self._scan(group_uid)
        ticks = self._host_ticks()
        # Only Tasks displays ages. CLOCK_BOOTTIME includes time asleep like
        # the start ticks from procfs, without reading the system idle total.
        self._uptime = round(time.clock_gettime(time.CLOCK_BOOTTIME), 2) if group_uid is None else None
        # This belongs to the snapshot. Sorting, filtering and browsing
        # paused rows never provide a second pair of counters.
        self._first_sample = self._now is None
        elapsed = now - self._now if not self._first_sample else 0
        capacity = ticks - self._ticks if ticks is not None and self._ticks is not None else 0
        same_cpu = 0.0 if elapsed > 0 and capacity > 0 else None
        same_io = 0.0 if elapsed > 0 else None
        for pid, process in processes.items():
            old = self._processes.get(pid)
            if process is old:
                # Matching records still need fresh rates and availability.
                process.cpu = same_cpu if process.ticks is not None else None
                process.io = same_io if process.disk is not None else None
                process.io_rates = _IDLE_IO if process.io is not None else None
                continue
            # Even identical counters can lose their rate when an interval
            # or the host tick reading is missing.
            process.cpu = process.io = process.io_rates = None
            # An interval spanning a real user change cannot be credited
            # to either account. Keep the current counters as a new baseline.
            if old is None or old.start != process.start or old.uid != process.uid or elapsed <= 0:
                continue
            if capacity > 0 and process.ticks is not None and old.ticks is not None:
                # User and system ticks must both advance monotonically.
                delta = process.ticks - old.ticks
                if 0 <= process.user_ticks - old.user_ticks <= delta:
                    process.cpu = min(100, delta * 100 / capacity) if delta else 0.0
            if process.read_bytes is not None and old.read_bytes is not None:
                # One direction can reset even as the sum keeps growing.
                # Subtract integer counters before converting to speeds.
                total = process.disk - old.disk
                read = process.read_bytes - old.read_bytes
                if 0 <= read <= total:
                    process.io = total / elapsed if total else 0.0
                    process.io_rates = (read / elapsed, (total - read) / elapsed) if total else _IDLE_IO
        self._processes, self._now, self._ticks = processes, now, ticks
        self._listing = self._services = None
        self._visible = {}
        self._facts.clear()
        self._pss.clear()

    def _current_windows(self, supplied):
        # Compositor and process updates are asynchronous. A handle that
        # outlived its owner cannot give a replacement PID its old title.
        # Retain only the numeric identity of currently sampled handles,
        # including through a rate reset. New windows get new IDs.
        current, windows, stale = {}, [], set()
        for item in window_items(supplied):
            token, pid = item.get("windowId"), item["pid"]
            if type(token) is int and token > 0:
                process = self._processes.get(pid)
                identity = (pid, process.start, process.uid) if process else None
                owner = self._window_keys.get(token, identity)
                if owner:
                    current[token] = owner
                if process and owner != identity:
                    stale.add(pid)
                    continue
            windows.append(item)
        self._window_keys = current
        return windows, stale

    def _build_listing(self, filters):
        # The UI sends flat records of strings and integers. Snapshot each
        # record once without recursively copying every scalar on every tick.
        if isinstance(hints := filters.get("windows"), list):
            filters["windows"] = [item.copy() if isinstance(item, dict) else item for item in hints]
        windows, stale = self._current_windows(filters.get("windows"))
        processes = visible_processes(self._processes, mine=filters.get("mine"), scope=filters.get("scope"))
        listing = task_listing.TaskListing(filters, windows, processes, stale)
        listing.incomplete = getattr(self._processes, "incomplete", False)
        # An unreadable group can hide an owned process in a scoped view.
        # Check once per listing, never on each search or page request.
        if filters.get("scope") and not listing.incomplete:
            user = os.getuid()
            listing.incomplete = any(p.cgroup is None and p.uid == user and p.owned
                                     for p in self._processes.values())
        return listing

    def _complete_row(self, p):
        listing = self._listing
        if not isinstance(p, _Process):
            return listing.with_window(p)
        owner, app, identity = listing.apps.context(p)
        background = not listing.flat and identity is None
        child = not listing.flat and not (background and listing.search)
        age = max(0, self._uptime - p.start / _HZ) if self._uptime is not None else None
        title, workspace, token = listing.captions.get(owner, ("", "", None))
        return dict(cpu=p.cpu, memory=p.memory, io=p.io, key=p.key, pid=p.pid, name=p.name,
                    child=child, threads=p.threads, windowPid=owner, app=app, uid=p.uid, user=task_listing.user_name(p.uid),
                    group=False, members=1, workspace=workspace, title=title, windowId=token, background=background,
                    state=p.state, age=age, canEnd=p.actionable())

    def _page(self, offset, limit):
        # Keep back-and-forth paging cheap without retaining a full display
        # dictionary for every task after a long scroll through a frozen list.
        listing = self._listing
        page = listing.pages.get((offset, limit))
        if page is None:
            page = {}
            for item in listing.rows[offset:offset + limit]:
                row = self._complete_row(item)
                page[row["key"]] = row
            listing.remember(listing.pages, (offset, limit), page)
        return page

    def view(self, query):
        """Reuse one ordered listing while moving through the latest sample."""
        if query.get("mode") in ("services", "startup"):
            self._visible = {}
            result = dict(rows=[], count=0, offset=0)
            if query["mode"] == "startup":
                result["startup"] = (self._startup.view(clean_text(query.get("search")), query.get("startupSources"))
                                     if self._startup else None)
            else:
                if self._first_sample:
                    result["firstSample"] = True
                if self._services is None:
                    self._services = ServiceListing(self._processes)
                result["services"] = self._services.view(
                    mine=query.get("mine"), scope=query.get("scope"), limit=32,
                    sort=query.get("serviceSort", "cpu"), asc=query.get("serviceAsc") is True,
                    search=clean_text(query.get("search")))
            return result
        filters = {key: query[key] for key in ("mode", "windows", "mine", "scope") if key in query}
        if self._listing is None or self._listing.filters != filters:
            self._listing = self._build_listing(filters)
        listing = self._listing
        listing.arrange(query)
        rows = listing.rows

        limit = min(200, max(1, task_listing.number(query.get("limit"), 50)))
        offset = max(0, task_listing.number(query.get("offset"), 0))
        key = query.get("selected")
        if query.get("locate") is True and query.get("mode") == "processes":
            # An explicit jump can land on any page. Check the start tick
            # before using the PID index, and only follow a filtered match.
            target = listing.selected(key)
            if target is not None and (position := listing.position(target.pid)) is not None:
                offset = position // limit * limit
        # Ctrl+End may arrive during a scan that changes the page count.
        if offset >= len(rows) or query.get("lastPage") is True:
            offset = max(0, len(rows) - 1) // limit * limit
        page = self._page(offset, limit)
        # Most selections stay on this page. Only a move needs a position
        # index. Verify the complete key before using a PID in that index.
        outside = listing.selected(key) if isinstance(key, str) and key and key not in page else None
        position = None
        if outside is not None:
            position = listing.position(outside.pid if isinstance(outside, _Process) else key)
        followed = position is not None and query.get("follow") is True
        if followed:
            offset = position // limit * limit
            page = self._page(offset, limit)
        result = dict(rows=[row.copy() for row in page.values()], count=len(rows), offset=offset)
        if self._first_sample:
            result["firstSample"] = True
        if followed:
            result["followed"] = True
        if query.get("frozen"):
            # Paused navigation can reuse a page formatted while live.
            # Keep its identities for relationships but no action targets.
            for row in result["rows"]:
                row["canEnd"] = False
            self._visible = dict.fromkeys(page)
        else:
            self._visible = {key: self._processes[row["pid"]] if row["canEnd"] else None
                             for key, row in page.items()}
        if listing.incomplete:
            result["incomplete"] = True
        if listing.grouping_incomplete:
            result["groupingIncomplete"] = True
        if listing.stale_owners:
            result["windowsLimited"] = True
        if page and result["rows"][0]["child"]:
            parent = query["expanded"]
            result["parent"] = listing.with_window(listing.roots[parent])
            result["parentOffset"] = listing.position(parent) // limit * limit
        if isinstance(key, str) and key in page:
            result["detail"] = self._detail(page[key], listing.groups, query)
        elif outside is not None:
            selected = self._complete_row(outside)
            result["detail"] = self._detail(selected, listing.groups, query)
            if position is not None:
                result["selectedOffset"] = position // limit * limit
            elif selected["child"]:
                parent = listing.apps.parent(outside)
                if listing.position(parent) is not None:
                    result["selectedParent"] = parent
        return result

    def _detail(self, selected, groups, query):
        frozen = query.get("frozen", False)
        visible = selected["key"] in self._visible
        detail = dict(selected, visible=visible, canEnd=self._visible.get(selected["key"]) is not None,
                      canMeasureMemory=False, windowOwners=[])
        # Only the inspector needs a breakdown. Preserve the combined sort
        # and never present an incompletely measured app as a precise split.
        if selected["io"] is not None and not selected.get("ioPartial"):
            if selected["group"]:
                members = groups[selected["key"]]
                if all(m.io_rates is not None for m in members):
                    # Match the total's precision at display boundaries such as 1 B/s.
                    detail.update(read=fsum(m.io_rates[0] for m in members),
                                  write=fsum(m.io_rates[1] for m in members))
            elif rates := self._processes[selected["pid"]].io_rates:
                detail["read"], detail["write"] = rates
        facts = [["Threads", selected["threads"], ""]]
        if selected["uid"] is not None:
            facts.append(["User ID", selected["uid"], ""])
        if selected["group"] and selected["background"]:
            paths = set()
        elif selected["group"]:
            members = groups[selected["key"]]
            paths = {m.cgroup for m in members}
            if visible and selected["uid"] == os.getuid() != 0:
                if not frozen and not query.get("scope"):
                    detail["windowOwners"] = _window_owners(members, query.get("windows"), selected["app"],
                                                             self._listing)
                detail["canMeasureMemory"] = True
                if query.get("pss") == selected["key"]:
                    # Window metadata can regroup processes within one snapshot.
                    pids = tuple(m.pid for m in members)
                    if pids not in self._pss and not frozen:
                        self._pss[pids] = _app_pss(members)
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
            if process.parent and not query.get("mine") and not query.get("scope"):
                # Never reintroduce a rejected relationship as a bare PID.
                # An off-page selection has no links, so check its parent too.
                parent = self._processes.get(process.parent)
                if parent is None or (not visible and parent is not process and parent.start <= process.start):
                    facts.append(["Parent PID", process.parent, ""])
        if len(paths) == 1:
            path = paths.pop()
            if path not in self._facts and not frozen:
                self._facts[path] = _cgroup_facts(path)
            facts.extend(fact.copy() for fact in self._facts.get(path, ()))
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
