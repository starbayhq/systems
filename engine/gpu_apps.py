"""Per-process counters for a single active NVML device."""

from ctypes import Structure, byref, c_uint, c_ulonglong
from dataclasses import dataclass
import time

from .graphics import checked


class _Context(Structure):
    # The v2 and v3 queries share this layout. The unversioned ABI differs.
    _fields_ = [("pid", c_uint), ("used", c_ulonglong),
                ("gpu_instance", c_uint), ("compute_instance", c_uint)]


class _Activity(Structure):
    _fields_ = [("pid", c_uint), ("stamp", c_ulonglong), ("sm", c_uint),
                ("memory", c_uint), ("encode", c_uint), ("decode", c_uint)]


_INSUFFICIENT_SIZE = 7
_MAX_RECORDS = 4096
_UNAVAILABLE = c_ulonglong(-1).value


@dataclass(slots=True)
class Clients:
    readings: dict[int, dict[str, int]]
    query_failed: bool = False


def _records(record, query):
    """Size and fill a bounded NVML array. Allow for new clients mid-read."""
    count = c_uint()
    status = checked(query(byref(count), None))
    if status == 0 and count.value == 0:
        return []
    for _ in range(2):
        if status != _INSUFFICIENT_SIZE or not 0 < count.value <= _MAX_RECORDS:
            return None
        count.value = min(_MAX_RECORDS, count.value + 8)
        buffer = (record * count.value)()
        status = checked(query(byref(count), buffer))
        if status == 0:
            return buffer[:count.value] if count.value <= len(buffer) else None
    return None


def _contexts(library, handle, family):
    for version in ("v3", "v2"):
        method = getattr(library, f"nvmlDeviceGet{family}RunningProcesses_{version}", None)
        if method:
            return _records(_Context, lambda count, data: method(handle, count, data))


def processes(library, handle) -> Clients | None:
    """Keep usable readings even when one of the two client lists failed."""
    rows = {}
    query_failed = False
    for family in ("Graphics", "Compute"):
        entries = _contexts(library, handle, family)
        if entries is None:
            query_failed = True
            continue
        for entry in entries:
            if not entry.pid:
                continue
            row = rows.setdefault(entry.pid, {})
            # Each API reports the process's full allocation. A client with
            # both kinds of context must only be counted once.
            if entry.used != _UNAVAILABLE:
                row["memory"] = entry.used
    if not rows:
        return None if query_failed else Clients({})

    method = getattr(library, "nvmlDeviceGetProcessUtilization", None)
    if method:
        # NVML uses wall-clock microseconds, unlike our monotonic sample clock.
        # Its history can include old processes and multiple samples per PID.
        since = time.time_ns() // 1000 - 1_000_000
        samples = _records(_Activity, lambda count, data: method(
            handle, data, count, c_ulonglong(since)))
        end = time.time_ns() // 1000
        latest = {}
        for sample in samples or ():
            pid = sample.pid
            if pid in rows and sample.sm <= 100 and latest.get(pid, since) < sample.stamp <= end:
                rows[pid]["activity"] = sample.sm
                latest[pid] = sample.stamp
    # Keep empty entries alongside measured clients so the grouping step can
    # distinguish a missing reading from a fully measured set of clients.
    return Clients(rows, query_failed) if any(rows.values()) else None
