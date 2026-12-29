"""Linux system metrics. Missing counters and intervals without a baseline are null."""

import re
import time
from pathlib import Path

from .kernel import read_text as _text
from .network import Network
from .video import Nvidia


def _number(path, divisor=1):
    try:
        value = int(_text(path))
        return value if divisor == 1 else value / divisor
    except (ValueError, OverflowError):
        return None


def _percent(value):
    return value if value is not None and 0 <= value <= 100 else None


def _item(kind, value, facts, name="", **extra):
    return dict(kind=kind, key=kind, name=name, value=value, facts=facts) | extra


def _pressure(proc, resource):
    # PSI "some" is the fraction of time one or more tasks stalled.
    data = _text(proc / "pressure" / resource)
    match = re.search(r"^some\s+avg10=([0-9]+(?:\.[0-9]+)?)\b", data, re.M)
    if match and (value := _percent(float(match[1]))) is not None:
        return [["Pressure (10s)", value, "%"]]
    return []


def _cpu_info(proc):
    name, cores = "", set()
    for paragraph in _text(proc / "cpuinfo").split("\n\n"):
        fields = {}
        for line in paragraph.splitlines():
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
        if not name:
            name = fields.get("model name") or fields.get("Hardware", "")
        if "core id" in fields:
            cores.add((fields.get("physical id"), fields["core id"]))
    return name, len(cores) or None


def _cpu_sensors(sys):
    for pattern, label, kinds, counter in (
        ("hwmon/hwmon*", "name", {"coretemp", "k10temp", "zenpower", "cpu_thermal"}, "temp1_input"),
        ("thermal/thermal_zone*", "type", {"x86_pkg_temp", "cpu-thermal", "cpu_thermal"}, "temp"),
    ):
        sensors = []
        for path in (sys / "class").glob(pattern):
            source = path / label
            kind = _text(source)
            if kind in kinds:
                sensors.append((source, kind, path / counter))
        if sensors:
            return sensors
    return []


def _cpu_times(proc, *, aggregate=False):
    counters = {}
    for line in _text(proc / "stat").splitlines():
        if not line.startswith("cpu"):
            break
        cpu, *fields = line.split()
        if len(fields) < 4 or (cpu != "cpu" and not cpu[3:].isdecimal()):
            continue
        try:
            # Guest times are included in user and nice. Treat iowait as idle.
            ticks = list(map(int, fields[:8]))
        except ValueError:
            continue
        total = sum(ticks)
        idle = ticks[3] + (ticks[4] if len(ticks) > 4 else 0)
        counters[cpu] = (total - idle, total)
        if aggregate and cpu == "cpu":
            break
    return counters


def _memory(proc, *, history=False):
    amounts = {}
    for line in _text(proc / "meminfo").splitlines():
        if not line.lstrip().startswith(("Mem", "Swap")):
            continue
        fields = line.split()
        if len(fields) == 3 and fields[2] == "kB" and fields[1].isdecimal():
            amounts[fields[0].rstrip(":")] = int(fields[1]) * 1024
    total, available = amounts.get("MemTotal"), amounts.get("MemAvailable")
    swap, free = amounts.get("SwapTotal"), amounts.get("SwapFree")
    used = total - available if total and available is not None and available <= total else None
    value = 100 * used / total if used is not None else None
    if history:
        return _item("memory", value, [])
    facts = [["Used", used, "B"], ["Available", available, "B"], ["Total", total, "B"]]
    if swap is not None:
        swapped = swap - free if free is not None and free <= swap else None
        facts.extend([["Swap used", swapped, "B"], ["Swap total", swap, "B"]])
    return _item("memory", value, facts + _pressure(proc, "memory"))


def _traffic(kind, current, previous, elapsed, labels, *, resets=()):
    rates, totals = [None, None], [None, None]
    partial = []
    for index in range(2):
        if current:
            totals[index] = sum(pair[index] for pair in current.values())
        if elapsed > 0:
            deltas = [pair[index] - previous[name][index] for name, pair in current.items()
                      if name in previous and name not in resets and pair[index] >= previous[name][index]]
            if deltas:
                rates[index] = sum(deltas) / elapsed
                # Keep known speeds, but distinguish a reset or a change of
                # devices from a complete interval, even if the rest were idle.
                if len(deltas) != len(current) or len(deltas) != len(previous):
                    partial.append(labels[index])
    facts = [[labels[i], rates[i], "B/s"] for i in range(2)]
    facts.extend([labels[i + 2], totals[i], "B"] for i in range(2))
    item = _item(kind, sum(rates) if None not in rates else None, facts)
    if partial:
        if item["value"] is not None:
            partial.append(kind)
        item["partialRates"] = partial
    return item


def _battery(sys):
    packs = [p for p in sorted((sys / "class/power_supply").glob("*"))
             if _text(p / "type") == "Battery" and _text(p / "scope") != "Device"
             and _text(p / "present") != "0"]
    if not packs:
        return []
    capacities = [_percent(_number(p / "capacity")) for p in packs]
    value = sum(capacities) / len(packs) if None not in capacities else None
    # Weight multiple batteries by actual energy capacity when possible.
    remaining = [_number(p / "energy_now") for p in packs]
    full = [_number(p / "energy_full") for p in packs]
    if (all(n is not None and n >= 0 for n in remaining)
            and all(n is not None and n > 0 for n in full)
            and (value is None or len(packs) > 1)):
        value = _percent(100 * sum(remaining) / sum(full))
    statuses = sorted(set(filter(None, (_text(p / "status") for p in packs))))
    facts = [["Status", ", ".join(statuses) or None, ""]]
    powers = [_number(p / "power_now", 1_000_000) for p in packs]
    if None not in powers:
        facts.append(["Power", sum(powers), "W"])
    name = _text(packs[0] / "model_name") if len(packs) == 1 else ""
    return [_item("battery", value, facts, name)]


_VENDORS = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}
_PCI_ADDRESS = re.compile(r"[0-9a-fA-F]+:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]")
_PCI_IDS = re.compile(r"pci:v0000([0-9a-fA-F]{4})d0000([0-9a-fA-F]{4})")
_PCI_ID = re.compile(r"0x[0-9a-fA-F]{4}")
_AWAKE = ("active", "unsupported")
_HISTORY_SENSORS = {"load", "temperature"}
_SUMMARY_SENSORS = _HISTORY_SENSORS | {"total"}
_LIVE_SENSORS = _SUMMARY_SENSORS | {"power", "clock"}


def _gpu_identity(device):
    # A PCI modalias gives both IDs in one read, even for a sleeping card.
    match = _PCI_IDS.match(_text(device / "modalias"))
    if match:
        return "0x" + match[1].lower(), "0x" + match[2].lower()
    return _text(device / "vendor"), _text(device / "device")


def _gpu_awake(address, state, *, history=False):
    # Only live readings on platform devices allow a missing runtime PM
    # interface. An unknown PCI power state never authorizes a query.
    return state in _AWAKE or (not state and not history and not _PCI_ADDRESS.fullmatch(address))


def _pci_name(database, vendor, model):
    """Consult the system hardware database only for names missing in sysfs."""
    brand = _VENDORS.get(vendor, "GPU")
    if vendor and model:
        try:
            with database.open(errors="replace") as records:
                for row in records:
                    if row.startswith(vendor.removeprefix("0x") + " "):
                        break
                for row in records:
                    if row.startswith("#") or not row.strip():
                        continue
                    if not row.startswith("\t"):
                        break
                    if row.startswith("\t" + model.removeprefix("0x") + " "):
                        description = row[5:].strip()
                        retail = re.search(r"\[((?:Radeon|GeForce|Quadro|Arc)[^\]]+)\]", description)
                        return brand + " " + (retail[1] if retail else description)
        except OSError:
            pass
    return (brand + " " + model).strip()


def _driver(device):
    try:
        return (device / "driver").readlink().name
    except OSError:
        return ""


# Physical DRM connectors only. Writeback and virtual outputs are not displays.
_OUTPUT = re.compile(r"(?:VGA|DVI-[IAD]|Composite|SVIDEO|LVDS|Component|DIN|DP|HDMI-[AB]|"
                     r"TV|eDP|DSI|DPI|SPI|USB)-[0-9]+(?:-[0-9]+)*")


def _display_count(device, outputs):
    if not outputs:
        return None
    count = 0
    for owner, paths in outputs:
        # DRM numbers can be reassigned while asleep. Don't query another
        # device's connectors, even when their names have stayed the same.
        try:
            if not owner.samefile(device):
                return None
        except OSError:
            return None
        for output in paths:
            # Check the software enable flag before asking about hotplug status.
            enabled = _text(output / "enabled")
            if enabled == "disabled":
                continue
            status = _text(output / "status")
            if status == "disconnected":
                continue
            if enabled != "enabled" or status != "connected":
                return None
            count += 1
    return count


def _graphics(sys):
    # PCI display class includes VGA and headless 3D controllers. A DRM
    # card can have several outputs and render nodes for the same device.
    devices = {}
    for device in (sys / "bus/pci/devices").glob("*"):
        if _text(device / "class").startswith("0x03"):
            devices[device.name] = device
    cards, outputs = {}, {}
    drm = sys / "class/drm"
    for card in drm.glob("card[0-9]*"):
        name, _, connector = card.name.partition("-")
        if not name[4:].isdecimal():
            continue
        if connector:
            if _OUTPUT.fullmatch(connector):
                outputs.setdefault(name, []).append(card)
            continue
        try:
            device = (card / "device").resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        devices.setdefault(device.name, device)
        cards[name] = device.name
    by_device = {}
    for card, paths in outputs.items():
        if card in cards:
            by_device.setdefault(cards[card], []).append((drm / card / "device", paths))
    return dict(sorted(devices.items())), by_device


def _gpu_counter(path, bits=32):
    value = _number(path)
    return value if value is not None and 0 <= value < 2**bits - 1 else None


def _driver_metrics(device, metrics, *, fan=True, history=False, compact=False):
    """Fill gaps from sysfs. All live pages retain the graphics memory summary."""
    compact = compact or history
    if "load" not in metrics:
        metrics["load"] = _percent(_number(device / "gpu_busy_percent"))
    if not history and "total" not in metrics:
        used = _gpu_counter(device / "mem_info_vram_used", 64)
        total = _gpu_counter(device / "mem_info_vram_total", 64)
        if total:
            metrics["total"] = total
        if used is not None and (total is None or used <= total):
            metrics["used"] = used
    if compact and "temperature" in metrics:
        return metrics
    for monitor in (device / "hwmon").glob("hwmon*"):
        if "temperature" not in metrics:
            value = _number(monitor / "temp1_input", 1000)
            if value is not None and -50 <= value <= 150:
                metrics["temperature"] = value
        if compact:
            if "temperature" in metrics:
                break
            continue
        power = "package" if _text(monitor / "power1_label") == "PPT" else "power"
        for key, filename, scale in (
            (power, "power1_average", 1_000_000),
            (power, "power1_input", 1_000_000),
            ("clock", "freq1_input", 1_000_000),
            ("rpm", "fan1_input", 1),
        ):
            if key == "rpm" and (not fan or "fan" in metrics):
                continue
            if key not in metrics and (value := _gpu_counter(monitor / filename)) is not None:
                metrics[key] = value / scale if scale != 1 else value
    if not compact and "clock" not in metrics:
        for path in device.glob("drm/card[0-9]*/gt_cur_freq_mhz"):
            if (value := _gpu_counter(path)) is not None:
                metrics["clock"] = value
                break
    return metrics


class Instruments:
    def __init__(self, proc=Path("/proc"), sys=Path("/sys"),
                 pci_ids=Path("/usr/share/hwdata/pci.ids")):
        self.proc, self.sys = proc, sys
        self._pci_ids = pci_ids
        self.drive_health = None
        self.volumes = None
        self._nvidia = Nvidia()
        self.reset()

    def reset(self):
        """Reset live rate baselines on resume, retaining passive drive reports."""
        self.release_handles()
        self._last = None
        self._ticks, self._disk, self._net = {}, {}, {}
        self._refresh = None
        self._names = {}
        self.storage = None
        self.network = Network(self.proc, self.sys)

    def release_handles(self):
        """A frozen page needs neither a driver session nor a mount watcher."""
        self._selected_gpu = None
        self._nvidia.close()
        # A slow filesystem may still hold the single scan slot. Discard
        # results from the old workspace without starting a second scan.
        if self.volumes is not None:
            self.volumes.reset()

    def close(self):
        self.release_handles()
        if self.drive_health is not None:
            self.drive_health.close()

    def gpu_apps(self, key, now):
        """Request process readings only for the GPU opened on this tick."""
        address = self._selected_gpu
        if not address or key != "gpu:" + address or now != self._last:
            return None
        device = self._devices[address]
        if (not _PCI_ADDRESS.fullmatch(address) or _text(device / "vendor") != "0x10de"
                or _driver(device) != "nvidia"
                or _text(device / "power/runtime_status") not in _AWAKE):
            return None
        # A runtime-managed card released at the end of read() must remain
        # free to suspend after the on-demand query as well.
        release = not self._nvidia.active
        try:
            return self._nvidia.apps(address)
        finally:
            if release:
                self._nvidia.close()

    def _discover(self):
        self._sensors = _cpu_sensors(self.sys)
        self._devices, self._outputs = _graphics(self.sys)
        self._displays = {}
        self._names = {key: self._names[key] for key in self._devices if key in self._names}

    def host_ticks(self):
        """Total CPU time for this reading, including idle time, in clock ticks."""
        cpu = self._ticks.get("cpu")
        return cpu[1] if cpu else None

    def _cpu(self, *, history=False, compact=False):
        previous = self._ticks
        ticks = self._ticks = _cpu_times(self.proc, aggregate=history)

        def load(cpu):
            current, last = ticks.get(cpu), previous.get(cpu)
            if not current or not last:
                return None
            busy, total = current[0] - last[0], current[1] - last[1]
            if total > 0 and busy >= 0:
                return min(100, 100 * busy / total)
            return None

        value = load("cpu")
        # A reused hwmon or thermal zone number can now belong to a GPU.
        temps = [_number(path, 1000) for source, kind, path in self._sensors if _text(source) == kind]
        temperature = max((v for v in temps if v is not None and -50 <= v <= 150), default=None)
        facts = [["Temperature", temperature, "°C"]]
        if history:
            return _item("cpu", value, facts)
        logical = len(ticks) - ("cpu" in ticks)
        facts.append(["Logical CPUs", logical or None, ""])
        if self._physical:
            facts.append(["Physical cores", self._physical, ""])
        meter = _item("cpu", value, facts + _pressure(self.proc, "cpu"), self._name)
        # Keep every tick baseline for the first reading back on the CPU page.
        if not compact:
            # Preserve CPU numbers if a logical processor goes offline.
            last = max((int(key[3:]) for key in ticks if key != "cpu"), default=-1)
            meter["cores"] = [load(f"cpu{i}") for i in range(last + 1)]
        return meter

    def _gpu_metrics(self, address, device, nvidia, *, fan=False, history=False, identify=False, compact=False):
        metrics = {}
        status = device / "power/runtime_status"
        if nvidia:
            metrics = self._nvidia.read(address, fan=fan, history=history, identify=identify, compact=compact)
            # Even a successful last query can race runtime suspend. Check
            # before either the sysfs fallback or connector discovery.
            state = _text(status)
            if metrics is None or state not in _AWAKE:
                return None, state
            required = _HISTORY_SENSORS if history else _SUMMARY_SENSORS if compact else _LIVE_SENSORS
            if required.issubset(metrics) and (not fan or "fan" in metrics):
                return metrics, state
        metrics = _driver_metrics(device, metrics, fan=fan, history=history, compact=compact)
        state = _text(status)
        if not _gpu_awake(address, state, history=history):
            return None, state
        return metrics, state

    def _gpu(self, address, device, *, fan, compact):
        identity = _gpu_identity(device)
        vendor, model = identity
        cached, name = self._names.get(address, (None, ""))
        if cached != identity:
            name = ""
            self._displays.pop(address, None)
            # PCI slots can change hands between the 30-second discovery
            # passes. Recheck the class before polling a replacement.
            if (cached is not None and device.parent == self.sys / "bus/pci/devices"
                    and not _text(device / "class").startswith("0x03")):
                return None
        pci = _PCI_ADDRESS.fullmatch(address)
        state = _text(device / "power/runtime_status")
        identify = address not in self._displays
        metrics = None
        nvidia = False
        if _gpu_awake(address, state):
            nvidia = pci and vendor == "0x10de" and _driver(device) == "nvidia"
            metrics, state = self._gpu_metrics(address, device, nvidia, fan=fan, identify=identify,
                                               compact=compact)
        if metrics is None:
            self._displays.pop(address, None)
            metrics = {}
            nvidia = False
        elif identify:
            self._displays[address] = _display_count(device, self._outputs.get(address))
            name = metrics.get("name") or _text(device / "product_name") or name
        sleeping = state in {"suspended", "suspending", "resuming"}
        can_list_apps = bool(nvidia and self._nvidia.active)
        if not name:
            name = _pci_name(self._pci_ids, vendor, model)
        self._names[address] = identity, name
        facts = []
        for key, label, unit in (
            ("temperature", "Temperature", "°C"), ("used", "VRAM used", "B"),
            ("total", "VRAM total", "B"), ("power", "Power", "W"),
            ("package", "Package power", "W"),
            ("memoryActivity", "Memory activity", "%"), ("encoder", "Video encode", "%"),
            ("decoder", "Video decode", "%"), ("powerLimit", "Power limit", "W"),
            ("clock", "Clock", "MHz"), ("fan", "Fan", "%"), ("rpm", "Fan", "RPM"),
        ):
            if metrics.get(key) is not None:
                facts.append([label, metrics[key], unit])
        for flag, label in (("thermalSlowdown", "Heat limiting clocks"), ("powerCapped", "Power limiting clocks")):
            if flag in metrics:
                facts.append([label, metrics[flag], ""])
        if pci:
            facts.append(["PCI address", address, ""])
        item = _item("gpu", metrics.get("load"), facts, name, key="gpu:" + address,
                     sleeping=sleeping, displays=self._displays.get(address), canListApps=can_list_apps)
        # The display name can change on wake. Only a validated vendor
        # and device pair can establish a different model in the same slot.
        if pci and _PCI_ID.fullmatch(vendor) and _PCI_ID.fullmatch(model):
            item["chip"] = f"{vendor[2:]}:{model[2:]}".lower()
        return item

    def history_sample(self):
        """A short sample for a closed panel. Skip storage, networks and idle GPUs."""
        self._ticks = _cpu_times(self.proc, aggregate=True)
        self._discover()
        result = [_memory(self.proc, history=True)]
        for address, device in self._devices.items():
            if _text(device / "power/runtime_status") not in _AWAKE:
                continue
            # No display, name, power, fan, memory or clock queries here.
            nvidia = (_PCI_ADDRESS.fullmatch(address) and _text(device / "vendor") == "0x10de"
                      and _driver(device) == "nvidia")
            metrics, _ = self._gpu_metrics(address, device, nvidia, history=True)
            if metrics is None:
                continue
            result.append(_item("gpu", metrics.get("load"), [["Temperature", metrics.get("temperature"), "°C"]],
                                key="gpu:" + address))
        self._nvidia.close()
        time.sleep(.1)
        result.append(self._cpu(history=True))
        return result

    def read(self, now: float, *, detail=None, refresh_storage=False, gpu_fan=True):
        """The panel requests fans for expanded GPU details. Standalone reads keep all sensors."""
        elapsed = now - self._last if self._last is not None else 0
        self._last = now
        if self._refresh is None or now >= self._refresh:
            self._name, self._physical = _cpu_info(self.proc)
            self._discover()
            self._refresh = now + 30
        # Closed-bar history reads never load the storage or disk service code.
        if self.storage is None:
            from .storage import Storage
            from .volumes import Volumes
            from .drive_health import DriveHealth
            self.storage = Storage(self.proc, self.sys)
            if self.volumes is None:
                self.volumes = Volumes(self.proc, sys=self.sys, background=True)
            if self.drive_health is None:
                self.drive_health = DriveHealth(sys=self.sys)
        drives, net = self.storage.sample(now), self.network.sample()
        disks, links = self.storage.totals, self.network.totals
        disk = _traffic("disk", disks, self._disk, elapsed, ("Read", "Write", "Read total", "Write total"),
                        resets=self.storage.resets)
        disk["drives"] = drives
        disk["volumes"] = self.volumes.sample(now, viewing=detail == "disk",
                                              changed=refresh_storage or disks.keys() != self._disk.keys())
        devices = self.volumes.devices
        disk["devices"] = self.drive_health.sample(
            now, None if self.volumes.pending and not devices else devices, refresh=detail in ("disk", "insights"))
        disk["facts"].extend(_pressure(self.proc, "io"))
        network = _traffic("network", links, self._net, net["seconds"] or 0,
                           ("Download", "Upload", "Received", "Sent"))
        network.update(net)
        if net["retransmits"] is not None:
            network["facts"].append(["TCP retransmits", net["retransmits"], ""])
        self._disk, self._net = disks, links
        # Leaving Tasks or Insights always requests a fresh snapshot. Other
        # pages can open technical details while browsing a paused sample.
        compact = detail in ("tasks", "insights")
        graphics = []
        self._selected_gpu = None
        nvidia = []
        for address, device in self._devices.items():
            selected = detail == "gpu:" + address
            # On non-PCI devices the fan may be the only fact that makes
            # Technical details available. Keep sampling it on selection.
            fan = detail is None or (selected and (gpu_fan or not _PCI_ADDRESS.fullmatch(address)))
            meter = self._gpu(address, device, fan=fan, compact=compact) if device.exists() else None
            if meter is None:
                self._displays.pop(address, None)
                self._names.pop(address, None)
                self._refresh = None
                continue
            graphics.append(meter)
            if meter["canListApps"]:
                nvidia.append(device)
                if selected:
                    self._selected_gpu = address
        # Don't hold driver handles across samples on runtime-managed cards.
        if self._nvidia.active and (not nvidia or any(_text(p / "power/control") == "auto" for p in nvidia)):
            self._nvidia.close()
        batteries = _battery(self.sys)
        # Keep the system tick total near the following process scan. A slow
        # graphics driver query should not fall between these two readings.
        cpu = self._cpu(compact=compact)
        return [cpu, _memory(self.proc), *graphics, disk, network, *batteries]
