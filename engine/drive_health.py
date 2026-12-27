"""On-demand snapshots of cached SMART reports. Never request a disk scan."""

import json
import os
from pathlib import Path
import re
from threading import Event, Thread
import time

from .devices import _text


_SERVICE = "org.freedesktop.UDisks2"
_BASE = "/org/freedesktop/UDisks2/"
_PROPERTIES = "org.freedesktop.DBus.Properties"
_CACHE = 120
_FRESH = 15 * 60
_BUDGET = 3
_WARNINGS = {"spare", "temperature", "degraded", "readonly", "volatile_mem", "pmr_readonly"}


class _Bus:
    """One optional GIO connection per batch. Drive paths can contain serials,
    so keep them off command lines and out of both the cache and UI packets.
    """

    def __init__(self, stop):
        from ctypes import CDLL, c_char_p, c_int, c_void_p, string_at

        self.stop = stop
        self.deadline = time.monotonic() + _BUDGET
        gio = CDLL("libgio-2.0.so.0")
        codec = CDLL("libjson-glib-1.0.so.0")

        def bind(function, restype, *args):
            function.restype, function.argtypes = restype, args
            return function

        ptr, text = c_void_p, c_char_p
        self._parse = bind(gio.g_variant_parse, ptr, text, text, ptr, ptr, ptr)
        self._send = bind(gio.g_dbus_connection_call_sync, ptr, ptr, text, text, text, text,
                          ptr, text, c_int, c_int, ptr, ptr)
        self._encode = bind(codec.json_gvariant_serialize_data, ptr, ptr, ptr)
        self._read = string_at
        self._free = bind(gio.g_free, None, ptr)
        self._unref = bind(gio.g_variant_unref, None, ptr)
        self._release = bind(gio.g_object_unref, None, ptr)
        disconnect = bind(gio.g_dbus_connection_set_exit_on_close, None, ptr, c_int)
        self.connection = bind(gio.g_bus_get_sync, ptr, c_int, ptr, ptr)(1, None, None)  # SYSTEM
        if not self.connection:
            raise OSError("System bus unavailable")
        disconnect(self.connection, 0)

    def close(self):
        self._release(self.connection)

    def _call(self, path, interface, method, signature, args, result):
        remaining = int((self.deadline - time.monotonic()) * 1000)
        if self.stop.is_set() or remaining <= 0:
            return None
        # Only fixed interface names, property names and options are parsed.
        parameters = self._parse(signature, args.encode(), None, None, None)
        if not parameters:
            return None
        try:
            # G_DBUS_CALL_FLAGS_NO_AUTO_START, no interactive authorization.
            reply = self._send(self.connection, _SERVICE.encode(), path.encode(), interface.encode(),
                               method, parameters, result, 1, min(remaining, 250), None, None)
        finally:
            self._unref(parameters)
        if reply:
            try:
                data = self._encode(reply, None)
                if data:
                    try:
                        return json.loads(self._read(data))[0]
                    finally:
                        self._free(data)
            finally:
                self._unref(reply)

    def get(self, path, interface, name):
        return self._call(path, _PROPERTIES, b"Get", b"(ss)", f"('{_SERVICE}.{interface}', '{name}')", b"(v)")

    def attributes(self, drive, interface):
        # SmartGetAttributes returns existing data. Never call SmartUpdate.
        ata = interface == "Drive.Ata"
        options = "'auth.no_user_interaction': <true>" + (", 'nowakeup': <true>" if ata else "")
        return self._call(drive, _SERVICE + "." + interface, b"SmartGetAttributes", b"(a{sv})",
                          "({" + options + "},)", b"(a(ysqiiixia{sv}))" if ata else b"(a{sv})")


def _blank(status="unavailable"):
    return dict(status=status, stale=False, updated=None, protocol=None, temperature=None,
                temperatureSource=None, hours=None, wear=None, unsafeShutdowns=None, mediaErrors=None,
                badSectors=None, pending=None, warnings=[])


def _fresh(report, wall):
    return report["updated"] is not None and -5 <= wall - report["updated"] <= _FRESH


def _alert(report, wall):
    return report["status"] in ("warning", "failing") and _fresh(report, wall)


def _supersedes_alert(report, saved, wall):
    if not _fresh(report, wall) or report["status"] == "unavailable":
        return False
    if report["status"] == "ok":
        # A sleeping ATA drive can omit its attributes. A missing count
        # cannot establish that previously pending sectors were resolved.
        if saved["pending"] and report["pending"] is None and report["badSectors"] != 0:
            return False
        return report["updated"] > saved["updated"]
    return report["updated"] >= saved["updated"]


def _number(value, maximum=2**53 - 1):
    return value if type(value) is int and 0 <= value <= maximum else None


def _nvme(report, get, attributes):
    warnings = get("SmartCriticalWarning")
    if isinstance(warnings, list) and all(isinstance(item, str) for item in warnings):
        report["warnings"] = sorted({item if item in _WARNINGS else "other" for item in warnings})
        report["status"] = "failing" if warnings else "ok"
    report["hours"] = _number(get("SmartPowerOnHours")) or None
    if isinstance(attributes, dict):
        # This is an endurance estimate, not a prediction of failure. It may exceed 100%.
        report["wear"] = _number(attributes.get("percent_used"), 255)
        report["mediaErrors"] = _number(attributes.get("media_errors"))
        report["unsafeShutdowns"] = _number(attributes.get("unsafe_shutdowns"))


def _ata(report, get, attributes):
    failing = get("SmartFailing")
    seconds = _number(get("SmartPowerOnSeconds"))
    report["hours"] = seconds // 3600 if seconds else None
    report["badSectors"] = _number(get("SmartNumBadSectors"))
    # ATA IDs are vendor-specific. Only accept a named value in sectors.
    if isinstance(attributes, list):
        for row in attributes:
            if (isinstance(row, list) and len(row) == 9 and row[1] == "current-pending-sector"
                    and row[7] == 3):
                report["pending"] = _number(row[6])
                break
    if failing is True:
        report["status"] = "failing"
    elif _number(get("SmartNumAttributesFailing")) or report["pending"]:
        report["status"] = "warning"
    elif failing is False:
        report["status"] = "ok"


def _active(controller, nvme):
    if nvme:
        return (_text(controller / "state") == "live"
                and _text(controller / "device/power/runtime_status") == "active")
    return (_text(controller / "state") == "running"
            and _text(controller / "power/runtime_status") == "active")


def _temperature(controller):
    # Never query ATA drivetemp, which can spin up a sleeping disk. Limit the
    # fallback to an active NVMe controller with runtime suspension disabled.
    if _text(controller / "device/power/control") != "on" or not _active(controller, True):
        return None
    for hwmon in controller.glob("hwmon*"):
        if _text(hwmon / "name") == "nvme" and _text(hwmon / "temp1_label") == "Composite":
            value = _text(hwmon / "temp1_input")
            if re.fullmatch(r"-?[0-9]{1,6}", value) and -40000 <= int(value) <= 150000:
                return round(int(value) / 1000, 1)


def _smart(bus, disk, size, nvme):
    block = _BASE + "block_devices/" + disk.name
    device = _text(disk / "dev")
    if not re.fullmatch(r"[0-9]{1,4}:[0-9]{1,7}", device):
        return None
    number = os.makedev(*map(int, device.split(":")))
    if bus.get(block, "Block", "DeviceNumber") != number or bus.get(block, "Block", "Size") != size:
        return None
    drive = bus.get(block, "Block", "Drive")
    if not isinstance(drive, str) or not re.fullmatch(_BASE + r"drives/[A-Za-z0-9_]+", drive):
        return None
    interface = "NVMe.Controller" if nvme else "Drive.Ata"

    def get(name):
        return bus.get(drive, interface, name)

    stamp = _number(get("SmartUpdated"))
    if not stamp or (not nvme and (get("SmartSupported") is not True or get("SmartEnabled") is not True)):
        return None
    report = _blank()
    report.update(updated=stamp, protocol="nvme" if nvme else "ata")
    kelvin = get("SmartTemperature")
    if type(kelvin) in (int, float) and 233.15 <= kelvin <= 423.15:
        report.update(temperature=round(kelvin - 273.15, 1), temperatureSource="smart")
    attributes = bus.attributes(drive, interface) if _active(disk / "device", nvme) else None
    (_nvme if nvme else _ata)(report, get, attributes)
    # Reject a report spanning two service snapshots or a changed block link.
    if get("SmartUpdated") == stamp and bus.get(block, "Block", "Drive") == drive:
        return report


def _identity(root, device):
    name, size = device.get("name"), device.get("size")
    if not isinstance(name, str) or not re.fullmatch(r"(?:sd|hd)[a-z]{1,3}|nvme[0-9]+n[0-9]+", name):
        return None
    sequence = _text(root / name / "diskseq")
    if re.fullmatch(r"[1-9][0-9]{0,19}", sequence) and _number(size):
        return name, size, sequence


def _batch(root, keys, stop, results):
    try:
        bus = _Bus(stop)
    except (AttributeError, OSError):
        bus = None
    try:
        for key in keys:
            if stop.is_set() or (bus and time.monotonic() >= bus.deadline):
                break
            # An attempted lookup (including a failed one) should be cached.
            # Drives beyond the deadline still need their first chance.
            results[key] = None
            name, size, sequence = key
            disk, nvme = root / name, name.startswith("nvme")
            try:
                report = (bus and _smart(bus, disk, size, nvme)) or _blank()
                if not stop.is_set() and nvme and report["temperature"] is None:
                    value = _temperature(disk / "device")
                    if value is not None:
                        report.update(temperature=value, temperatureSource="hwmon")
                if _text(disk / "diskseq") == sequence:
                    results[key] = report
            except (OSError, ValueError, OverflowError):
                continue
    finally:
        if bus:
            bus.close()


class DriveHealth:
    """Fetch reports only for Storage or Insights. No polling loop."""

    def __init__(self, sys=Path("/sys")):
        self._root = sys / "block"
        self._cache = {}
        self._worker = None
        self._stop = Event()

    def close(self):
        self._stop.set()
        self._cache.clear()

    def _finish(self, wall):
        # Back off the whole batch only if the worker made no progress.
        for key in self._pending:
            if self._results and key not in self._results:
                continue
            report = self._results.get(key) or _blank()
            if key in self._cache:
                saved = self._cache[key][1]
                # A timeout, missing attributes or an older snapshot cannot
                # clear a warning. Keep its original SMART timestamp.
                if _alert(saved, wall) and not _supersedes_alert(report, saved, wall):
                    report = saved
            self._cache[key] = self._started, report
        self._worker = self._results = self._pending = None

    def _pending_alerts(self, wall):
        # An unfinished capacity scan tells us nothing about removals. Show
        # only live warnings, without reusing mount state, links or actions.
        rows = []
        for (name, size, sequence), (_, report) in self._cache.items():
            if not _alert(report, wall):
                continue
            disk = self._root / name
            if (size % 512 == 0 and _text(disk / "size") == str(size // 512)
                    and _text(disk / "diskseq") == sequence):
                health = dict(report, warnings=report["warnings"].copy())
                rows.append(dict(name=name, size=size, model="", usb=False, state="unavailable",
                                 volumes=[], health=health))
        return rows

    def sample(self, now, devices, *, refresh=True):
        """None means inventory pending. A completed empty inventory is []."""
        if self._stop.is_set():
            return devices if devices is not None else []
        wall = time.time()
        if self._worker and not self._worker.is_alive():
            self._finish(wall)
        if devices is None:
            return self._pending_alerts(wall)
        if not devices:
            self._cache.clear()
            if self._worker:
                self._pending = []
            return devices
        # Keep fresh warnings visible in Overview without starting any work
        # or even looking up device identities in the ordinary quiet case.
        if not refresh and not any(_alert(row, wall) for _, row in self._cache.values()):
            return devices
        # CLOCK_MONOTONIC pauses during suspend. Expire cached readings (even
        # hwmon temperatures without a SMART timestamp) across actual sleep.
        boot = time.clock_gettime(time.CLOCK_BOOTTIME)

        def age(start):
            return max(now - start[0], boot - start[1]) if now >= start[0] else -1

        keys = [_identity(self._root, device) for device in devices]
        # Preserve input order so the primary disk gets the first chance within
        # the batch budget. Keep a valid report on screen during a refresh.
        current = dict.fromkeys(key for key in keys if key)
        if self._worker:
            # A late SMART reply cannot revive a confirmed removal. Leave
            # the worker's own list intact while it finishes its batch.
            self._pending = [key for key in self._pending if key in current]
        self._cache = {k: v for k, v in self._cache.items() if k in current
                       and (0 <= age(v[0]) < _CACHE + _BUDGET or _alert(v[1], wall))}
        due = [key for key in current if key not in self._cache or age(self._cache[key][0]) >= _CACHE]
        if refresh and not self._worker and due:
            self._pending = due
            self._started, self._results = (now, boot), {}
            self._worker = Thread(target=_batch, daemon=True, args=(self._root, due, self._stop, self._results))
            try:
                self._worker.start()
            except RuntimeError:
                self._finish(wall)
        rows = []
        for key, device in zip(keys, devices):
            if key in self._cache:
                saved = self._cache[key][1]
                health = dict(saved, warnings=saved["warnings"].copy())
                if health["updated"] and not _fresh(health, wall):
                    health.update(status="stale", stale=True)
            else:
                checking = key and self._worker and 0 <= age(self._started) <= _BUDGET
                health = _blank("checking" if checking else "unavailable")
            if refresh or health["status"] in ("warning", "failing"):
                rows.append(dict(device, health=health))
            else:
                rows.append(device)
        return rows
