"""Synthetic procfs, sysfs and NVML only. No driver or desktop required."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.gpu_apps import Clients
from engine.instruments import Instruments, _number, _pci_name, _text


def facts(item):
    return {key: (value, unit) for key, value, unit in item["facts"]}


class Driver:
    def __init__(self):
        self.calls = []
        self.closed = 0

    def nvmlInit_v2(self):
        return 0

    def nvmlShutdown(self):
        self.closed += 1
        return 0

    def nvmlDeviceGetHandleByPciBusId_v2(self, address, out):
        self.calls.append(address.value)
        out._obj.value = 0x100000001
        return 0

    def nvmlDeviceGetName(self, handle, buffer, size):
        buffer.value = b"NVIDIA Test"
        return 0

    def nvmlDeviceGetUtilizationRates(self, handle, out):
        out._obj.gpu = 0
        return 0

    def nvmlDeviceGetMemoryInfo(self, handle, out):
        out._obj.used, out._obj.total = 2**33 + 435 * 2**20, 2**34
        return 0

    def nvmlDeviceGetMemoryInfo_v2(self, handle, out):
        if out._obj.version != 0x02000028:
            return 2
        out._obj.used, out._obj.total = 2**33, 2**34
        out._obj.reserved = 435 * 2**20
        return 0

    def nvmlDeviceGetTemperature(self, handle, sensor, out):
        out._obj.value = 46
        return 0

    def nvmlDeviceGetClockInfo(self, handle, domain, out):
        out._obj.value = 1090
        return 0

    def nvmlDeviceGetPowerUsage(self, handle, out):
        out._obj.value = 88030
        return 0

    def nvmlDeviceGetFanSpeed(self, handle, out):
        out._obj.value = 47
        return 0


class InstrumentsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.monitor = Instruments(self.base / "proc", self.base / "sys", self.base / "pci.ids")
        self.addCleanup(self.monitor.close)

    def write(self, path, value):
        target = self.base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(value))

    def sample(self, now, **options):
        items = self.monitor.read(now, **options)
        result = {item["key"]: item for item in items}
        self.assertEqual(len(items), len(result))
        return result

    @patch("engine.instruments.time.sleep")
    @patch("engine.video.CDLL")
    def test_nvidia_history_skips_extra_driver_queries(self, loader, wait):
        driver = loader.return_value = Driver()
        self.gpu("0000:03:00.0", "0x10de", "nvidia")
        with patch.object(driver, "nvmlDeviceGetName") as name, patch.object(driver, "nvmlDeviceGetPowerUsage") as power, \
                patch("engine.instruments._display_count") as displays, patch("engine.video.extra") as extra:
            gpu, = (row for row in self.monitor.history_sample() if row["kind"] == "gpu")
            self.assertEqual(gpu["value"], 0)
            self.assertEqual(facts(gpu), {"Temperature": (46, "°C")})
            for query in (name, power, displays, extra):
                query.assert_not_called()

    def test_absent_data(self):
        items = self.sample(0)
        self.assertEqual(set(items), {"cpu", "memory", "disk", "network"})
        self.assertTrue(all(item["value"] is None for item in items.values()))

    @patch("engine.instruments.time.sleep")
    def test_closed_bar_samples_only_active_resources(self, wait):
        self.write("proc/stat", "cpu 10 0 0 30")
        wait.side_effect = lambda _: self.write("proc/stat", "cpu 15 0 0 45")
        self.write("proc/meminfo", "MemTotal: 1024 kB\nMemAvailable: 512 kB\n")
        active = self.gpu("0000:03:00.0", "0x1002")
        self.write(active / "gpu_busy_percent", 18)
        for n, state in enumerate(("suspended", "suspending", "resuming", "")):
            dev = self.gpu(f"0000:0{n+4}:00.0", "0x10de", "nvidia")
            self.write(dev / "power/runtime_status", state)
        self.write("sys/class/hwmon/hwmon2/name", "coretemp")
        self.write("sys/class/hwmon/hwmon2/temp1_input", 62250)
        with patch.object(self.monitor._nvidia, "read") as nvml, patch("engine.storage.Storage") as disks, \
                patch("engine.instruments._pressure") as pressure, patch("engine.instruments._cpu_info") as info:
            readings = self.monitor.history_sample()
            nvml.assert_not_called()
            disks.assert_not_called()
            pressure.assert_not_called()
            info.assert_not_called()
        self.assertIsNone(self.monitor.drive_health)
        cpu = next(r for r in readings if r["key"] == "cpu")
        self.assertEqual(facts(cpu), {"Temperature": (62.25, "°C")})
        self.assertNotIn("cores", cpu)
        self.assertEqual({r["key"]: r["value"] for r in readings}, {
            "cpu":25, "memory":50, "gpu:0000:03:00.0":18})

    def test_memory_reads_past_a_page_and_reopens_the_file(self):
        self.write("proc/meminfo", "")
        path = self.base / "proc/meminfo"
        prefix = b"MemTotal: 100 kB\n" + b"Other\xff: 0 kB\n" * 800
        path.write_bytes(prefix + b"  MemAvailable: 20 kB\n")
        self.assertEqual(self.sample(1)["memory"]["value"], 80)
        self.write("proc/new", "MemTotal: 100 kB\nMemAvailable: 75 kB")
        (self.base / "proc/new").replace(path)
        self.assertEqual(self.sample(2)["memory"]["value"], 25)

    def test_cpu_memory_pressure(self):
        self.write("proc/stat", "cpu 10 1 2 3 4 0 0 0 4\ncpu0 10 1 2 3 4 0 0 0 4")
        self.write("proc/cpuinfo", "model name : Example CPU\ncore id : 0\n\ncore id : 0")
        self.write("sys/class/hwmon/hwmon2/name", "coretemp")
        self.write("sys/class/hwmon/hwmon2/temp1_input", 62250)
        self.write("proc/meminfo", "MemTotal: 100 kB\nMemFree: 1 kB\nMemAvailable: 20 kB\n"
                   "SwapTotal: 5 kB\nSwapFree: 3 kB")
        for kind in ("cpu", "memory", "io"):
            self.write("proc/pressure/" + kind, "some avg10=0.52 avg60=0.25\nfull avg10=0.01")
        self.assertIsNone(self.sample(1)["cpu"]["value"])
        self.write("proc/stat", "cpu 12 1 2 10 5 0 0 0 6\ncpu0 12 1 2 10 5 0 0 0 6\ncpu1 0 0 0 1")
        data = self.sample(2)
        self.assertEqual(data["cpu"]["value"], 20)
        self.assertEqual(data["cpu"]["name"], "Example CPU")
        self.assertEqual(data["cpu"]["cores"], [20, None])
        self.assertEqual(facts(data["cpu"])["Physical cores"], (1, ""))
        self.assertEqual(facts(data["cpu"])["Temperature"], (62.25, "°C"))
        self.assertEqual(data["memory"]["value"], 80)
        self.assertEqual(facts(data["memory"])["Swap used"], (2048, "B"))
        for kind in ("cpu", "memory", "disk"):
            self.assertEqual(facts(data[kind])["Pressure (10s)"], (0.52, "%"))

    @patch("engine.network.time.monotonic")
    def test_io_deltas(self, clock):
        # A one-second delay before the first adapter read halves the
        # measured network interval. Disk and request timing stay separate.
        clock.return_value = 1
        for path in ("sys/block/sda/device", "sys/class/net/eth0/device"):
            (self.base / path).mkdir(parents=True)
        self.write("proc/diskstats", "8 0 sda 0 0 10 0 0 0 20 0")
        self.write("proc/net/dev", "eth0: 100 0 0 0 0 0 0 0 100")
        first = self.sample(0)
        self.assertIsNone(first["network"]["value"])
        self.assertIsNone(first["disk"]["value"])
        self.write("proc/diskstats", "8 0 sda 0 0 12 0 0 0 24 0\n8 1 sda1 0 0 12 0 0 0 24 0")
        self.write("proc/net/dev", "eth0: 102 0 0 0 0 0 0 0 120\ntun0: 100 0 0 0 0 0 0 0 10")
        clock.return_value = 2
        data = self.sample(2)
        self.assertEqual(data["disk"]["value"], 1536)
        self.assertEqual(facts(data["disk"])["Read total"], (6144, "B"))
        self.assertEqual(data["network"]["value"], 22)
        self.assertEqual(data["network"]["seconds"], 1)
        self.assertEqual(data["network"]["interfaces"][0]["write"], 20)
        self.assertEqual(facts(data["network"])["Received"], (102, "B"))
        self.write("proc/net/dev", "eth0: 1 0 0 0 0 0 0 0 2")
        clock.return_value = 3
        self.assertIsNone(self.sample(3)["network"]["value"])
        clock.return_value = 4
        self.assertEqual(self.sample(4)["network"]["value"], 0)

    def test_disk_reset_skips_only_the_affected_drive_in_totals(self):
        for name in ("sda", "sdb"):
            (self.base / "sys/block" / name / "device").mkdir(parents=True)
        first = "8 0 sda 9 0 10 0 2 0 2 0 0 0 0\n8 16 sdb 2 0 4 0 1 0 2 0 0 0 0"
        self.write("proc/diskstats", first)
        self.sample(0)
        self.write("proc/diskstats", "8 0 sda 1 0 18 0 2 0 4 0 0 0 0\n8 16 sdb 3 0 6 0 1 0 2 0 0 0 0")
        disk = self.sample(1)["disk"]
        self.assertIsNone(disk["drives"][0]["read"])
        self.assertEqual(disk["drives"][1]["read"], 1024)
        self.assertEqual(disk["value"], 1024)
        self.assertEqual(disk["partialRates"], ["Read", "Write", "disk"])
        self.assertEqual(facts(disk)["Read total"], (24 * 512, "B"))
        complete = self.sample(2)["disk"]
        self.assertEqual(complete["value"], 0)
        self.assertNotIn("partialRates", complete)
        # Reset the first drive again while the other stays idle.
        self.write("proc/diskstats", first.splitlines()[0] + "\n8 16 sdb 3 0 6 0 1 0 2 0 0 0 0")
        idle = self.sample(3)["disk"]
        self.assertEqual(idle["value"], 0)
        self.assertEqual(idle["partialRates"], ["Read", "Write", "disk"])

    @patch("engine.network.time.monotonic")
    def test_partial_adapter_rates_recover_independently(self, clock):
        def sample(at, *pairs):
            clock.return_value = at
            self.write("proc/net/dev", "\n".join(
                f"v{i}: {rx} 0 0 0 0 0 0 0 {tx}" for i, (rx, tx) in enumerate(pairs)))
            return self.sample(at)["network"]

        self.assertNotIn("partialRates", sample(0, (50, 100), (100, 200)))
        rx_reset = sample(1, (2, 108), (100, 208))
        self.assertEqual(rx_reset["partialRates"], ["Download", "network"])
        self.assertEqual(facts(rx_reset)["Download"], (0, "B/s"))
        self.assertEqual(facts(rx_reset)["Upload"], (16, "B/s"))
        self.assertEqual(rx_reset["value"], 16)
        self.assertNotIn("partialRates", sample(2, (3, 110), (101, 208)))
        self.assertEqual(sample(3, (4, 113))["partialRates"], ["Download", "Upload", "network"])
        self.assertEqual(sample(4, (4, 113), (50, 60))["partialRates"], ["Download", "Upload", "network"])
        # No devices with a usable baseline means unavailable, not partial zero.
        missing = sample(5, (1, 114), (1, 60))
        self.assertIsNone(missing["value"])
        self.assertIsNone(facts(missing)["Download"][0])
        self.assertNotIn("partialRates", missing)

    def test_offline_cpu_and_missing_counters(self):
        self.write("proc/stat", "cpu 0 0 0 0\ncpu0 0 0 0 0\ncpu2 0 0 0 0")
        self.sample(0)
        self.write("proc/stat", "cpu 2 0 0 8\ncpu0 0 0 0 5\ncpu2 2 0 0 3")
        self.write("proc/meminfo", "MemTotal: 100 kB\nMemFree: 1 kB")
        item = self.sample(1)
        self.assertEqual(item["cpu"]["cores"], [0, None, 40])
        self.assertEqual(facts(item["cpu"])["Logical CPUs"], (2, ""))
        self.assertIsNone(item["memory"]["value"])

    def test_task_and_insights_ticks_keep_core_baselines_and_cpu_facts(self):
        self.write("proc/cpuinfo", "model name : Example CPU\ncore id : 0")
        self.write("proc/pressure/cpu", "some avg10=6.25")
        self.write("sys/class/hwmon/hwmon2/name", "coretemp")
        self.write("sys/class/hwmon/hwmon2/temp1_input", 52000)
        self.write("proc/stat", "cpu 0 0 0 0\ncpu0 0 0 0 0\ncpu2 0 0 0 0")
        self.assertNotIn("cores", self.sample(0, detail="tasks")["cpu"])
        self.write("proc/stat", "cpu 2 0 0 8\ncpu0 0 0 0 5\ncpu2 2 0 0 3")
        cpu = self.sample(1, detail="insights")["cpu"]
        self.assertNotIn("cores", cpu)
        self.assertEqual((cpu["value"], cpu["name"]), (20, "Example CPU"))
        self.assertEqual(facts(cpu), {"Temperature": (52, "°C"), "Pressure (10s)": (6.25, "%"),
                                      "Logical CPUs": (2, ""), "Physical cores": (1, "")})
        self.write("proc/stat", "cpu 7 0 0 13\ncpu0 1 0 0 9\ncpu2 6 0 0 4")
        self.assertEqual(self.sample(2, detail="")["cpu"]["cores"], [20, None, 80])
        self.monitor.reset()
        self.assertEqual(self.sample(3, detail="cpu")["cpu"]["cores"], [None, None, None])

    def test_task_totals_follow_the_latest_aggregate_including_missing_samples(self):
        self.assertIsNone(self.monitor.host_ticks())
        self.write("proc/stat", "cpu 10 2 3 5 1 2 3 4 8 2\ncpu0 10 2 3 5")
        self.sample(1, detail="tasks")
        self.assertEqual(self.monitor.host_ticks(), 30)  # Guest time is already included.
        self.write("proc/stat", "cpu0 20 0 0 40")
        self.sample(2, detail="insights")
        self.assertIsNone(self.monitor.host_ticks())
        self.write("proc/stat", "cpu 30 0 0 50")
        self.sample(3, detail="memory")
        self.assertEqual(self.monitor.host_ticks(), 80)
        self.monitor.reset()
        self.assertIsNone(self.monitor.host_ticks())

    def test_reassigned_cpu_sensor_is_not_read(self):
        for node, kind, name, value in (
            ("hwmon/hwmon2", "name", "coretemp", "temp1_input"),
            ("thermal/thermal_zone0", "type", "x86_pkg_temp", "temp"),
        ):
            with self.subTest(node=node):
                sensor = self.base / "sys/class" / node
                self.write(sensor / kind, name)
                self.write(sensor / value, 42000)
                self.monitor.reset()
                self.assertEqual(facts(self.sample(0)["cpu"])["Temperature"], (42, "°C"))
                self.write(sensor / kind, "amdgpu")
                self.write(sensor / value, 77000)
                with patch("engine.instruments._text", wraps=_text) as reads:
                    cpu = self.sample(1)["cpu"]
                    self.assertNotIn(sensor / value, [c.args[0] for c in reads.call_args_list])
                    self.assertEqual(facts(cpu)["Temperature"], (None, "°C"))

    def test_gpu_discovery_and_suspend(self):
        self.sample(0)
        card = self.gpu("0000:04:00.0", "0x1002")
        self.write(card / "gpu_busy_percent", 999)
        self.write(card / "hwmon/hwmon2/temp1_input", 52500)
        item = self.sample(31)["gpu:0000:04:00.0"]
        self.assertIsNone(item["value"])
        self.assertEqual(facts(item)["Temperature"], (52.5, "°C"))
        self.write(card / "power/runtime_status", "suspended")
        with patch("engine.instruments._driver_metrics") as sensors:
            item = self.sample(32)["gpu:0000:04:00.0"]
            self.assertTrue(item["sleeping"])
            self.assertNotIn("Temperature", facts(item))
            sensors.assert_not_called()
        self.write(card / "power/runtime_status", "active")
        self.write(card / "gpu_busy_percent", 21)
        resumed = self.sample(33)["gpu:0000:04:00.0"]
        self.assertFalse(resumed["sleeping"])
        self.assertEqual(resumed["value"], 21)

    @patch("engine.video.CDLL")
    def test_unknown_pci_power_state_is_unavailable(self, loader):
        for index, state in enumerate(("", "error", "unknown", None)):
            vendor, driver = ("0x10de", "nvidia") if index % 2 else ("0x1002", "amdgpu")
            card = self.gpu(f"0000:0{index}:00.0", vendor, driver)
            status = card / "power/runtime_status"
            if state is None:
                (self.base / status).unlink()
            else:
                self.write(status, state)
        with patch("engine.instruments._driver_metrics") as sensors, \
                patch("engine.instruments._display_count") as count:
            cards = [row for row in self.sample(0).values() if row["kind"] == "gpu"]
            self.assertEqual(len(cards), 4)
            for row in cards:
                self.assertIsNone(row["value"])
                self.assertFalse(row["sleeping"] or row["canListApps"])
            sensors.assert_not_called()
            count.assert_not_called()
            loader.assert_not_called()

    def test_radeon_rejects_invalid_counters_and_follows_replaced_sensors(self):
        card = self.gpu("0000:04:00.0", "0x1002", "amdgpu")
        key = "gpu:" + card.name
        monitor = card / "hwmon/hwmon2"
        self.write(card / "mem_info_vram_total", 2000)
        self.write(card / "mem_info_vram_used", 2001)
        for name, value in (("power1_average", -1), ("power1_input", 12500000),
                            ("temp1_input", 255000), ("freq1_input", -1), ("fan1_input", -1)):
            self.write(monitor / name, value)
        self.assertEqual(facts(self.sample(0)[key]), {
            "Power": (12.5, "W"), "VRAM total": (2000, "B"), "PCI address": (card.name, "")})
        self.write(card / "power/runtime_status", "suspending")
        self.assertTrue(self.sample(1)[key]["sleeping"])
        (self.base / monitor).rename(self.base / "old")
        self.write(card / "hwmon/hwmon5/temp1_input", 41000)
        self.write(card / "mem_info_vram_used", 0)
        self.write(card / "power/runtime_status", "active")
        resumed = facts(self.sample(2)[key])
        self.assertNotIn("Power", resumed)
        self.assertEqual(resumed["Temperature"], (41, "°C"))
        self.assertEqual(resumed["VRAM used"], (0, "B"))

    def gpu(self, address, vendor, driver=None):
        path = Path("sys/bus/pci/devices") / address
        self.write(path / "class", "0x030000")
        self.write(path / "vendor", vendor)
        self.write(path / "power/runtime_status", "active")
        if driver:
            (self.base / path / "driver").symlink_to(Path("../../drivers") / driver)
        return path

    def drm_card(self, name, device):
        path = self.base / "sys/class/drm" / name
        path.mkdir(parents=True)
        (path / "device").symlink_to(self.base / device)

    def output(self, name, status="connected", enabled="enabled"):
        path = Path("sys/class/drm") / name
        self.write(path / "status", status)
        self.write(path / "enabled", enabled)

    def test_displays_follow_device_not_card_number(self):
        first = self.gpu("0000:79:00.0", "0x1002")
        second = self.gpu("0000:01:00.0", "0x10de")
        self.drm_card("card0", first)
        self.drm_card("card1", second)
        self.output("card0-Writeback-1")
        self.output("card0-Virtual-1")
        self.output("card0-HDMI-A-3", enabled="disabled")
        self.output("card0-DP-4", status="disconnected")
        self.output("card1-DP-1")
        self.output("card1-HDMI-A-1")
        items = self.sample(0)
        self.assertEqual(items["gpu:" + first.name]["displays"], 0)
        self.assertEqual(items["gpu:" + second.name]["displays"], 2)
        self.output("card1-DP-1", enabled="disabled")
        self.assertEqual(self.sample(29)["gpu:" + second.name]["displays"], 2)
        self.assertEqual(self.sample(30)["gpu:" + second.name]["displays"], 1)

    def test_unknown_displays_and_sleep(self):
        device = self.gpu("0000:01:00.0", "0x10de")
        key = "gpu:" + device.name
        self.assertIsNone(self.sample(0)[key]["displays"])
        self.drm_card("card10", device)
        self.output("card10-DP-1", status="unknown")
        self.assertIsNone(self.sample(30)[key]["displays"])
        self.output("card10-DP-1")
        self.assertEqual(self.sample(60)[key]["displays"], 1)
        self.write(device / "power/runtime_status", "suspended")
        with patch("engine.instruments._display_count") as count:
            self.assertIsNone(self.sample(61)[key]["displays"])
            self.assertIsNone(self.sample(90)[key]["displays"])
            count.assert_not_called()
        self.write(device / "power/runtime_status", "active")
        self.assertEqual(self.sample(91)[key]["displays"], 1)

    def test_waking_gpu_skips_connectors_reassigned_to_sleeping_peer(self):
        card = self.gpu("0000:01:00.0", "0x1002")
        peer = self.gpu("0000:02:00.0", "0x8086")
        self.drm_card("card0", card)
        self.drm_card("card1", peer)
        self.output("card0-DP-1")
        self.output("card1-HDMI-A-1", enabled="disabled")
        for device in (card, peer):
            self.write(device / "power/runtime_status", "suspended")
        self.sample(0)
        drm = self.base / "sys/class/drm"
        for number, device in enumerate((peer, card)):
            link = drm / f"card{number}/device"
            link.unlink()
            link.symlink_to(self.base / device)
        self.write(card / "power/runtime_status", "active")
        with patch("engine.instruments._text", wraps=_text) as reads:
            awake = self.sample(1)["gpu:" + card.name]
            self.assertFalse(any(c.args[0].parent == drm / "card0-DP-1" for c in reads.call_args_list))
            self.assertIsNone(awake["displays"])
        self.assertEqual(self.sample(30)["gpu:" + card.name]["displays"], 0)

    def test_cached_gpu_name_tracks_vendor_and_model_at_same_address(self):
        card = self.gpu("0000:01:00.0", "0x1002")
        key = "gpu:" + card.name
        self.write(card / "device", "0x1234")
        self.write(card / "product_name", "Original")
        original = self.sample(0)[key]
        self.assertEqual((original["name"], original.get("chip")), ("Original", "1002:1234"))
        self.write(card / "power/runtime_status", "suspended")
        with patch("engine.instruments._pci_name", wraps=_pci_name) as lookup, \
                patch("engine.instruments._driver_metrics") as sensors:
            asleep = self.sample(1)[key]
            self.assertEqual((asleep["name"], asleep["chip"]), ("Original", original["chip"]))
            self.write(card / "device", "0x5678")
            self.assertEqual(self.sample(2)[key]["name"], "AMD 0x5678")
            self.write(card / "vendor", "0x8086")
            for now in (3, 4, 30):
                self.assertEqual(self.sample(now)[key]["name"], "Intel 0x5678")
            self.assertEqual(lookup.call_count, 2)
            sensors.assert_not_called()
        self.write(card / "power/runtime_status", "active")
        self.write(card / "product_name", "Replacement")
        replacement = self.sample(31)[key]
        self.assertEqual((replacement["name"], replacement["chip"]), ("Replacement", "8086:5678"))
        self.write(card / "device", "0x9999")
        self.write(card / "product_name", "Next")
        self.assertEqual(self.sample(32)[key]["name"], "Next")

    def test_gpu_slot_reused_by_a_non_display_device(self):
        card = self.gpu("0000:02:00.0", "0x1002")
        peer = self.gpu("0000:03:00.0", "0x8086")
        key = "gpu:" + card.name
        self.assertIn(key, self.sample(0))
        (self.base / card).rename(self.base / "removed")
        self.assertNotIn(key, self.sample(1))
        self.write(card / "class", "0x020000")
        self.write(card / "vendor", "0xaaaa")
        self.write(card / "power/runtime_status", "active")
        self.write(card / "hwmon/hwmon1/temp1_input", 88000)
        with patch("engine.instruments._driver_metrics", return_value={}) as sensors:
            meters = self.sample(2)
            self.assertNotIn(key, meters)
            self.assertIn("gpu:" + peer.name, meters)
            self.assertEqual([call.args[0].name for call in sensors.call_args_list], [peer.name])

        # The other slot can change hands between two polls, without
        # ever observing the directory disappear.
        self.write(peer / "vendor", "0xbbbb")
        self.write(peer / "class", "0x020000")
        with patch("engine.instruments._driver_metrics") as sensors:
            self.assertNotIn("gpu:" + peer.name, self.sample(3))
            sensors.assert_not_called()

    @patch("engine.video.CDLL")
    def test_pci_identity_uses_one_read_per_tick_without_repolling(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        key = "gpu:" + card.name
        self.write(card / "modalias", "pci:v000010DEd00001B80sv000010DEsd00001190bc03sc00i00")
        self.drm_card("card0", card)
        self.output("card0-DP-1")
        with patch("engine.instruments._text", wraps=_text) as reads, \
                patch.object(driver, "nvmlDeviceGetName", wraps=driver.nvmlDeviceGetName) as name:
            for now in range(3):
                self.assertEqual(self.sample(now, detail="")[key]["name"], "NVIDIA Test")
            self.write(card / "power/runtime_status", "suspended")
            self.write(card / "modalias", "pci:v000010DEd00001C82sv000010DEsd00001190bc03sc00i00")
            self.assertEqual(self.sample(3)[key]["name"], "NVIDIA 0x1c82")
            paths = [c.args[0].name for c in reads.call_args_list]
            self.assertEqual(paths.count("modalias"), 4)
            self.assertTrue({"vendor", "device", "product_name"}.isdisjoint(paths))
            self.assertEqual(paths.count("enabled"), 1)
            self.assertEqual(paths.count("status"), 1)
            self.assertEqual(driver.calls, [card.name.encode()] * 3)
            self.assertEqual(name.call_count, 1)

    @patch("engine.video.CDLL")
    def test_pausing_releases_handles_without_advancing_live_counters(self, loader):
        driver = loader.return_value = Driver()
        card = "0000:05:00.0"
        self.gpu(card, "0x10de", "nvidia")
        self.write("proc/net/dev", "eth0: 100 0 0 0 0 0 0 0 200")
        self.sample(1, detail="gpu:" + card)
        network, volumes = self.monitor.network, self.monitor.volumes
        self.assertEqual(driver.closed, 0)
        for _ in range(2):
            self.monitor.release_handles()
        self.assertEqual(driver.closed, 1)
        self.assertIsNone(volumes._watch)
        self.assertIsNone(self.monitor.gpu_apps("gpu:" + card, 1))
        self.assertIs(self.monitor.network, network)
        self.assertEqual(network.totals, {"eth0": (100, 200)})
        self.assertFalse(self.monitor.drive_health._stop.is_set())
        self.assertIn("gpu:" + card, self.sample(2))
        self.assertTrue(self.monitor._nvidia.active)

    @patch("engine.video.CDLL")
    def test_resume_releases_driver_and_resets_rates_but_keeps_drive_worker(self, loader):
        driver = loader.return_value = Driver()
        self.gpu("0000:05:00.0", "0x10de", "nvidia")
        self.write("proc/stat", "cpu 10 0 0 30")
        self.write("proc/net/dev", "eth0: 100 0 0 0 0 0 0 0 200")
        self.sample(1)
        self.assertEqual(driver.closed, 0)
        reports = self.monitor.drive_health
        volumes = self.monitor.volumes
        self.assertTrue(volumes._background)
        self.monitor.reset()
        self.assertIs(self.monitor.volumes, volumes)
        self.assertIsNone(volumes._watch)
        self.assertIs(self.monitor.drive_health, reports)
        self.assertFalse(reports._stop.is_set())
        self.assertEqual(driver.closed, 1)
        self.write("proc/stat", "cpu 15 0 0 45")
        self.write("proc/net/dev", "eth0: 300 0 0 0 0 0 0 0 500")
        readings = self.sample(10)
        self.assertIs(self.monitor.volumes, volumes)
        self.assertIsNone(readings["cpu"]["value"])
        self.assertIsNone(readings["network"]["value"])
        self.assertIsNone(readings["network"]["seconds"])
        self.monitor.close()
        self.assertIsNone(volumes._watch)
        self.assertTrue(reports._stop.is_set())

    @patch("engine.video.CDLL")
    def test_nvidia(self, loader):
        driver = loader.return_value = Driver()
        address = "0000:05:00.0"
        path = self.gpu(address, "0x10de", "nvidia")
        self.write(path / "power/runtime_status", "suspended")
        self.write(path / "power/control", "auto")
        key = "gpu:" + address
        self.assertTrue(self.sample(1)[key]["sleeping"])
        loader.assert_not_called()
        self.write(path / "power/runtime_status", "active")
        item = self.sample(2)[key]
        self.assertEqual(driver.calls, [address.encode()])
        self.assertEqual(item["name"], "NVIDIA Test")
        self.assertEqual(item["value"], 0)
        self.assertEqual(facts(item)["Temperature"], (46, "°C"))
        self.assertEqual(facts(item)["VRAM used"], (2**33, "B"))
        self.assertEqual(facts(item)["VRAM total"], (2**34, "B"))
        self.assertEqual(facts(item)["Power"], (88.03, "W"))
        self.assertEqual(facts(item)["Clock"], (1090, "MHz"))
        self.assertEqual(facts(item)["Fan"], (47, "%"))
        self.assertEqual(driver.closed, 1)
        driver.nvmlDeviceGetFanSpeed = lambda *_: 3
        driver.nvmlDeviceGetMemoryInfo_v2 = None
        legacy = facts(self.sample(3)[key])
        self.assertNotIn("Fan", legacy)
        self.assertEqual(legacy["VRAM used"], (2**33 + 435 * 2**20, "B"))
        self.write(path / "power/runtime_status", "suspended")
        sleeping = self.sample(4)[key]
        self.assertIsNone(sleeping["value"])
        self.assertEqual(sleeping["name"], item["name"])
        self.assertEqual(len(driver.calls), 2)

    @patch("engine.instruments.time.sleep")
    @patch("engine.video.CDLL")
    def test_partial_nvml_readings_fill_only_missing_fields(self, loader, wait):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")
        self.write(card / "gpu_busy_percent", 23)
        self.write(card / "hwmon/hwmon0/temp1_input", 49000)
        with patch.object(driver, "nvmlDeviceGetTemperature", return_value=3):
            gpu = self.sample(1)["gpu:" + card.name]
            self.assertEqual(gpu["value"], 0)
            self.assertEqual(facts(gpu).get("Temperature"), (49, "°C"))
            self.assertEqual(facts(gpu)["Power"], (88.03, "W"))
            compact = self.sample(2, detail="insights")["gpu:" + card.name]
            self.assertEqual(facts(compact)["Temperature"], (49, "°C"))
            self.assertNotIn("Power", facts(compact))
        with patch.object(driver, "nvmlDeviceGetUtilizationRates", return_value=3), \
                patch("engine.instruments._number", wraps=_number) as reads:
            gpu, = (row for row in self.monitor.history_sample() if row["kind"] == "gpu")
            self.assertEqual(gpu["value"], 23)
            self.assertEqual(facts(gpu)["Temperature"], (46, "°C"))
            self.assertEqual([c.args[0].name for c in reads.call_args_list], ["gpu_busy_percent"])
            self.assertFalse(self.monitor._nvidia.active)

    @patch("engine.video.CDLL")
    def test_suspend_during_nvml_read_skips_sysfs_fallback(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")

        def suspend(*args):
            self.write(card / "power/runtime_status", "suspended")
            return 3

        driver.nvmlDeviceGetFanSpeed = suspend
        with patch("engine.instruments._driver_metrics") as sensors, \
                patch("engine.instruments._display_count") as count:
            gpu = self.sample(1)["gpu:" + card.name]
            self.assertTrue(gpu["sleeping"])
            self.assertIsNone(gpu["value"])
            self.assertFalse(gpu["canListApps"])
            sensors.assert_not_called()
            count.assert_not_called()

    @patch("engine.video.CDLL")
    def test_suspend_on_successful_last_nvml_query_discards_sample(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")
        key = "gpu:" + card.name
        self.drm_card("card0", card)
        self.output("card0-DP-1")

        def suspend(*args):
            self.write(card / "power/runtime_status", "suspended")
            return 0

        with patch.object(driver, "nvmlDeviceGetFanSpeed", side_effect=suspend), \
                patch("engine.instruments._driver_metrics") as sensors, \
                patch("engine.instruments._display_count") as displays:
            gpu = self.sample(0, detail=key)[key]
            displays.assert_not_called()
            sensors.assert_not_called()
            self.assertTrue(gpu["sleeping"])
            self.assertFalse(gpu["canListApps"])
            self.assertIsNone(gpu["value"])
            self.assertIsNone(gpu["displays"])
            self.assertEqual(facts(gpu), {"PCI address": (card.name, "")})
            self.assertEqual(driver.closed, 1)
        self.write(card / "power/runtime_status", "active")
        self.assertEqual(self.sample(1, detail=key)[key]["displays"], 1)
        with patch.object(driver, "nvmlDeviceGetMemoryInfo_v2", side_effect=suspend):
            compact = self.sample(2, detail="tasks")[key]
            self.assertTrue(compact["sleeping"])
            self.assertIsNone(compact["value"])
        self.write(card / "power/runtime_status", "active")
        with patch.object(driver, "nvmlDeviceGetTemperature", side_effect=suspend), \
                patch("engine.instruments.time.sleep"):
            self.assertNotIn(key, [row["key"] for row in self.monitor.history_sample()])
        self.assertEqual(driver.calls, [card.name.encode()] * 4)

    @patch("engine.video.CDLL")
    def test_suspend_during_sysfs_fallback_discards_both_sources(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")
        sensor = self.base / card / "hwmon/hwmon0/temp1_input"
        self.write(sensor, 48000)

        def suspend(path):
            if path == sensor:
                self.write(card / "power/runtime_status", "suspending")
            return _text(path)

        with patch.object(driver, "nvmlDeviceGetTemperature", return_value=3), \
                patch("engine.instruments._text", side_effect=suspend), \
                patch("engine.instruments._display_count") as displays:
            gpu = self.sample(1)["gpu:" + card.name]
            displays.assert_not_called()
            self.assertTrue(gpu["sleeping"])
            self.assertFalse(gpu["canListApps"])
            self.assertIsNone(gpu["value"])
            self.assertEqual(facts(gpu), {"PCI address": (card.name, "")})
            self.assertEqual(driver.calls, [card.name.encode()])

    @patch("engine.video.CDLL")
    def test_nvml_unavailable_sentinels_are_not_measurements(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")

        def invalid(handle, *args):
            args[-1]._obj.value = -1
            return 0

        driver.nvmlDeviceGetPowerUsage = driver.nvmlDeviceGetClockInfo = driver.nvmlDeviceGetFanSpeed = invalid
        data = facts(self.sample(1)["gpu:" + card.name])
        self.assertTrue({"Power", "Clock", "Fan"}.isdisjoint(data))
        self.assertEqual(data["Temperature"], (46, "°C"))

    @patch("engine.video.CDLL")
    def test_lost_gpu_discards_partial_sample_and_recovers_next_tick(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:05:00.0", "0x10de", "nvidia")
        key = "gpu:" + card.name
        self.sample(0, detail=key)
        with patch.object(driver, "nvmlDeviceGetMemoryInfo_v2", return_value=15), \
                patch.object(driver, "nvmlDeviceGetMemoryInfo") as legacy, \
                patch.object(driver, "nvmlDeviceGetPowerUsage") as power, \
                patch("engine.instruments._driver_metrics") as sensors:
            lost = self.sample(1, detail=key)[key]
            self.assertEqual(facts(lost), {"PCI address": (card.name, "")})
            self.assertIsNone(lost["value"])
            self.assertFalse(lost["canListApps"])
            self.assertEqual(driver.closed, 1)
            for query in (legacy, power, sensors):
                query.assert_not_called()
        with patch.object(driver, "nvmlInit_v2", return_value=0) as init:
            self.assertEqual(self.sample(2, detail=key)[key]["value"], 0)
            init.assert_called_once_with()
        driver.nvmlDeviceGetGraphicsRunningProcesses_v3 = lambda *_: 16
        self.assertIsNone(self.monitor.gpu_apps(key, 2))
        self.assertEqual(driver.closed, 2)
        with patch.object(driver, "nvmlDeviceGetHandleByPciBusId_v2", return_value=1):
            self.assertIsNone(self.sample(3)[key]["value"])
            self.assertEqual(driver.closed, 3)
        self.assertEqual(self.sample(4)[key]["value"], 0)

    @patch("engine.video.CDLL")
    def test_sleeping_peer_does_not_force_nvml_reinitialization(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        peer = self.gpu("0000:02:00.0", "0x10de", "nvidia")
        self.write(peer / "power/control", "auto")
        self.write(peer / "power/runtime_status", "suspended")
        with patch.object(driver, "nvmlDeviceGetName", wraps=driver.nvmlDeviceGetName) as name:
            for now, page in enumerate(("", "tasks", "insights")):
                self.sample(now, detail=page)
            self.assertEqual(driver.calls, [card.name.encode()] * 3)
            self.assertEqual(driver.closed, 0)
            self.assertEqual(name.call_count, 1)
            self.write(card / "power/runtime_status", "suspended")
            self.sample(3)
            self.assertEqual(driver.closed, 1)
            self.write(card / "power/runtime_status", "active")
            self.sample(4)
            self.assertEqual(name.call_count, 2)

    @patch("engine.video.CDLL")
    def test_gpu_app_reads_require_the_current_visible_device_and_tick(self, loader):
        driver = loader.return_value = Driver()
        first = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        second = self.gpu("0000:02:00.0", "0x10de", "nvidia")
        radeon = self.gpu("0000:79:00.0", "0x1002", "amdgpu")
        intel = self.gpu("0000:00:02.0", "0x8086", "i915")
        key = "gpu:" + first.name
        clients = Clients({4: {"memory": 256}})
        with patch.object(self.monitor._nvidia, "apps", return_value=clients) as query:
            self.assertIsNone(self.monitor.gpu_apps(key, 0))
            meters = self.sample(0)
            self.assertTrue(meters[key]["canListApps"])
            self.assertFalse(meters["gpu:" + radeon.name]["canListApps"])
            self.assertFalse(meters["gpu:" + intel.name]["canListApps"])
            self.assertIsNone(self.monitor.gpu_apps(key, 0))
            self.sample(1, detail="gpu:" + second.name)
            self.assertIsNone(self.monitor.gpu_apps(key, 1))
            self.sample(2, detail=key)
            self.assertIsNone(self.monitor.gpu_apps(key, 1))
            query.assert_not_called()
            self.assertEqual(self.monitor.gpu_apps(key, 2), clients)
            query.assert_called_once_with(first.name)
            self.sample(3, detail=key)
            self.write(first / "power/runtime_status", "suspended")
            self.assertIsNone(self.monitor.gpu_apps(key, 3))
            self.assertFalse(self.sample(4, detail=key)[key]["canListApps"])
            self.write(first / "power/runtime_status", "active")
            self.assertIsNone(self.monitor.gpu_apps(key, 4))
            self.sample(5, detail="gpu:" + radeon.name)
            self.assertIsNone(self.monitor.gpu_apps("gpu:" + radeon.name, 5))
            self.assertEqual(query.call_count, 1)
        self.assertEqual(driver.closed, 0)

    @patch("engine.video.CDLL")
    def test_gpu_app_query_releases_runtime_managed_card(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        self.write(card / "power/control", "auto")
        key = "gpu:" + card.name
        self.sample(1, detail=key)
        with patch("engine.gpu_apps.processes", return_value=Clients({})) as clients:
            self.assertEqual(self.monitor.gpu_apps(key, 1), Clients({}))
            self.assertIs(clients.call_args.args[0], driver)
            self.assertEqual(clients.call_args.args[1].value, 0x100000001)
        self.assertEqual(driver.calls, [card.name.encode()] * 2)
        self.assertEqual(driver.closed, 2)
        self.assertFalse(self.monitor._nvidia.active)

    @patch("engine.video.CDLL")
    def test_tasks_and_insights_keep_load_heat_and_identity_without_technical_probes(self, loader):
        driver = loader.return_value = Driver()
        card = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        self.drm_card("card0", card)
        self.output("card0-DP-1")
        other = self.gpu("0000:02:00.0", "0x1002")
        self.write(other / "gpu_busy_percent", 18)
        self.write(other / "hwmon/hwmon0/temp1_input", 51000)
        self.write(other / "hwmon/hwmon0/power1_average", 12500000)
        self.write(other / "mem_info_vram_total", 2048)
        first, second = "gpu:" + card.name, "gpu:" + other.name

        def heat(handle, mask):
            mask._obj.value = 0x40
            return 0

        driver.nvmlDeviceGetCurrentClocksEventReasons = heat
        with patch.object(driver, "nvmlDeviceGetClockInfo") as clock, \
                patch.object(driver, "nvmlDeviceGetPowerUsage") as power, \
                patch("engine.instruments._text", wraps=_text) as reads:
            for now, page in enumerate(("tasks", "insights")):
                meters = self.sample(now, detail=page)
                gpu = meters[first]
                self.assertEqual((gpu["name"], gpu["displays"], gpu["value"]), ("NVIDIA Test", 1, 0))
                self.assertEqual(facts(gpu)["Temperature"], (46, "°C"))
                self.assertEqual(facts(gpu)["VRAM used"], (2**33, "B"))
                self.assertIs(facts(gpu)["Heat limiting clocks"][0], True)
                self.assertEqual(meters[second]["value"], 18)
                self.assertEqual(facts(meters[second])["Temperature"], (51, "°C"))
                self.assertEqual(facts(meters[second])["VRAM total"], (2048, "B"))
            clock.assert_not_called()
            power.assert_not_called()
            technical = {"power1_average", "power1_input", "power1_label", "freq1_input", "fan1_input"}
            self.assertTrue(technical.isdisjoint(c.args[0].name for c in reads.call_args_list))
        meters = self.sample(2, detail="")
        self.assertEqual(facts(meters[first])["Clock"], (1090, "MHz"))
        self.assertEqual(facts(meters[second])["Power"], (12.5, "W"))

    @patch("engine.video.CDLL")
    def test_fan_reads_follow_only_the_selected_gpu(self, loader):
        driver = loader.return_value = Driver()
        nvidia = self.gpu("0000:01:00.0", "0x10de", "nvidia")
        other = self.gpu("0000:02:00.0", "0x1002")
        self.write(other / "hwmon/hwmon0/fan1_input", 1250)
        self.write(other / "hwmon/hwmon0/temp1_input", 51000)
        first, second = "gpu:" + nvidia.name, "gpu:" + other.name
        with patch.object(driver, "nvmlDeviceGetFanSpeed", wraps=driver.nvmlDeviceGetFanSpeed) as fan, \
                patch.object(driver, "nvmlInit_v2", wraps=driver.nvmlInit_v2) as init, \
                patch("engine.instruments._number", wraps=_number) as sensor:
            cases = (("", True), (first, False), (first, True), (second, False), (second, True), ("cpu", True))
            for now, (detail, expanded) in enumerate(cases):
                with self.subTest(detail=detail, expanded=expanded):
                    fan.reset_mock()
                    sensor.reset_mock()
                    readings = self.sample(now, detail=detail, gpu_fan=expanded)
                    requested = detail if expanded else ""
                    self.assertEqual(fan.call_count, int(requested == first))
                    rpm_reads = [call for call in sensor.call_args_list if call.args[0].name == "fan1_input"]
                    self.assertEqual(len(rpm_reads), int(requested == second))
                    self.assertEqual(facts(readings[first]).get("Fan"), (47, "%") if requested == first else None)
                    self.assertEqual(facts(readings[second]).get("Fan"), (1250, "RPM") if requested == second else None)
                    self.assertEqual(facts(readings[first])["Power"], (88.03, "W"))
                    self.assertEqual(facts(readings[first])["Clock"], (1090, "MHz"))
                    self.assertEqual(facts(readings[second])["Temperature"], (51, "°C"))
            self.write(nvidia / "power/runtime_status", "suspended")
            self.assertTrue(self.sample(len(cases), detail=first)[first]["sleeping"])
            fan.assert_not_called()
            init.assert_called_once_with()

    def test_fan_can_be_the_only_detail_on_a_platform_gpu(self):
        device = Path("sys/devices/platform/gpu")
        self.write(device / "hwmon/hwmon0/fan1_input", 1200)
        self.drm_card("card0", device)
        key = "gpu:gpu"
        self.assertNotIn("Fan", facts(self.sample(0, detail="", gpu_fan=False)[key]))
        self.assertEqual(facts(self.sample(1, detail=key, gpu_fan=False)[key]), {"Fan": (1200, "RPM")})

    @patch("engine.video.CDLL", side_effect=OSError)
    def test_multiple_devices(self, loader):
        amd = self.gpu("0000:00:02.0", "0x1002")
        self.gpu("0000:01:00.0", "0x10de", "nvidia")
        self.write("pci.ids", "1002  Example\n\t13c0  Example [Radeon 610M]\n")
        self.write(amd / "device", "0x13c0")
        for index in (0, 1):
            card = self.base / f"sys/class/drm/card{index}"
            card.mkdir(parents=True)
            (card / "device").symlink_to(self.base / amd)
        self.write(amd / "gpu_busy_percent", 34)
        self.write(amd / "mem_info_vram_total", 2048)
        self.write(amd / "hwmon/hwmon0/power1_average", 12500000)
        self.write(amd / "hwmon/hwmon0/power1_label", "PPT")
        self.write(amd / "hwmon/hwmon0/temp1_input", 43000)
        data = self.sample(1)
        gpus = [i for i in data.values() if i["kind"] == "gpu"]
        self.assertEqual(len(gpus), 2)
        self.assertEqual(gpus[0]["name"], "AMD Radeon 610M")
        self.assertEqual(gpus[0]["value"], 34)
        self.assertEqual(facts(gpus[0])["Package power"], (12.5, "W"))
        self.assertNotIn("VRAM used", facts(gpus[0]))
        self.assertIsNone(gpus[1]["value"])
        self.assertFalse(gpus[1]["canListApps"])
        loader.assert_called_once()

    @patch("engine.video.CDLL")
    def test_nouveau_uses_sysfs(self, loader):
        card = self.gpu("0000:01:00.0", "0x10de", "nouveau")
        self.write(card / "hwmon/hwmon0/temp1_input", 41000)
        item = self.sample(0)["gpu:0000:01:00.0"]
        self.assertEqual(facts(item)["Temperature"], (41, "°C"))
        self.assertFalse(item["canListApps"])
        loader.assert_not_called()

    def test_battery(self):
        for index, (energy, maximum) in enumerate([(30, 60), (10, 40)]):
            path = Path(f"sys/class/power_supply/BAT{index}")
            for name, value in {"type": "Battery", "energy_now": energy,
                                "energy_full": maximum, "status": "Charging"}.items():
                self.write(path / name, value)
        self.write("sys/class/power_supply/mouse/type", "Battery")
        self.write("sys/class/power_supply/mouse/scope", "Device")
        item = self.sample(1)["battery"]
        self.assertEqual(item["value"], 40)
        self.assertEqual(facts(item)["Status"], ("Charging", ""))


if __name__ == "__main__":
    unittest.main()
