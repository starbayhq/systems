"""Synthetic block identities and service responses only. Never contact a bus."""

import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import drive_health as health


class FakeBus:
    def __init__(self):
        self.deadline = time.monotonic() + 10
        self.props = dict(DeviceNumber=os.makedev(8, 16), Size=4096, Drive=health._BASE + "drives/private",
                          SmartUpdated=10000, SmartTemperature=305, SmartPowerOnHours=40, SmartCriticalWarning=[],
                          SmartSupported=True, SmartEnabled=True, SmartFailing=False, SmartPowerOnSeconds=3600,
                          SmartNumBadSectors=3, SmartNumAttributesFailing=0)
        self.attributes = Mock(return_value=dict(percent_used=101, media_errors=0, unsafe_shutdowns=2))
        self.get = Mock(side_effect=lambda path, interface, name: self.props.get(name))
        self.close = Mock()


class Readings(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sensor = health.DriveHealth(sys=root)
        self.bus = FakeBus()
        self.factory = self.enterContext(patch.object(health, "_Bus", return_value=self.bus))
        self.wall = self.enterContext(patch.object(health.time, "time", return_value=10001))
        self.addCleanup(self.finish)
        self.select("nvme0n1")

    def finish(self):
        self.sensor.close()
        self.join()

    def join(self):
        if self.sensor._worker:
            self.sensor._worker.join(1)
            self.assertFalse(self.sensor._worker.is_alive())

    def write(self, name, data):
        path = self.disk / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(str(data))

    def select(self, name):
        self.disk = self.sensor._root / name
        self.devices = [dict(name=name, size=4096, state="locked", volumes=[])]
        self.write("diskseq", 8)
        self.write("dev", "8:16")
        self.write("device/state", "live" if name.startswith("nvme") else "running")
        self.write("device/power/runtime_status", "active")
        self.write("device/device/power/runtime_status", "active")
        self.write("device/device/power/control", "on")
        self.write("device/hwmon1/name", "nvme")
        self.write("device/hwmon1/temp1_label", "Composite")
        self.write("device/hwmon1/temp1_input", 41500)

    def sample(self, now=0):
        row, = self.sensor.sample(now, self.devices)
        self.assertNotIn("private", json.dumps(row, allow_nan=False))
        self.assertEqual({k: row[k] for k in self.devices[0]}, self.devices[0])
        self.assertNotIn("health", self.devices[0])
        return row["health"]

    def ready(self, now=0):
        self.sample(now)
        self.join()
        return self.sample(now + 1)

    def test_nvme_endurance_is_estimate_not_failure(self):
        result = self.ready()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["protocol"], "nvme")
        self.assertEqual(result["hours"], 40)
        self.assertAlmostEqual(result["temperature"], 31.85, delta=.051)
        self.assertEqual(result["temperatureSource"], "smart")
        self.assertEqual(result["wear"], 101)
        self.assertEqual(result["unsafeShutdowns"], 2)
        self.assertEqual(result["mediaErrors"], 0)
        self.assertIsNone(result["badSectors"])
        self.assertNotIn("Serial", [call.args[2] for call in self.bus.get.call_args_list])

    def test_overview_never_starts_checks_and_drops_replaced_media(self):
        def overview(now):
            rows = self.sensor.sample(now, self.devices, refresh=False)
            return rows[0].get("health")

        self.assertIsNone(overview(0))
        self.factory.assert_not_called()
        self.bus.props["SmartCriticalWarning"] = ["spare"]
        self.assertEqual(self.ready()["status"], "failing")
        self.assertEqual(overview(10)["status"], "failing")
        self.wall.return_value += 1000
        self.assertIsNone(overview(11))
        self.wall.return_value -= 1000
        self.write("diskseq", 9)
        self.assertIsNone(overview(12))
        self.assertIsNone(overview(500))
        self.factory.assert_called_once()
        self.bus.close.assert_called_once()

    def test_controller_warnings_are_bounded_and_cannot_modify_cache(self):
        self.bus.props.update(SmartCriticalWarning=["degraded", "private", "degraded"])
        result = self.ready()
        self.assertEqual(result["status"], "failing")
        self.assertEqual(result["warnings"], ["degraded", "other"])
        result["warnings"].clear()
        self.assertEqual(self.sample(5)["warnings"], ["degraded", "other"])

    def test_overview_keeps_warning_until_report_expires_by_wall_time(self):
        self.bus.props["SmartCriticalWarning"] = ["spare"]
        self.assertEqual(self.ready()["status"], "failing")
        self.wall.return_value = 10900
        row, = self.sensor.sample(500, self.devices, refresh=False)
        self.assertEqual(row["health"]["status"], "failing")
        # A suspend can advance wall time without advancing the refresh timer.
        self.wall.return_value = 10901
        row, = self.sensor.sample(500, self.devices, refresh=False)
        self.assertNotIn("health", row)
        self.factory.assert_called_once()

    def test_inconclusive_refresh_keeps_warning_without_hot_polling(self):
        self.bus.props["SmartCriticalWarning"] = ["spare"]
        original = self.ready()
        self.assertEqual(original["status"], "failing")
        self.bus.props["SmartCriticalWarning"] = None
        self.wall.return_value = 10150
        self.assertEqual(self.ready(150), original)
        self.assertEqual(self.sample(269), original)
        self.assertEqual(self.factory.call_count, 2)
        self.bus.props["SmartCriticalWarning"] = []
        self.assertEqual(self.ready(270), original)  # Same SMART timestamp.
        self.bus.props["SmartUpdated"] = 10400
        self.wall.return_value = 10400
        self.assertEqual(self.ready(400)["status"], "ok")
        self.assertNotIn("health", self.sensor.sample(402, self.devices, refresh=False)[0])

    def test_unavailable_service_and_worker_do_not_clear_or_extend_warning(self):
        self.bus.props["SmartCriticalWarning"] = ["degraded"]
        original = self.ready()
        with patch.object(health.Thread, "start", side_effect=RuntimeError):
            self.assertEqual(self.sample(145), original)
        self.factory.side_effect = OSError()
        self.assertEqual(self.ready(280), original)
        self.wall.return_value = 10901
        self.assertEqual(self.sample(281)["status"], "stale")
        self.write("diskseq", 9)
        self.assertEqual(self.ready(282)["status"], "unavailable")

    def test_sleep_does_not_clear_an_ata_pending_sector_warning(self):
        self.select("sdb")
        self.bus.attributes.return_value = [[197, "current-pending-sector", 0, 1, 2, 3, 2, 3, {}]]
        original = self.ready()
        self.assertEqual(original["status"], "warning")
        self.write("device/power/runtime_status", "suspended")
        self.wall.return_value = self.bus.props["SmartUpdated"] = 10160
        self.assertEqual(self.ready(160), original)
        self.bus.props["SmartNumBadSectors"] = 0
        self.assertEqual(self.ready(300)["status"], "ok")

    def test_missing_or_invalid_values_never_imply_zero_or_good_health(self):
        self.bus.props.update(SmartCriticalWarning=None, SmartPowerOnHours=0)
        self.bus.attributes.return_value = dict(percent_used=256, media_errors=True, unsafe_shutdowns=-1)
        result = self.ready()
        self.assertEqual(result["status"], "unavailable")
        for key in ("wear", "hours", "mediaErrors", "unsafeShutdowns"):
            self.assertIsNone(result[key])

    def test_ata_names_and_units_count_not_attribute_numbers(self):
        self.select("sdb")
        self.bus.attributes.return_value = [
            [197, "unknown", 0, 1, 2, 3, 99, 3, {}],
            [197, "current-pending-sector", 0, 1, 2, 3, 88, 0, {}],
            [123, "current-pending-sector", 0, 1, 2, 3, 2, 3, {}],
        ]
        result = self.ready()
        self.assertEqual(result["protocol"], "ata")
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["hours"], 1)
        self.assertEqual(result["pending"], 2)
        self.assertEqual(result["badSectors"], 3)
        self.assertIsNone(result["wear"])
        self.bus.props.update(SmartFailing=True, SmartNumBadSectors=-1)
        result = self.ready(125)
        self.assertEqual(result["status"], "failing")
        self.assertIsNone(result["badSectors"])

    def test_disabled_or_never_updated_smart_is_unknown(self):
        self.select("sdb")
        self.bus.props.update(SmartEnabled=False, SmartFailing=True)
        self.assertEqual(self.ready(), health._blank())
        self.bus.props.update(SmartEnabled=True, SmartUpdated=0)
        self.assertEqual(self.ready(130), health._blank())
        self.bus.attributes.assert_not_called()

    def test_cached_reports_age_even_before_the_next_refresh(self):
        self.wall.return_value = 10899
        self.assertEqual(self.ready()["status"], "ok")
        for when in (10901, 9000):
            self.wall.return_value = when
            result = self.sample(10)
            self.assertEqual(result["status"], "stale")
            self.assertTrue(result["stale"])
            self.assertEqual(result["updated"], 10000)
        self.factory.assert_called_once()

    def test_no_service_only_active_nvme_composite_temperature(self):
        self.factory.side_effect = OSError()
        result = self.ready()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["temperatureSource"], "hwmon")
        self.assertEqual(result["temperature"], 41.5)
        self.write("device/device/power/control", "auto")
        self.assertEqual(self.ready(130), health._blank())
        self.select("sdb")
        self.assertEqual(self.ready(260), health._blank())

    def test_sleeping_drive_only_reads_existing_properties(self):
        self.bus.props.update(SmartTemperature=0)
        self.write("device/device/power/runtime_status", "suspended")
        result = self.ready()
        self.assertIsNone(result["temperature"])
        self.assertIsNone(result["wear"])
        self.assertEqual(result["hours"], 40)
        self.select("sdb")
        self.write("device/power/runtime_status", "suspended")
        self.assertIsNone(self.ready(130)["temperature"])
        self.bus.attributes.assert_not_called()

    def test_mismatched_identity_or_a_changed_report_is_discarded(self):
        self.select("sdb")
        self.bus.props["Size"] = 2048
        self.assertEqual(self.ready(), health._blank())
        self.bus.props.update(Size=4096, DeviceNumber=100)
        self.assertEqual(self.ready(130), health._blank())
        self.bus.props["DeviceNumber"] = os.makedev(8, 16)
        self.bus.attributes.side_effect = lambda *args: self.bus.props.update(SmartUpdated=10001)
        self.assertEqual(self.ready(260), health._blank())

    def test_cache_refresh_and_same_name_replacement(self):
        self.assertEqual(self.ready()["status"], "ok")
        self.assertEqual(self.sample(119)["status"], "ok")
        self.factory.assert_called_once()
        self.bus.props.update(SmartCriticalWarning=["spare"])
        self.assertEqual(self.sample(120)["status"], "ok")
        self.join()
        self.assertEqual(self.sample(121)["status"], "failing")
        self.write("diskseq", 9)
        self.assertEqual(self.sample(122)["status"], "checking")
        self.assertEqual(self.ready(123)["status"], "failing")
        self.assertEqual(self.factory.call_count, 3)

    def test_no_lookup_without_identity_or_storage_devices(self):
        self.assertEqual(self.sensor.sample(0, []), [])
        self.write("diskseq", "")
        self.assertEqual(self.sample(), health._blank())
        self.devices[0]["name"] = "../sdb"
        self.assertEqual(self.sample(), health._blank())
        self.factory.assert_not_called()

    def test_slow_bus_never_blocks_or_starts_concurrent_work(self):
        entered, release = Event(), Event()

        def delayed(*args):
            entered.set()
            release.wait(1)

        self.bus.attributes.side_effect = delayed
        try:
            self.assertEqual(self.sample()["status"], "checking")
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.sample(1)["status"], "checking")
            self.assertEqual(self.sample(5)["status"], "unavailable")
            self.factory.assert_called_once()
            self.sensor.close()
            self.assertTrue(self.sensor._stop.is_set())
        finally:
            release.set()


class BusContract(unittest.TestCase):
    def test_queries_are_read_only_passive_and_bounded(self):
        # Exercise our call parameters without loading GIO or ever connecting.
        bus = object.__new__(health._Bus)
        bus.stop, bus.deadline = Event(), time.monotonic() + 3
        bus.connection = 1
        bus._parse = Mock(return_value=2)
        bus._send = Mock(return_value=None)
        bus._unref = Mock()
        bus.get("/test", "Block", "Size")
        bus.attributes("/test", "Drive.Ata")
        bus.attributes("/test", "NVMe.Controller")
        self.assertEqual([c.args[4] for c in bus._send.call_args_list],
                         [b"Get", b"SmartGetAttributes", b"SmartGetAttributes"])
        for call in bus._send.call_args_list:
            self.assertEqual(call.args[7], 1)  # NO_AUTO_START, no interactive prompt
            self.assertTrue(0 < call.args[8] <= 250)
        self.assertIn(b"'nowakeup': <true>", bus._parse.call_args_list[1].args[1])
        self.assertIn(b"'auth.no_user_interaction': <true>", bus._parse.call_args_list[2].args[1])
        bus.stop.set()
        bus.get("/test", "Block", "Size")
        self.assertEqual(bus._send.call_count, 3)
