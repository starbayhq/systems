"""Cgroup v2 fixtures only. Never inspect or modify the running hierarchy."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.constraints import Constraints


class ConstraintsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / "groups"
        self.root.mkdir()
        self.monitor = Constraints(self.root)

    def write(self, group, **files):
        folder = self.root / group.lstrip("/")
        folder.mkdir(parents=True, exist_ok=True)
        for name, value in files.items():
            (folder / name).write_text(str(value))
        return folder

    def sample(self, now, *paths):
        rows = self.monitor.sample(now, iter(paths))
        json.dumps(rows, allow_nan=False)
        return rows

    def test_quota_is_context_not_evidence(self):
        name = r"/user.slice/app-blue\x2dbird-779.scope"
        group = self.write(name, **{
            "cpu.max": "150000 100000", "cpu.stat": "nr_throttled 17",
            "memory.current": 998, "memory.max": 1000, "memory.high": 990,
            "memory.events.local": "high 98\nmax 3\noom_kill 1\n",
        })
        self.assertEqual(self.sample(1, name), [])
        self.assertEqual(self.sample(2, name), [])
        (group / "cpu.stat").write_text("nr_throttled 23\nthrottled_usec 3200000")
        row, = self.sample(4.5, name)
        self.assertEqual(row, {
            "path": name, "name": "blue-bird", "resource": "cpu", "pressure": None,
            "current": 998, "limit": 1000, "high": 990, "quota": 1.5, "seconds": 2.5,
            "events": {"throttled": 6, "high": 0, "max": 0, "oomKill": 0},
            "reason": "throttled",
        })
        self.assertFalse(self.sample(5, name))

    def test_equal_memory_readings_keep_distinct_cpu_events(self):
        common = {"memory.events.local": "high 7\nmax 0\noom_kill 0\n"}
        for path, count in (("/a", 4), ("/b", 9)):
            self.write(path, **common, **{"cpu.stat": f"usage_usec 800\nnr_throttled {count}\n"})
        self.assertFalse(self.sample(1, "/a", "/b"))
        self.write("/a", **{"cpu.stat": "usage_usec 902\n\tnr_throttled\t6 \nthrottled_usec 90\n"})
        self.write("/b", **{"memory.events.local": "high 9\nmax 1\noom_kill 0\n"})
        a, b = sorted(self.sample(2, "/a", "/b"), key=lambda row: row["path"])
        self.assertEqual(a["events"], dict(high=0, max=0, oomKill=0, throttled=2))
        self.assertEqual(b["events"], dict(high=2, max=1, oomKill=0, throttled=0))
        self.assertFalse(self.sample(3, "/a", "/b"))

    def test_only_exact_valid_throttling_counter_rows_advance(self):
        for malformed in ("xnr_throttled 3", "nr_throttled_usec 3", "nr_throttled 3 extra",
                          "nr_throttled 3.0", "nr_throttled 123456789012345678901", "nr_throttled\n3"):
            with self.subTest(malformed=malformed):
                self.monitor.clear()
                for now, value in enumerate(("nr_throttled 1", malformed, "nr_throttled 9")):
                    self.write("/task", **{"cpu.stat": value})
                    self.assertFalse(self.sample(now, "/task"))

    def test_shared_parent_limit_keeps_its_own_usage(self):
        paths = ["/build.slice/compiler", "/build.slice/linker", "/build.slice/linker"]
        for name in paths:
            self.write(name, **{"memory.current": 20, "memory.max": "max"})
        parent = self.write("/build.slice", **{"memory.events.local": "high 7",
                            "memory.high": 80, "memory.max": 100, "memory.current": 93})
        self.assertFalse(self.sample(0, *paths))
        (parent / "memory.events.local").write_text("high 12")
        row, = self.sample(2, *paths)
        self.assertEqual((row["path"], row["current"], row["limit"], row["high"]),
                         ("/build.slice", 93, 100, 80))
        self.assertEqual((row["resource"], row["reason"], row["events"]["high"]), ("memory", "high", 5))

    def test_hierarchical_counters_do_not_duplicate_a_child_event(self):
        leaf = "/dev.slice/session.scope/job"
        for path in ("/dev.slice", leaf):
            self.write(path, **{"memory.events": "high 20\nmax 0\noom_kill 0"})
        self.sample(2, leaf)
        for path in ("/dev.slice", leaf):
            self.write(path, **{"memory.events": "high 20\nmax 5\noom_kill 1"})
        row, = self.sample(3, leaf)
        self.assertEqual((row["path"], row["reason"], row["events"]["max"]), (leaf, "oomKill", 5))

    def test_local_counters_preferred_and_pressure_deduplicated(self):
        for path in ("/u", "/u/a"):
            self.write(path, **{"cpu.pressure": "some avg10=8.40 avg60=10\n",
                                "memory.events": "max 1", "memory.events.local": "max 0"})
        row, = self.sample(0, "/u/a")
        self.assertEqual((row["path"], row["resource"], row["pressure"]), ("/u/a", "cpu", 8.4))
        self.assertIsNone(row["seconds"])
        self.assertTrue(all(value is None for value in row["events"].values()))
        self.write("/u", **{"memory.events": "max 15"})
        self.write("/u/a", **{"cpu.pressure": "some avg10=1.70", "memory.events.local": "max 1"})
        rows = self.sample(1, "/u/a")
        self.assertEqual([(row["path"], row["reason"]) for row in rows],
                         [("/u/a", "max"), ("/u", "pressure")])

    def test_pressure_changes_with_unchanged_sparse_counters(self):
        self.write("/job", **{"memory.events.local": "high 7\nmax bad\n",
                              "io.pressure": "some avg10=0.00 avg60=1.50"})
        for now in (0, 2):
            self.assertFalse(self.sample(now, "/job"))
            self.assertEqual((self.monitor.observed, self.monitor.partial), (1, False))
        self.write("/job", **{"io.pressure": "some avg10=5.00 avg60=1.50"})
        row, = self.sample(4, "/job")
        self.assertEqual((row["resource"], row["pressure"], row["seconds"]), ("disk", 5, 2))
        self.assertEqual(row["events"], dict(high=0, max=None, oomKill=None, throttled=None))
        self.write("/job", **{"io.pressure": "some avg10=0.00 avg60=1.50"})
        self.assertFalse(self.sample(6, "/job"))
        self.write("/job", **{"memory.events.local": "high 8\nmax bad\n",
                              "memory.pressure": "some avg10=0.00 avg60=0.00"})
        row, = self.sample(8, "/job")
        self.assertEqual((row["reason"], row["events"]["high"], row["pressure"]), ("high", 1, 0.0))

    def test_aggregate_pressure_does_not_hide_two_different_stalled_jobs(self):
        editor = "/session/apps/editor.scope"
        build = "/session/apps/build.scope"
        for name, pressure in (("/session", 25), ("/session/apps", 21), (editor, 12), (build, 14)):
            self.write(name, **{"cpu.pressure": f"some avg10={pressure}.00", "cpu.stat": "nr_throttled 0"})
        rows = self.sample(1, editor, build)
        self.assertEqual([(r["name"], r["pressure"]) for r in rows], [("build", 14), ("editor", 12)])
        # A measured throttling event is stronger evidence of a shared
        # limit than either child's wait time alone.
        self.write("/session/apps", **{"cpu.stat": "nr_throttled 3"})
        row, = self.sample(2, editor, build)
        self.assertEqual((row["name"], row["reason"], row["pressure"]), ("apps", "throttled", 21))

    def test_pressure_only_group_loses_and_recovers_coverage(self):
        group = self.write("/job", **{"cpu.pressure": "some avg10=0.00 avg60=0.00"})
        self.assertFalse(self.sample(0, "/job"))
        self.assertEqual((self.monitor.observed, self.monitor.partial), (1, False))
        self.write("/job", **{"cpu.pressure": "some avg10=0.00x avg60=0.00"})
        self.assertFalse(self.sample(2, "/job"))
        self.assertEqual((self.monitor.observed, self.monitor.partial), (0, True))
        (group / "cpu.pressure").unlink()
        self.assertFalse(self.sample(4, "/job"))
        self.assertEqual((self.monitor.observed, self.monitor.partial), (0, True))
        self.write("/job", **{"cpu.pressure": "some avg10=8.00 avg60=0.00"})
        row, = self.sample(6, "/job")
        self.assertEqual((self.monitor.observed, self.monitor.partial), (1, False))
        self.assertEqual((row["pressure"], row["seconds"]), (8, None))

    def test_material_stalls_ranked_and_bounded(self):
        for n in range(12):
            self.write(f"/task{n}", **{"io.pressure": f"some avg10={n}.00 avg60=33\nfull avg10=80"})
        names = [f"/task{n}" for n in range(12)]
        self.write("/task0", **{"memory.events": "oom_kill 0"})
        rows = self.sample(1, *names)
        self.assertEqual([r["pressure"] for r in rows], [11, 10, 9, 8, 7])
        self.assertTrue(all(r["resource"] == "disk" for r in rows))
        self.write("/task0", **{"memory.events": "oom_kill 1"})
        rows = self.sample(2, *names)
        self.assertEqual([r["pressure"] for r in rows], [None, 11, 10, 9, 8])
        self.assertEqual(rows[0]["reason"], "oomKill")

    def test_missing_or_invalid_values(self):
        self.write("/a", **{"io.pressure": "full avg10=95", "cpu.pressure": "some avg10=4.99",
                            "memory.pressure": "some avg10=101", "memory.events": "max 4 extra",
                            "memory.current": "-2", "memory.high": "max", "memory.max": "bad",
                            "cpu.max": "2000 0", "cpu.stat": "nr_throttled -5"})
        self.assertEqual(self.sample(1, "/a"), [])
        self.write("/a", **{"cpu.pressure": "some avg10=nan", "memory.pressure": "some avg10=5.00"})
        row, = self.sample(2, "/a")
        self.assertEqual((row["resource"], row["pressure"]), ("memory", 5))
        for key in ("current", "limit", "high", "quota", "seconds"):
            self.assertIsNone(row[key])

    def test_reset_gap_and_replacement_do_not_inherit_events(self):
        for now, value in [(1, 7), (1, 9), (0, 20), (2, 1), (3, "bad"), (4, 50)]:
            group = self.write("/a", **{"cpu.stat": f"nr_throttled {value}"})
            self.assertFalse(self.sample(now, "/a"))
        group.rename(self.root / "old")
        self.write("/a", **{"cpu.stat": "nr_throttled 100"})
        self.assertFalse(self.sample(5, "/a"))
        self.assertFalse(self.sample(6))
        self.write("/a", **{"cpu.stat": "nr_throttled 110"})
        self.assertFalse(self.sample(7, "/a"))
        self.monitor.clear()
        self.write("/a", **{"cpu.stat": "nr_throttled 120"})
        self.assertFalse(self.sample(8, "/a"))

    def test_paths_cannot_escape_or_double_as_controller_files(self):
        self.write("/", **{"cpu.pressure": "some avg10=60"})
        outside = self.write("../outside", **{"cpu.pressure": "some avg10=50"})
        (self.root / "link").symlink_to(outside)
        (self.write("/bad") / "cpu.pressure").symlink_to(outside / "cpu.pressure")
        self.assertFalse(self.sample(1, None, "/", "", "/.", "/../outside", "//outside",
                                     "/a/../../outside", "/a\x00", "relative", "/bad", "/link/child"))

    def test_many_jobs_have_a_fixed_read_budget(self):
        with patch("engine.constraints._MAX_GROUPS", 3):
            for name in ("a", "b", "c", "d"):
                self.write("/jobs/" + name, **{"cpu.pressure": "some avg10=33"})
            rows = self.sample(3, "/jobs/a", "/jobs/a", "/jobs/b", "/jobs/c", "/jobs/d")
            self.assertEqual([r["name"] for r in rows], ["a", "b"])

    def test_only_an_exceeded_budget_marks_coverage_partial(self):
        for name in ("a", "b", "c"):
            self.write("/" + name, **{"cpu.stat": "nr_throttled 0"})
        with patch("engine.constraints._MAX_GROUPS", 2):
            self.sample(1, "/a", "/b", "/a")
            self.assertEqual((self.monitor.observed, self.monitor.partial), (2, False))
            self.sample(2, "/a", "/b", "/c")
            self.assertEqual((self.monitor.observed, self.monitor.partial), (2, True))

    def test_denied_subtree_marks_coverage_and_recovers_without_a_counter_jump(self):
        for name in ("active", "blocked"):
            self.write("/" + name, **{"cpu.stat": "nr_throttled 0"})
        self.sample(1, "/active", "/blocked")
        real_open = os.open

        def guarded(name, *args, **kwargs):
            if name == "blocked":
                raise PermissionError()
            return real_open(name, *args, **kwargs)

        with patch("engine.constraints.os.open", guarded):
            self.assertFalse(self.sample(2, "/active", "/blocked"))
            self.assertEqual((self.monitor.observed, self.monitor.partial), (1, True))
        self.write("/blocked", **{"cpu.stat": "nr_throttled 20"})
        self.assertFalse(self.sample(3, "/active", "/blocked", "/departed"))
        self.assertEqual((self.monitor.observed, self.monitor.partial), (2, False))

    def test_last_task_killed_before_next_scan(self):
        self.write("/live", **{"cpu.stat": "nr_throttled 0"})
        self.write("/job", **{"memory.events.local": "oom_kill 8", "memory.max": 8000})
        self.assertFalse(self.sample(1, "/job", "/live"))
        # No process now names this group, but the controller still exists.
        self.write("/job", **{"cgroup.events": "populated 0\nfrozen 0\n", "memory.events.local": "oom_kill 9",
                              "cpu.pressure": "some avg10=42.00"})
        row, = self.sample(3, "/live")
        self.assertEqual((row["path"], row["reason"], row["events"]["oomKill"], row["seconds"], row["limit"]),
                         ("/job", "oomKill", 1, 2, 8000))
        self.assertTrue(row["empty"])
        self.assertEqual((self.monitor.observed, self.monitor.partial), (1, False))
        self.write("/job", **{"memory.events.local": "oom_kill 15"})
        self.assertFalse(self.sample(5, "/live"))

    def test_last_check_requires_the_same_empty_group(self):
        paths = ["/moved", "/unknown", "/reused", "/deleted"]
        for path in paths:
            self.write(path, **{"memory.events.local": "oom_kill 0"})
        self.sample(1, *paths)
        (self.root / "deleted").rename(self.root / "retired")
        (self.root / "reused").rename(self.root / "previous")
        self.write("/moved", **{"cgroup.events": "populated 1", "memory.events.local": "oom_kill 3"})
        self.write("/unknown", **{"memory.events.local": "oom_kill 7"})
        self.write("/reused", **{"cgroup.events": "populated 0", "memory.events.local": "oom_kill 2"})
        self.assertFalse(self.sample(3))
        self.assertEqual((self.monitor.observed, self.monitor.partial), (0, False))
        self.assertFalse(self.sample(5, *paths))

    def test_last_check_shares_the_budget_and_deduplicates_parent_counts(self):
        self.write("/jobs", **{"memory.events": "oom_kill 0"})
        self.write("/jobs/done", **{"memory.events": "oom_kill 0"})
        self.write("/jobs/live", **{"cpu.stat": "nr_throttled 0"})
        self.sample(1, "/jobs/done", "/jobs/live")
        self.write("/jobs", **{"memory.events": "oom_kill 1"})
        self.write("/jobs/done", **{"cgroup.events": "populated 0", "memory.events": "oom_kill 1"})
        row, = self.sample(2, "/jobs/live")
        self.assertEqual(row["path"], "/jobs/done")
        self.write("/new", **{"io.pressure": "some avg10=10.00"})
        with patch("engine.constraints._MAX_GROUPS", 1), patch("engine.constraints.os.open", wraps=os.open) as reads:
            row, = self.sample(3, "/new")
        self.assertEqual(row["path"], "/new")
        self.assertFalse(self.monitor.partial)
        self.assertNotIn("jobs", (call.args[0] for call in reads.call_args_list))

    def test_last_event_passes_through_a_branch_we_can_no_longer_check(self):
        # A different user's process keeps the middle group populated.
        # Only the empty leaf and the shared ancestor are still comparable.
        paths = ("/jobs", "/jobs/session", "/jobs/session/done")
        for name in paths:
            self.write(name, **{"memory.events": "oom_kill 0"})
        self.write("/jobs/live", **{"cpu.stat": "nr_throttled 0"})
        self.sample(1, paths[-1], "/jobs/live")
        for name in paths:
            self.write(name, **{"memory.events": "oom_kill 1"})
        self.write(paths[1], **{"cgroup.events": "populated 1"})
        self.write(paths[2], **{"cgroup.events": "populated 0"})
        rows = self.sample(2, "/jobs/live")
        self.assertEqual([(r["path"], r["events"]["oomKill"]) for r in rows], [(paths[2], 1)])


if __name__ == "__main__":
    unittest.main()
