"""Interpret the current panel packet. No extra probes or persisted diagnoses."""

from math import isfinite


_WAITS = {"memory": "waitMemory", "disk": "waitDisk", "cpu": "waitCpu"}
_EVENTS = {"oomKill": (0, "memory"), "max": (1, "memory"),
           "high": (2, "memory"), "throttled": (3, "cpu")}
_MAX_GAP = 12  # More than two ticks at the slowest supported refresh.
_CONFIRM = 2   # Rapid view changes must not count as sustained evidence.
_RECENT = 10   # Keep a discrete group event readable between updates.


def _valid(value, maximum):
    return type(value) in (int, float) and 0 <= value <= maximum


def _fact(meter, label):
    return next((row[1] for row in meter.get("facts", ()) if row[0] == label), None)


def _name(value):
    return " ".join(value.split())[:128] if isinstance(value, str) else ""


def _issue(reason, target, value, unit, name="", task=None):
    return dict(reason=reason, target=target, value=value, unit=unit, name=_name(name), task=task)


def _leader(insights, kind):
    # This is a simultaneous reading, not evidence that this task caused a wait.
    field = "io" if kind == "disk" else kind
    row = (insights or {}).get("leaders", {}).get(field)
    if not row:
        rows = (insights or {}).get("busiest", {}).get(field)
        row = rows[0] if rows else None
    if not row:
        return None
    name, key, value = _name(row.get("name")), row.get("key"), row.get("value")
    if name and isinstance(key, str) and key and _valid(value, 100 if field == "cpu" else 2**64) and value:
        return dict(name=name, key=key, value=value)


def _capacity(available, total):
    return _valid(total, 2**64) and total > 0 and _valid(available, total)


def _data_mount(path):
    if not path.startswith("/") or path == "/":
        return False
    top = path.split("/", 2)[1]
    if top == "run":
        return path.startswith("/run/media/")
    return top not in ("boot", "efi", "dev", "proc", "sys", "snap")


def _space(volumes, previous):
    # Use filesystem rows once, never the per-drive links to them. Home and
    # system space take precedence over even a completely full external disk.
    measured, best, best_rank = False, None, None
    for volume in volumes:
        total, free = volume.get("total"), volume.get("available")
        if volume.get("readOnly") or not _capacity(free, total):
            continue
        home, root = volume.get("home"), volume.get("root")
        path = volume.get("path") or ""
        if not home and (total < 10**9 or not (root or _data_mount(path))):
            continue
        measured = True
        # Hysteresis avoids flapping as files are written and removed.
        limit = min(total * .05, 10**10)
        if free >= limit * (1.1 if previous == (path, total) else 1):
            continue
        rank = (not home, not root, free, path)
        if best_rank is None or rank < best_rank:
            best, best_rank = volume, rank
    return measured, best


class Health:
    """One bounded state per visible session. Clear on an explicit restart."""

    def __init__(self):
        self.clear()

    def clear(self):
        self._start = self._last = None
        self._signals = {}
        self._wait = self._volume = self._event = None
        self._battery = False

    def _sustained(self, key, entered, recovered):
        # A borderline reading cannot start or confirm a warning. Once
        # confirmed it needs to cross the recovery threshold to clear.
        since, active = self._signals.get(key, (self._last, False))
        if recovered or not (entered or active):
            self._signals.pop(key, None)
            return False
        active = self._last - since >= _CONFIRM
        self._signals[key] = since, active
        return active

    def _recent_event(self, insights):
        if not insights or (self._event and self._last - self._event[0] >= _RECENT):
            self._event = None
        for row in (insights or {}).get("constraints", ()):
            reason = row.get("reason")
            if reason not in _EVENTS:
                continue
            rank, resource = _EVENTS[reason]
            count = row.get("events", {}).get(reason)
            name = _name(row.get("name"))
            if row.get("resource") != resource or type(count) is not int or count <= 0 or not name:
                continue
            if self._event is None or rank < self._event[1] or (
                    rank == self._event[1] and name == self._event[2]["name"]):
                self._event = self._last, rank, _issue(reason, resource, count, "", name)
        return self._event[2].copy() if self._event else None

    def sample(self, now, meters, insights=None):
        if not isfinite(now) or now < 0:
            self.clear()
            return dict(status="checking", issues=[], missing=[])
        if self._last is None or not 0 < now - self._last <= _MAX_GAP:
            self.clear()
            self._start = now
        self._last = now
        by_kind = {meter["kind"]: meter for meter in meters}
        missing, waits = [], []
        for kind, reason in _WAITS.items():
            pressure = _fact(by_kind.get(kind, {}), "Pressure (10s)")
            valid = _valid(pressure, 100)
            if not valid:
                missing.append(kind)
            if self._sustained(kind, valid and pressure >= 5, not valid or pressure < 3):
                waits.append(_issue(reason, kind, pressure, "%", task=_leader(insights, kind)))
        # Small changes in two similar readings should not switch the headline.
        waits.sort(key=lambda r: r["value"] + (2 if r["target"] == self._wait else 0), reverse=True)
        self._wait = waits[0]["target"] if waits else None

        memory = by_kind.get("memory", {})
        available, total = _fact(memory, "Available"), _fact(memory, "Total")
        valid = _capacity(available, total)
        if not valid and "memory" not in missing:
            missing.append("memory")
        low = self._sustained("ram", valid and available < min(total * .05, 1 << 30),
                             not valid or available >= min(total * .07, 1.25 * (1 << 30)))
        measured, volume = _space(by_kind.get("disk", {}).get("volumes", ()), self._volume)
        self._volume = None
        if volume:
            path = volume.get("path") or ""
            self._volume = path, volume["total"]
            primary = volume.get("home") or volume.get("root")
            label = "" if volume.get("home") else "/" if primary else path.rsplit("/", 1)[-1]
            space = _issue("space", "disk", volume["available"], "B", label)
        if not measured and "disk" not in missing:
            missing.append("disk")

        battery = by_kind.get("battery", {})
        charge = battery.get("value")
        self._battery = (_fact(battery, "Status") == "Discharging" and _valid(charge, 100)
                         and charge <= (17 if self._battery else 15))
        event = self._recent_event(insights)
        issues = []
        for device in by_kind.get("disk", {}).get("devices", ()):
            report = device.get("health") or {}
            if not report.get("stale") and report.get("status") in ("warning", "failing"):
                name = device.get("model") or device.get("name")
                issues.append(_issue("drive", "disk", None, "", name))
                break
        if event and event["reason"] == "oomKill":
            issues.append(event)
        if self._battery:
            issues.append(_issue("battery", "battery", charge, "%"))
        for gpu in meters:
            if gpu["kind"] != "gpu" or gpu.get("sleeping") or _fact(gpu, "Heat limiting clocks") is not True:
                continue
            temp = _fact(gpu, "Temperature")
            issues.append(_issue("heat", gpu["key"], temp if _valid(temp, 150) else None, "°C", gpu.get("name")))
            break
        if volume and primary:
            issues.append(space)
        issues.extend(waits)
        if low and not any(row["target"] == "memory" for row in waits):
            issues.append(_issue("memory", "memory", available, "B"))
        if event and event["reason"] != "oomKill":
            issues.append(event)
        if volume and not primary:
            issues.append(space)
        status = "attention" if issues else "limited" if missing else (
            "checking" if now - self._start < _CONFIRM else "clear")
        return dict(status=status, issues=issues, missing=missing)
