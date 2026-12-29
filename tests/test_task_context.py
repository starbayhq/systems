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
        identity = result["rows"][0].pop("serviceId")
        self.assertIsInstance(identity, str)
        self.assertEqual(result, dict(rows=[
            dict(key="4:10", name="Network Manager", unit="NetworkManager.service", members=2,
                 cpu=3, memory=60, io=100, partial=False)], total=1, partial=False))
        self.assertEqual(context.services(self.processes)["rows"][0]["members"], 3)
        self.assertEqual(context.services(self.processes, [])["total"], 0)
        self.add(4, start=55, path=path, cpu=99)
        self.processes[3].memory = 70
        # Searching by the same friendly name must still resolve fresh members.
        row, = context.services(self.processes, members, search="network manager")["rows"]
        self.assertEqual(row["serviceId"], identity)
        self.assertEqual((row["name"], row["members"], row["key"], row["memory"]),
                         ("Network Manager", 1, "3:10", 70))
        self.processes[3].cgroup = "/other.service"
        self.assertEqual(context.services(self.processes, members)["rows"][0]["unit"], "other.service")

    def test_member_iterator_survives_filter_changes_within_the_scan_budget(self):
        own = self.add(11, path="/one.service")
        other = self.add(12, path="/two.service", uid=1001)
        members = iter((own, other, own, other, None))
        with patch.object(context, "_TASKS", 3):
            listing = context.ServiceListing(self.processes, members)
            both = listing.view()
            self.assertTrue(both["partial"])
            self.assertEqual([r["members"] for r in both["rows"]], [1, 1])
            self.assertEqual([r["key"] for r in listing.view(mine=True)["rows"]], ["11:10"])
            self.assertEqual(listing.view(), both)
        # Only one extra member is needed to detect truncation.
        self.assertEqual(list(members), [None])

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
        first, second = result["rows"][:2]
        self.assertNotEqual(first["serviceId"], second["serviceId"])
        self.processes[3].cgroup = "/b.slice/foo@one.service/child"
        moved = context.services(self.processes)["rows"][0]
        self.assertEqual((moved["key"], moved["serviceId"]), (first["key"], second["serviceId"]))

    def test_unreadable_membership_respects_the_visible_process_set(self):
        self.add(3, path=None, uid=1001)
        listing = context.ServiceListing(self.processes)
        self.assertTrue(listing.view()["incomplete"])
        self.assertFalse(listing.view(mine=True).get("incomplete"))
        self.assertFalse(context.services(self.processes, [dict(pid=3, key="3:9")])["partial"])

    def test_avoid_false_service_groups_and_invalid_paths(self):
        paths = [
            "", "/", "relative.service", "/user@1000.service", "/user@1000.service/init.scope",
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
        self.assertTrue(second["cpuPartial"] and second["ioPartial"])
        self.assertEqual((second["cpuMeasured"], second["ioMeasured"]), (1, 1))
        self.assertNotIn("memoryPartial", second)
        self.assertEqual((first["cpu"], first["io"], first["partial"]), (0, 0, False))
        self.assertEqual((third["cpu"], third["io"]), (None, None))
        for row in (first, third):
            self.assertNotIn("cpuPartial", row)
            self.assertNotIn("ioPartial", row)
        self.assertTrue(result["partial"])
        reversed_rows = context.services(dict(reversed(self.processes.items())))["rows"]
        self.assertEqual(reversed_rows, result["rows"])

    def test_service_subtotals_count_each_resource_and_preserve_ties(self):
        for pid, cpu, memory, io in [(2, .1, 10, None), (3, .2, None, 0), (4, .3, 10, None)]:
            self.add(pid, path="/mixed.service", cpu=cpu, memory=memory, io=io)
        self.add(5, path="/full.service", cpu=.6, memory=100, io=1)
        for order in (self.processes, dict(reversed(self.processes.items()))):
            listing = context.ServiceListing(order)
            for asc in (True, False):
                full, mixed = listing.view(sort="cpu", asc=asc)["rows"]
                self.assertEqual((full["unit"], mixed["cpu"]), ("full.service", .6))
                self.assertEqual((mixed["memory"], mixed["memoryMeasured"]), (20, 2))
                self.assertEqual((mixed["io"], mixed["ioMeasured"]), (0, 1))
                self.assertNotIn("cpuMeasured", mixed)
                self.assertNotIn("memoryMeasured", full)
                mixed["ioMeasured"] = 99
            self.assertEqual(listing.view(sort="io", asc=True)["rows"][0]["key"], "3:10")

    def test_service_order_and_jump_use_the_chosen_resource(self):
        self.add(20, path="/indexer.service", cpu=8, memory=30, io=5)
        self.add(21, path="/indexer.service/workers", cpu=1, memory=60, io=0)
        self.add(22, path="/indexer.service", cpu=0, memory=10, io=15)
        self.add(40, path="/audio.service", cpu=6, memory=125, io=0)
        self.add(50, path="/backup.service", cpu=None, memory=30, io=None)
        for sort, asc, expected in (
            ("cpu", False, [20, 40, 50]), ("cpu", True, [40, 20, 50]),
            ("memory", False, [40, 21, 50]), ("memory", True, [50, 21, 40]),
            ("io", False, [22, 40, 50]), ("io", True, [40, 22, 50]),
            ("name", True, [40, 50, 20]), ("name", False, [20, 50, 40]),
            (["unknown"], True, [20, 40, 50]),
        ):
            with self.subTest(sort=sort, asc=asc):
                rows = context.services(self.processes, sort=sort, asc=asc)["rows"]
                self.assertEqual([row["key"] for row in rows], [f"{pid}:10" for pid in expected])
                indexer = next(row for row in rows if row["unit"] == "indexer.service")
                self.assertEqual((indexer["cpu"], indexer["memory"], indexer["io"]), (9, 100, 20))

    def test_service_sort_uses_visible_members_before_ranking_and_limiting(self):
        for pid in reversed(range(10, 50)):
            self.add(pid, path=f"/unit-{pid}.service", cpu=50 - pid, memory=pid, io=pid)
        self.add(50, path="/unit-10.service", io=1000, uid=1001)
        # Unit 48's two members tie unit 49 on disk activity. Its higher CPU
        # total wins even though /proc returned unit 49 first.
        self.add(51, path="/unit-48.service", io=1)
        for options, leader, total in (({}, 50, 40), ({"mine": True}, 48, 40), ({"search": "unit 3"}, 39, 10)):
            with self.subTest(options=options):
                report = context.services(self.processes, sort="io", limit=1, **options)
                row, = report["rows"]
                self.assertEqual((row["key"], report["total"]), (f"{leader}:10", total))

    def test_service_name_sort_uses_display_labels_and_breaks_ties_by_pid(self):
        self.add(41, path="/user.slice/sshd.service")
        self.add(40, path="/system.slice/sshd.service")
        # "Login manager" comes before "SSH server" despite the unit names.
        self.add(80, path="/system.slice/systemd-logind.service")
        self.add(30, path="/system.slice/terminal.service")
        for asc, order in ((True, [80, 40, 41, 30]), (False, [30, 40, 41, 80])):
            rows = context.services(self.processes, sort="name", asc=asc)["rows"]
            self.assertEqual([row["key"] for row in rows], [f"{pid}:10" for pid in order])

    def test_service_clamped_cpu_ties_and_filtered_coverage(self):
        self.add(11, path="/first.service", cpu=95, memory=1)
        self.add(12, path="/first.service", cpu=50, memory=1)
        self.add(21, path="/second.service", cpu=80, memory=9)
        self.add(22, path="/second.service", cpu=25, memory=1)
        self.add(31, path="/third.service", cpu=None, io=None)
        listing = context.ServiceListing(self.processes)
        for asc in (False, True):
            report = listing.view(sort="cpu", asc=asc, limit=2)
            self.assertEqual([(r["key"], r["cpu"]) for r in report["rows"]], [("21:10", 100), ("11:10", 100)])
            self.assertFalse(report["partial"])
        self.assertTrue(listing.view(search="third")["partial"])
        self.assertFalse(listing.view(search="second")["partial"])

    def test_bounded_output_and_scan_budget(self):
        self.add(1)
        for pid in range(2, 14):
            self.add(pid, path=f"/service-{pid}.service", parent=1, cpu=pid)
        result = context.services(self.processes)
        children = context.relationships(self.processes, "1:10")
        self.assertEqual((len(result["rows"]), result["total"]), (8, 12))
        self.assertEqual((len(children["children"]), children["childCount"]), (8, 12))
        self.assertEqual([r["key"] for r in result["rows"]], [r["key"] for r in children["children"]])
        with patch.object(context, "_TASKS", len(self.processes)):
            self.assertEqual(context.relationships(self.processes, "1:10"), children)
        with patch.object(context, "_TASKS", 5):
            limited = context.relationships(self.processes, "1:10")
            self.assertTrue(limited["partial"])
            # The first five records include the selected parent itself.
            self.assertEqual(limited["childCount"], 4)
            self.assertEqual([r["pid"] for r in limited["children"]], [5, 4, 3, 2])
            self.assertTrue(context.services(self.processes)["partial"])
        with patch.object(context, "_UNITS", 2):
            self.assertTrue(context.services(self.processes)["partial"])
