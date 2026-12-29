"""Resolve desktop applications from one filtered set of processes and window hints."""

from collections import defaultdict
from functools import lru_cache
import re

from .task_context import set_usage


BACKGROUND = "background"


def clean_text(value):
    return " ".join(str(value).split())[:512] if value is not None else ""


@lru_cache(maxsize=512)
def _image_id(cgroup):
    match = re.search(r"/app\.slice/([^/]+)-appimage-[0-9]+\.scope$", cgroup)
    return clean_text(match[1].replace(r"\x2d", "-")) if match else ""


@lru_cache(maxsize=512)
def app_scope(cgroup):
    """Return the grouping ID and, when meaningful, the app name."""
    if not cgroup:
        return "", ""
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
            name = clean_text(name.replace(r"\x2d", "-"))
            # Omarchy starts unrelated menu entries through gtk-launch.
            # Keep their unit IDs distinct, even if the processes share a name.
            return (part, "") if name == "gtk-launch" else (name, name)
    return "", ""


def window_items(supplied):
    if isinstance(supplied, list):
        for item in supplied:
            if isinstance(item, dict) and type(item.get("pid")) is int and item["pid"] > 0:
                yield item


def window_apps(supplied):
    """Map window owners to app IDs, keeping unnamed windows visible."""
    windows, conflicts = {}, {}
    for item in window_items(supplied):
        pid = item["pid"]
        app = clean_text(item.get("app"))
        prior = windows.get(pid)
        if not prior:
            windows[pid] = app
        elif app and app != prior:
            conflicts.setdefault(pid, {prior}).add(app)
    # Keep the browser's ID alongside web apps. If several desktop
    # IDs remain, fall back to the launch scope. Close checks all IDs.
    for pid, apps in conflicts.items():
        desktop = [app for app in apps if not re.fullmatch(r"chrome-(?:.+__|[a-p]{32})-.+", app)]
        windows[pid] = desktop[0] if len(desktop) == 1 else ""
    return windows


def app_label(name):
    """A readable label for the Apps list. Never use it as a grouping key."""
    label = re.sub(r"\.desktop$", "", name, flags=re.I) or name
    if label == "starbay.systems":
        return "Systems"
    if re.fullmatch(r"(?:org|com|net|io|dev)\.[^.]+\..+", label, re.I):
        label = label.rsplit(".", 1)[-1] or label
    if re.fullmatch(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)+", label):
        return " ".join(part.capitalize() for part in re.split("[-_]", label))
    return label


class Applications:
    """Share owner and scope lookups within a single sample and visibility filter."""

    def __init__(self, processes, windows):
        # Link a scope to a desktop ID only when its windows agree. Never assign
        # a sibling's window PID to a process that does not own that window.
        self.processes = processes
        self.windows = windows
        self.aliases, self.leaders, self.owners = {}, {}, {}
        self.scopes, self.contexts = {}, {}
        for process in processes.values():
            window = windows.get(process.pid)
            if window is not None:
                self.owners[process.pid] = process.pid
            entry = app_scope(process.cgroup)
            scope, name = entry
            if not scope:
                continue
            # Empty names still need a per-user menu launcher lookup.
            self.scopes[process.cgroup] = entry
            if window is None and name:
                continue
            key = process.uid, scope
            if window is not None:
                app = window.casefold() or None
                if self.aliases.setdefault(key, app) != app:
                    self.aliases[key] = None
            if not name and process.comm != b"gtk-launch":
                # Use the oldest remaining member as the menu app's label.
                old = self.leaders.get(key)
                if old is None or (process.start, process.pid) < (old.start, old.pid):
                    self.leaders[key] = process

    def owner(self, process):
        # Each chain is valid only for this filtered snapshot. Remember both hits
        # and misses so nested helpers don't repeatedly walk the same ancestors.
        owners = self.owners
        if not owners:
            return None
        if process.pid in owners:
            return owners[process.pid]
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
            parent = self.processes.get(process.parent)
            if parent and parent.start > process.start:
                break  # The original parent exited and its PID was reused.
            if parent and parent.cgroup != process.cgroup:
                # A terminal can launch another app in its own unit. A
                # distinct app scope is stronger evidence than ancestry.
                scope = self.scopes.get(process.cgroup, ("", ""))[0]
                other = self.scopes.get(parent.cgroup, ("", ""))[0]
                if scope and other and scope.casefold() != other.casefold():
                    break
            process = parent
        return None

    def context(self, process):
        """Resolve a window owner, display name and grouping ID for this snapshot."""
        owner = self.owner(process)
        if owner and owner in self.contexts:
            return self.contexts[owner]
        leader = self.processes[owner] if owner else process
        desktop = self.windows[owner] if owner else ""
        scope, name = self.scopes.get(leader.cgroup, ("", ""))
        if not owner and not scope:
            return None, "", None
        key = process.uid, scope
        identity = desktop.casefold() or self.aliases.get(key) or scope.casefold() or leader.key
        context = owner, desktop or name or self.leaders.get(key, leader).name, identity
        if owner:
            self.contexts[owner] = context
        return context

    def parent(self, process):
        _, _, identity = self.context(process)
        return BACKGROUND if identity is None else f"app:{process.uid}:{identity}"

    def groups(self, *, leaders_only=False):
        groups, labels = defaultdict(list), {}
        for process in self.processes.values():
            owner, app, identity = self.context(process)
            background = identity is None
            # A blank process name falls back to its PID in the task list.
            if leaders_only and (background or (owner is not None and app == str(owner))):
                continue
            key = BACKGROUND if background else f"app:{process.uid}:{identity}"
            groups[key].append(process)
            if background:
                continue
            # An AppImage launcher and its actual app can occupy separate
            # scopes. Use the app scope leader for spelling, never for identity.
            if not owner and process.cgroup and process.cgroup.endswith(f"-{process.pid}.scope"):
                parent = self.processes.get(process.parent)
                if (parent and parent.uid == process.uid and parent.start <= process.start
                        and parent.cgroup and parent.cgroup.endswith(f"-appimage-{parent.pid}.scope")
                        and _image_id(parent.cgroup) == app and not _image_id(process.cgroup)):
                    prior = labels.get(key)
                    if prior is None or (process.start, process.pid) < (prior.start, prior.pid):
                        labels[key] = process

        roots = {key: self._group(key, group, labels[key].name if key in labels else None)
                 for key, group in groups.items()}
        return roots, groups

    def _group(self, key, members, label=None):
        # A change in procfs scan order must not switch an app's title or window.
        leader = members[0]
        owner = None
        threads = 0
        cpu, memory, io = [], [], []
        for p in members:
            if p.pid in self.windows and (owner is None or p.pid < owner):
                leader, owner = p, p.pid
            elif owner is None and key != BACKGROUND and (p.start, p.pid) < (leader.start, leader.pid):
                # Different spellings of the same launch scope can share an app.
                leader = p
            threads += p.threads
            if p.cpu is not None:
                cpu.append(p.cpu)
            if p.memory is not None:
                memory.append(p.memory)
            if p.io is not None:
                io.append(p.io)
        app = self.context(leader)[1] if key != BACKGROUND else ""
        group = dict(key=key, pid=None, group=True, child=False, members=len(members), background=key == BACKGROUND,
                     app=app, windowPid=owner, uid=leader.uid,
                     name=app if owner else label or app, canEnd=False, state="", age=None,
                     threads=threads)
        set_usage(group, cpu, memory, io)
        if key == BACKGROUND:
            group.update(name="Background tasks", user="", uid=None, windowPid=None)
        else:
            group["displayName"] = app_label(group["name"])
        return group
