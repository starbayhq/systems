"""Order and search raw process records. Keep only two rendered pages per listing."""

from copy import deepcopy
from functools import lru_cache
from operator import attrgetter
import pwd

from .applications import Applications, BACKGROUND, app_label, clean_text, window_apps
from .task_context import relationships


@lru_cache(maxsize=256)
def user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except (KeyError, OSError):
        return str(uid)


def number(value, default):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


class TaskListing:
    """One filtered sample, its current order and up to two rendered pages."""

    def __init__(self, filters, windows, processes, stale_owners):
        self.filters = filters
        self.apps = Applications(processes, window_apps(windows))
        self.stale_owners = stale_owners
        self.names = {}
        self.flat = filters.get("mode") != "apps"
        self.roots, self.groups = ({}, {}) if self.flat else self.apps.groups()
        for row in self.roots.values():
            if not row["background"]:
                row["user"] = user_name(row["uid"])
        # A missing launch scope can move an app to Background tasks and
        # remove its name from search. Window ownership can still identify it.
        self.grouping_incomplete = any(p.cgroup is None for p in self.groups.get(BACKGROUND, ()))
        self.sort = self.expanded = self.search = None
        self.by_name = {}
        self.unfiltered = None
        self.relations = {}
        self.windows = [(w["pid"], clean_text(w.get("title")), clean_text(w.get("workspace")),
                         clean_text(w.get("app")), w.get("windowId")) for w in windows]

    def _choose_windows(self, search):
        # Match captions once per window, even when thousands of workers
        # share it. Prefer a document title over a workspace or an app ID.
        self.captions, self.window_hits, self.group_windows = {}, {}, {}
        for pid, title, workspace, app, token in self.windows:
            self.captions.setdefault(pid, (title, workspace, token))
            if not search:
                continue
            for rank, field in enumerate((title, workspace, app)):
                if rank >= self.window_hits.get(pid, 3):
                    break
                if search in field.casefold():
                    self.window_hits[pid] = rank
                    self.captions[pid] = title, workspace, token
                    break

    def with_window(self, row):
        # Never write a search result into the root reused after clearing
        # the filter. Off-page parents must show the same target as details.
        pid = self.group_windows.get(row["key"], row["windowPid"])
        title, workspace, token = self.captions.get(pid, ("", "", None))
        return dict(row, windowPid=pid, title=title, workspace=workspace, windowId=token)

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

    def folded_name(self, process):
        # Share search and sort text per distinct comm in this filtered
        # snapshot. A blank name still falls back to the individual PID.
        name = self.names.get(process.comm)
        if name is None:
            name = clean_text(process.comm.decode(errors="replace")).casefold()
            self.names[process.comm] = name
        return name or str(process.pid)

    def name_order(self, process):
        return self.folded_name(process), process.key

    def matching(self, processes, search):
        # A window title or user name can cover thousands of workers. Test
        # each once for this query and skip PID formatting for text searches.
        numeric = search.isascii() and search.isdigit()
        users, windows = {}, {}
        # Apps and Processes share a search field. A friendly label can
        # introduce spaces where a desktop ID used dashes or underscores.
        # In Apps the group already checks the friendly label and all
        # matching windows. Children still match their own launch names.
        phrase = self.flat and " " in search
        friendly = {}

        def matches_app(name):
            if search in name.casefold():
                return True
            if not phrase or ("-" not in name and "_" not in name):
                return False
            if name not in friendly:
                friendly[name] = search in app_label(name).casefold()
            return friendly[name]

        apps = self.apps
        owners = apps.owners
        for p in processes:
            if search in self.folded_name(p) or (numeric and search in str(p.pid)):
                yield p
                continue
            if p.uid not in users:
                users[p.uid] = search in user_name(p.uid).casefold()
            if users[p.uid]:
                yield p
                continue
            owner = owners[p.pid] if p.pid in owners else apps.owner(p)
            if owner:
                if owner not in windows:
                    windows[owner] = (self.flat and owner in self.window_hits) or matches_app(apps.context(p)[1])
                if windows[owner]:
                    yield p
            elif scope := apps.scopes.get(p.cgroup):
                if matches_app(scope[1] or apps.context(p)[1]):
                    yield p

    def _matching_groups(self, search, narrowing):
        if not search:
            return self.groups
        # Refining a search can only narrow the previous matches. Keep a
        # whole app if any member matches, but filter background tasks singly.
        candidates = self.matches if narrowing else self.groups
        matches = {}
        fields = ("name", "displayName", "user", "app")
        # Resolve only matching window owners in this filtered sample.
        # Prefer the best caption match, then the lowest PID.
        for pid in sorted(self.window_hits, key=lambda pid: (self.window_hits[pid], pid)):
            if owner := self.apps.processes.get(pid):
                self.group_windows.setdefault(self.apps.parent(owner), pid)
        for key, members in candidates.items():
            group = self.roots[key]
            if group["background"]:
                if found := list(self.matching(members, search)):
                    matches[key] = found
            elif (key in self.group_windows or any(search in group[k].casefold() for k in fields)
                  or any(self.matching(members, search))):
                matches[key] = members
        return matches

    def _ordered(self, members, group=None):
        field, asc = self.sort
        if field == "pid":
            return sorted(members, key=attrgetter("pid"), reverse=not asc)
        # Stable ties always use ascending name and then the full text
        # key, even when the primary value is descending.
        if group not in self.by_name:
            self.by_name[group] = sorted(members, key=self.name_order)
        items = self.by_name[group]
        if field == "name":
            if asc:
                return items
            return sorted(items, key=self.folded_name, reverse=True)
        if field == "user":
            names = {}

            def user_order(item):
                uid = item.uid
                if uid not in names:
                    names[uid] = user_name(uid).casefold()
                return names[uid]
            return sorted(items, key=user_order, reverse=not asc)
        # Measured counters are nonnegative. Unknowns go last in
        # either direction, after measured zeros.
        missing = float("inf") if asc else float("-inf")

        def reading(member):
            value = getattr(member, field)
            return missing if value is None else value

        return sorted(items, key=reading, reverse=not asc)

    def _process_rows(self, search, same_sort, narrowing):
        # Reuse the unfiltered rows and their tie order for backspace and
        # Escape. Drop both on a column or sample change.
        if not same_sort:
            self.unfiltered = None
        if not search and self.unfiltered is not None:
            rows, self.by_name = self.unfiltered
            return rows
        if same_sort and (narrowing or self.unfiltered is not None):
            source = self.rows if narrowing else self.unfiltered[0]
            return list(self.matching(source, search))

        members = self.rows if narrowing else self.apps.processes.values()
        if search and self.search != search:
            members = self.matching(members, search)
        rows = self._ordered(members)
        if not search:
            self.unfiltered = rows, self.by_name
        return rows

    def _app_rows(self, search, keep_order):
        field, asc = self.sort

        def name(group):
            return group.get("displayName", group["name"]).casefold()

        roots = (self.roots[k] for k in self.matches) if search else self.roots.values()
        roots = sorted(roots, key=lambda r: (name(r), r["key"]))
        roots.sort(key=name if field == "name" else lambda r: r[field] or 0, reverse=not asc)
        roots.sort(key=lambda r: (r["background"], r[field] is None))
        rows = []
        for group in roots:
            key = group["key"]
            members = self.matches[key]
            if search and group["background"]:
                # Only a nonempty search owns a separate background list.
                # Retain its order across expansion and further narrowing.
                if not keep_order:
                    self.matches[key] = self._ordered(members, key)
                rows.extend(self.matches[key])
                continue
            rows.append(group)
            if key == self.expanded:
                rows.extend(self._ordered(members, key))
        return rows

    def arrange(self, query):
        field = query.get("sort")
        if field not in ("cpu", "memory", "io", "name", "pid", "user") or (
                field == "user" and query.get("mode") == "apps"):
            field = "cpu"
        asc = bool(query.get("asc", field in ("name", "pid", "user")))
        search = clean_text(query.get("search")).casefold()
        expanded = query.get("expanded")
        if self.flat or not isinstance(expanded, str):
            expanded = None
        same_sort = self.sort == (field, asc)
        if same_sort and search == self.search and expanded == self.expanded:
            return

        # Filtering an ordered set preserves ties across every page.
        narrowing = self.search is not None and self.search in search
        if search != self.search:
            self._choose_windows(search)
            if not self.flat:
                self.matches = self._matching_groups(search, narrowing)
        if search != self.search or expanded != self.expanded:
            self.by_name = {}
        self.sort = field, asc
        self.expanded = expanded
        if self.flat:
            self.rows = self._process_rows(search, same_sort, narrowing)
        else:
            self.rows = self._app_rows(search, same_sort and narrowing and bool(self.search))
        self.search = search
        self.positions = None
        self.pages = {}

    def position(self, key):
        # Normal refreshes, typing and paging only need a slice. Build the
        # reverse lookup on the first jump or off-page selection in this order.
        if self.positions is None:
            if self.flat:
                self.positions = {p.pid: index for index, p in enumerate(self.rows)}
            else:
                self.positions = {item["key"] if isinstance(item, dict) else item.pid: index
                                  for index, item in enumerate(self.rows)}
        return self.positions.get(key)

    def selected(self, key):
        if isinstance(key, str):
            if key in self.roots:
                return self.roots[key]
            # The source covers filtered members only. Always check the start
            # tick as well, including for off-page and collapsed selections.
            pid = number(key.partition(":")[0], None)
            if pid is None:
                return None
            process = self.apps.processes.get(pid)
            if process and process.key == key:
                return process
        return None
