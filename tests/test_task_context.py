"""Synthetic Tasks snapshots. No processes, files or services are queried."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import task_context as context
from engine.workloads import _Process


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.processes = {}
        self.enterContext(patch.object(context.os, "getuid", return_value=1000))

    def add(self, pid, *, parent=0, start=10, uid=1000, owned=True, path="", cpu=0, memory=0, io=0):
        self.processes[pid] = _Process(
            pid=pid, parent=parent, start=start, uid=uid, comm=f"worker-{pid}".encode(), state="S",
            threads=1, memory=memory, ticks=0, disk=0, cgroup=path, owned=owned, cpu=cpu, io=io)
        return dict(pid=pid, key=f"{pid}:{start}")

    def test_nearest_parent_first_and_only_direct_children(self):
        for pid in range(1, 9):
            self.add(pid, parent=pid - 1, start=pid)
        self.add(9, parent=7, start=10, cpu=1)
        self.add(10, parent=9, start=11, cpu=80)
        result = context.relationships(self.processes, "7:7")
        self.assertEqual(result["parent"], dict(key="6:6", pid=6, name="worker-6"))
        self.assertEqual([r["key"] for r in result["ancestors"]], ["5:5", "4:4", "3:3"])
        self.assertEqual([r["key"] for r in result["children"]], ["9:10", "8:8"])
        self.assertEqual(result["childCount"], 2)
        self.assertFalse(result["partial"])

    def test_reuse_missing_and_invalid_jump_keys(self):
        self.add(2, start=51)
        self.add(3, start=50, parent=2)
        self.add(4, start=49, parent=3)
        self.add(5, start=50, parent=3)
        actual = context.relationships(self.processes, "3:50")
        self.assertIsNone(actual["parent"])
        self.assertEqual([c["key"] for c in actual["children"]], ["5:50"])
        self.assertTrue(actual["partial"])
        for key in (None, [], 3, "3", "3:49", "3:050", "03:50", "3:50:0", "app:3:50", "9" * 5000 + ":50"):
            self.assertEqual(context.relationships(self.processes, key), dict(
                parent=None, ancestors=[], children=[], childCount=0, partial=False))
        del self.processes[3]
        self.assertEqual(context.relationships(self.processes, "3:50")["childCount"], 0)

    def test_same_tick_cycles_do_not_create_jump_loops(self):
        self.add(3, parent=3)
        result = context.relationships(self.processes, "3:10")
        self.assertIsNone(result["parent"])
        self.assertEqual(result["children"], [])
        for i in range(3, 10):
            self.add(i, parent=i + 1 if i < 9 else 3)
        self.add(12, parent=3)
        result = context.relationships(self.processes, "3:10")
        self.assertTrue(result["partial"])
        self.assertIsNone(result["parent"])
        self.assertEqual(result["ancestors"], [])
        self.assertEqual([row["pid"] for row in result["children"]], [12])

    def test_mine_and_scope_exclude_ineligible_relatives_and_members(self):
        scope = "/custom.slice/test.service"
        self.add(1, path=scope, uid=0)
        self.add(2, parent=1, path=scope)
        self.add(3, parent=2, path=scope, uid=1001, cpu=60)
        self.add(4, parent=2, path=scope, owned=False, cpu=20)
        self.add(5, parent=2, path=scope + "/workers", cpu=5)
        self.add(6, parent=2, path=scope + "-other", cpu=2)
        owned = context.relationships(self.processes, "2:10", mine=True)
        self.assertIsNone(owned["parent"])
        self.assertEqual([p["pid"] for p in owned["children"]], [5, 6])
        limited = context.relationships(self.processes, "2:10", scope=scope)
        self.assertEqual([p["pid"] for p in limited["children"]], [5])
        self.assertIsNone(context.relationships(self.processes, "3:10", mine=True)["parent"])
        for options in (dict(mine=True), dict(scope=scope)):
            row, = context.services(self.processes, **options)["rows"]
            self.assertEqual((row["key"], row["members"], row["cpu"]), ("5:10", 2, 5))

    def test_background_members_are_verified_and_never_cached_across_snapshots(self):
        path = "/system.slice/NetworkManager.service"
        first = self.add(3, path=path, cpu=1, memory=20, io=80)
        second = self.add(4, path=path + "/pool", cpu=2, memory=40, io=20)
        self.add(5, path=path, cpu=3)
        members = [first, second, second, None, dict(pid=999, key="999:10"), dict(pid=5, key="5:9")]
        result = context.services(self.processes, members)
        self.assertEqual(result, dict(rows=[
            dict(key="4:10", name="Network Manager", unit="NetworkManager.service", members=2,
                 cpu=3, memory=60, io=100, partial=False)], total=1, partial=False))
        self.assertEqual(context.services(self.processes)["rows"][0]["members"], 3)
        self.assertEqual(context.services(self.processes, [])["total"], 0)
        self.add(4, start=55, path=path, cpu=99)
        self.processes[3].memory = 70
        # Searching by the same friendly name must still resolve fresh members.
        row, = context.services(self.processes, members, search="network manager")["rows"]
        self.assertEqual((row["name"], row["members"], row["key"], row["memory"]),
                         ("Network Manager", 1, "3:10", 70))
        self.processes[3].cgroup = "/other.service"
        self.assertEqual(context.services(self.processes, members)["rows"][0]["unit"], "other.service")

    def test_service_identity_uses_path_and_instances(self):
        self.add(3, path="/a.slice/custom.slice/foo@one.service", cpu=8)
        self.add(4, path="/b.slice/foo@one.service", cpu=7)
        self.add(5, path="/other/foo@two.service", cpu=6)
        self.add(6, path=r"/container/nested/old.service/report\x2dagent.service/worker", cpu=5)
        self.add(7, path="/user.slice/user-1000.slice/user@1000.service/session.slice/pipewire.service")
        result = context.services(self.processes)
        self.assertEqual(result["total"], 5)
        self.assertEqual([r["name"] for r in result["rows"]],
                         ["Foo (one)", "Foo (one)", "Foo (two)", "Report Agent", "PipeWire"])
        self.assertEqual([r["key"] for r in result["rows"]], ["3:10", "4:10", "5:10", "6:10", "7:10"])
        self.assertNotIn("container", str(result))

    def test_avoid_false_service_groups_and_invalid_paths(self):
        paths = [
            None, "", "/", "relative.service", "/user@1000.service", "/user@1000.service/init.scope",
            "/user@1000.service/app.slice/browser.scope", "/session.slice/launcher.service/tasks.scope/child",
            "/.service", "/test@.service", "/x.service.bad", "/../service.service", "/.//run.service",
            "/bad\x00.service", "/a.service/.hidden.service (deleted)", "/a" * 2500 + "/b.service",
            "/ignored name.service", "/a" * 65 + "/b.service", "/" + "x" * 250 + ".service",
        ]
        for pid, path in enumerate(paths, 2):
            self.add(pid, path=path)
        self.assertEqual(context.services(self.processes), dict(total=0, rows=[], partial=False))

    def test_known_zeroes_missing_readings_and_ties(self):
        self.add(2, path="/first.service", cpu=0, memory=40, io=0)
        self.add(3, path="/second.service", cpu=0, memory=40, io=30)
        self.add(4, path="/second.service", cpu=None, io=None)
        self.add(5, path="/third.service", cpu=None, memory=9000, io=float("nan"))
        self.add(8, path="/high.service", cpu=80)
        self.add(7, path="/high.service", cpu=80)
        result = context.services(self.processes)
        high, second, first, third = result["rows"]
        self.assertEqual((high["cpu"], high["key"]), (100, "7:10"))
        self.assertEqual((second["io"], second["partial"]), (30, True))
        self.assertEqual((first["cpu"], first["io"], first["partial"]), (0, 0, False))
        self.assertEqual((third["cpu"], third["io"]), (None, None))
        self.assertTrue(result["partial"])

    def test_bounded_output_and_scan_budget(self):
        self.add(1)
        for pid in range(2, 14):
            self.add(pid, path=f"/service-{pid}.service", parent=1, cpu=pid)
        result = context.services(self.processes)
        children = context.relationships(self.processes, "1:10")
        self.assertEqual((len(result["rows"]), result["total"]), (8, 12))
        self.assertEqual((len(children["children"]), children["childCount"]), (8, 12))
        self.assertEqual([r["key"] for r in result["rows"]], [r["key"] for r in children["children"]])
        with patch.object(context, "_TASKS", 5):
            self.assertTrue(context.relationships(self.processes, "1:10")["partial"])
            self.assertTrue(context.services(self.processes)["partial"])
        with patch.object(context, "_UNITS", 2):
            self.assertTrue(context.services(self.processes)["partial"])
