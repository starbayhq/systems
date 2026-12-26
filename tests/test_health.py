"""Synthetic meter packets only. Health must never sample the workstation."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.health import Health


def meter(kind, pressure=0, **fields):
    return dict(kind=kind, key=kind, value=100, facts=[["Pressure (10s)", pressure, "%"]]) | fields


def drive(path, free, total=100_000_000_000, **fields):
    return dict(path=path, available=free, total=total, **fields)


def event(reason, count, name="Build"):
    resource = "cpu" if reason == "throttled" else "memory"
    return dict(resource=resource, reason=reason, events={reason: count}, name=name, seconds=2)


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.health = Health()
        self.cpu = meter("cpu")
        self.memory = meter("memory")
        self.memory["facts"].extend([["Available", 8 << 30, "B"], ["Total", 32 << 30, "B"]])
        self.home = drive("/", 10**10, home=True, root=True)
        self.disk = meter("disk", volumes=[self.home])
        self.meters = [self.cpu, self.memory, self.disk]

    def read(self, now, insights=None):
        result = self.health.sample(now, self.meters, insights)
        json.dumps(result, allow_nan=False)
        self.assertEqual(set(result), {"status", "issues", "missing"})
        self.assertEqual(bool(result["issues"]), result["status"] == "attention")
        for issue in result["issues"]:
            self.assertEqual(set(issue), {"reason", "target", "name", "value", "unit", "task"})
            self.assertIn(issue["target"], [m["key"] for m in self.meters])
        return result

    def reasons(self, now, insights=None):
        return [issue["reason"] for issue in self.read(now, insights)["issues"]]

    def test_surface_only_fresh_reported_drive_warnings(self):
        report = dict(status="failing")
        self.disk["devices"] = [dict(model="Storage SSD", name="sda", health=report)]
        issue, = self.read(0)["issues"]
        self.assertEqual((issue["target"], issue["reason"], issue["name"]), ("disk", "drive", "Storage SSD"))
        report["stale"] = True
        self.assertFalse(self.reasons(1))
        report.update(status="ok", stale=False, wear=100)
        self.assertFalse(self.reasons(2))

    def test_startup_and_busy_resources_without_waits(self):
        self.meters.extend([meter("gpu", sleeping=True), meter("network", value=10**9)])
        self.assertEqual(self.read(0)["status"], "checking")
        self.assertEqual(self.read(.5)["status"], "checking")
        self.assertEqual(self.read(2), dict(status="clear", issues=[], missing=[]))
        self.health.clear()
        self.assertEqual(self.read(3)["status"], "checking")

    def test_short_spike_and_borderline_values_do_not_blink(self):
        self.cpu["facts"][0][1] = 5
        self.assertFalse(self.reasons(1))
        self.assertFalse(self.reasons(1.05))
        self.cpu["facts"][0][1] = 4.9
        self.assertFalse(self.reasons(3))
        self.cpu["facts"][0][1] = 5
        self.assertFalse(self.reasons(4))
        self.assertEqual(self.reasons(6), ["waitCpu"])
        self.cpu["facts"][0][1] = 4
        self.assertEqual(self.read(7)["issues"][0]["value"], 4)
        self.cpu["facts"][0][1] = 2.99
        self.assertEqual(self.read(8)["status"], "clear")

    def test_restart_gap_or_invalid_time_requires_fresh_evidence(self):
        self.memory["facts"][0][1] = 10
        for at in (100, 100, 90, 105, float("nan"), 200):
            self.assertEqual(self.read(at)["status"], "checking")
        self.assertEqual(self.reasons(205), ["waitMemory"])
        self.assertFalse(self.reasons(220))
        self.health.clear()
        self.assertFalse(self.reasons(222))

    def test_incomplete_signals_suppress_all_clear_and_cancel_pending_wait(self):
        self.cpu["facts"][0][1] = 8
        self.read(1)
        for now, bad in enumerate((None, float("nan"), True, -1, 101, "12"), 2):
            self.cpu["facts"][0][1] = bad
            self.assertEqual(self.read(now), dict(status="limited", issues=[], missing=["cpu"]))
        self.cpu["facts"][0][1] = 8
        self.assertFalse(self.reasons(8))
        self.memory["facts"][1][1] = 33 << 30
        self.disk["volumes"] = []
        result = self.read(10)
        self.assertEqual(set(result["missing"]), {"memory", "disk"})
        self.assertEqual(result["issues"][0]["target"], "cpu")
        self.meters.clear()
        self.assertEqual(self.read(11)["status"], "limited")

    def test_wait_ranking_and_task_context_are_current_and_resource_specific(self):
        self.cpu["facts"][0][1] = 8
        self.disk["facts"][0][1] = 9
        task = dict(name="Writer", key="22:100", value=1200)
        insights = dict(leaders={"io": dict(task, pid=22), "cpu": dict(task, value=0)})
        before = deepcopy((self.meters, insights))
        self.read(1)
        first, second = self.read(3, insights)["issues"]
        self.assertEqual(first, dict(reason="waitDisk", target="disk", value=9, unit="%", name="", task=task))
        self.assertIsNone(second["task"])
        self.assertEqual((self.meters, insights), before)
        self.cpu["facts"][0][1] = 10
        self.assertEqual(self.reasons(5), ["waitDisk", "waitCpu"])
        self.assertIsNone(self.read(6)["issues"][0]["task"])
        self.cpu["facts"][0][1] = 20
        self.assertEqual(self.reasons(7), ["waitCpu", "waitDisk"])

    def test_ram_needs_both_limits_and_measured_wait_takes_precedence(self):
        self.memory["facts"][1][1] = 1 << 30
        self.read(0)
        self.assertFalse(self.reasons(2))
        self.memory["facts"][1][1] = 500 << 20
        self.assertFalse(self.reasons(3))
        warning, = self.read(5)["issues"]
        self.assertEqual((warning["reason"], warning["value"], warning["unit"]), ("memory", 500 << 20, "B"))
        self.memory["facts"][0][1] = 7
        self.read(7)
        self.assertEqual(self.reasons(9), ["waitMemory"])
        self.memory["facts"][0][1] = 0
        self.memory["facts"][2][1] = 4 << 30
        self.assertEqual(self.read(11)["status"], "clear")

    def test_named_secondary_space_skips_protected_tiny_and_read_only_volumes(self):
        self.disk["volumes"].extend([drive("/boot", 0), drive("/boot/efi", 0), drive("/run/aux", 0),
                                     drive("/media/tiny", 0, 50_000_000), drive("/mnt/archive", 0, readOnly=True),
                                     drive("/mnt/invalid", -1), drive("/mnt/large", 10**10, 10**12)])
        self.assertFalse(self.reasons(1))
        self.disk["volumes"].append(drive("/run/media/user/Photos", 3_000_000))
        issue, = self.read(3)["issues"]
        self.assertEqual(issue, dict(reason="space", target="disk", value=3_000_000, unit="B",
                                     name="Photos", task=None))
        self.disk["volumes"].pop()
        self.assertEqual(self.read(5)["status"], "clear")

    def test_home_and_system_precede_duplicate_external_mounts(self):
        self.home.update(path="/home", root=False, available=4_900_000_000)
        usb = drive("/mnt/USB", 0)
        self.disk["volumes"] = [usb, usb, drive("/", 1, root=True), self.home]
        issue, = self.read(1)["issues"]
        self.assertEqual((issue["name"], issue["value"]), ("", self.home["available"]))
        self.home["available"] = 5_100_000_000
        self.assertEqual(self.read(2)["issues"][0]["name"], "")
        self.home["available"] = 9_000_000_000
        self.assertEqual(self.read(3)["issues"][0]["name"], "/")

    def test_heat_requires_driver_evidence_and_targets_only_the_active_card(self):
        gpu = meter("gpu", name="Card B", key="gpu:b", facts=[["Power limiting clocks", True, ""],
                                                              ["Temperature", 99, "°C"]])
        self.meters.extend([meter("gpu", key="gpu:a", sleeping=True,
                                  facts=[["Heat limiting clocks", True, ""]]), gpu])
        self.assertFalse(self.reasons(0))
        gpu["facts"].append(["Heat limiting clocks", True, ""])
        warning, = self.read(2)["issues"]
        self.assertEqual(warning, dict(reason="heat", name="Card B", target="gpu:b", value=99, unit="°C", task=None))
        gpu["facts"][1][1] = None
        self.assertIsNone(self.read(3)["issues"][0]["value"])
        gpu["sleeping"] = True
        self.assertFalse(self.reasons(4))

    def test_battery_requires_unambiguous_discharging_and_clears_on_charge(self):
        battery = meter("battery", value=12, facts=[["Status", "Charging, Discharging", ""]])
        self.meters.append(battery)
        self.assertFalse(self.reasons(1))
        battery["facts"][0][1] = "Discharging"
        self.assertEqual(self.reasons(2), ["battery"])
        battery["value"] = 16
        self.assertEqual(self.reasons(3), ["battery"])
        battery["facts"][0][1] = "Charging"
        self.assertFalse(self.reasons(4))
        battery["facts"][0][1] = "Discharging"
        self.assertFalse(self.reasons(5))

    def test_group_events_have_fixed_priority_and_expire_without_leaking_outside_insights(self):
        readings = dict(constraints=[event("throttled", 4), event("max", 2), event("oomKill", 1)])
        self.home["available"] = 0
        self.assertEqual(self.reasons(0, readings), ["oomKill", "space"])
        readings["constraints"] = []
        self.assertEqual(self.reasons(5, readings), ["oomKill", "space"])
        self.assertEqual(self.reasons(10, readings), ["space"])
        self.assertEqual(self.reasons(11, dict(constraints=[event("high", 3)])), ["space", "high"])
        self.assertEqual(self.reasons(12), ["space"])

    def test_group_pressure_is_not_host_pressure_and_quota_is_not_throttling(self):
        reading = dict(constraints=[event("throttled", 0), event("high", None),
                                    dict(reason="pressure", resource="cpu", pressure=80, quota=.1)])
        self.read(1, reading)
        self.assertEqual(self.read(3, reading)["status"], "clear")
        reading["constraints"].append(event("throttled", 4))
        issue, = self.read(4, reading)["issues"]
        self.assertEqual(issue, dict(reason="throttled", target="cpu", value=4, unit="", name="Build", task=None))
        self.assertFalse(self.reasons(30, dict(constraints=[])))


if __name__ == "__main__":
    unittest.main()
