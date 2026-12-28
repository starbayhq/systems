"""Synthetic task listing checks. No process, cgroup or window reads."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import workloads


def process(pid, name=b"worker", *, cpu=None, parent=1, uid=1000):
    return workloads._Process(pid, pid, parent, uid, name, "S", 1, 4096, 10, None,
                              "/jobs", uid == 1000, cpu=cpu)


class TaskListingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(workloads, _user=lambda uid: f"user{uid}", _HAS_PIDFD=True,
                                         _host_ticks=lambda: 100, _uptime=lambda: 600, _cgroup_facts=lambda _: []))
        self.enterContext(patch.object(workloads.os, "getuid", return_value=1000))
        self.jobs = workloads.Workloads()
        self.scan = self.enterContext(patch.object(self.jobs, "_scan"))

    def test_descending_sort_keeps_text_key_ties_and_missing_counters_last(self):
        tasks = [process(9, b"z"), process(2, b"Beta", cpu=1), process(3, b"a", cpu=0),
                 process(20, b"BETA", cpu=1), process(4, b"A", cpu=1), process(5, b"b")]
        self.jobs._processes = {task.pid: task for task in tasks}
        for field, asc, expected in (
            ("cpu", False, [4, 20, 2, 3, 5, 9]),
            ("cpu", True, [3, 4, 20, 2, 5, 9]),
            ("name", False, [9, 20, 2, 5, 3, 4]),
            ("io", False, [3, 4, 5, 20, 2, 9]),
            ("pid", True, [2, 3, 4, 5, 9, 20]),
        ):
            with self.subTest(field=field, asc=asc):
                result = self.jobs.view(dict(sort=field, asc=asc))
                self.assertEqual([r["pid"] for r in result["rows"]], expected)

    def test_search_refines_all_pages_and_rebuilds_after_backspace_or_replacement(self):
        self.jobs._processes = {1: process(1, b"apple"), 2: process(2, b"apricot"), 3: process(3, b"pear")}
        for text, sort, expected in (("AP", "pid", 1), ("ric", "name", 2), ("ap", "name", 1),
                                     ("apri", "memory", 2), ("apri", "pid", 2), ("pear", "cpu", 3)):
            page = self.jobs.view(dict(search=text, mode="processes", sort=sort, limit=1))
            self.assertEqual([row["pid"] for row in page["rows"]], [expected])
            self.assertEqual(page["count"], 2 if text.lower() == "ap" else 1)

    def test_background_and_expanded_app_keep_independent_ties_on_resort(self):
        self.jobs._processes = {1: process(1, b"editor"), 2: process(2, b"child", parent=1),
                                3: process(3, b"editor helper", parent=0)}
        query = dict(mode="apps", search="editor", windows=[dict(pid=1, app="Editor")],
                     expanded="app:1000:editor")
        for field in ("name", "cpu", "memory"):
            rows = self.jobs.view(dict(query, sort=field))["rows"]
            self.assertEqual([row["pid"] for row in rows], [None, 2, 1, 3])

    def test_apps_keep_siblings_and_off_page_matches_when_refining_search(self):
        self.jobs._processes = {1: process(1, b"red"), 2: process(2, b"redwood", parent=1),
                                3: process(3, b"red fox", parent=0), 4: process(4, b"redwood worker", parent=0),
                                5: process(5, b"owl", parent=0)}
        query = dict(mode="apps", windows=[dict(pid=1, app="Editor")], sort="pid")
        first = self.jobs.view(dict(query, search="red", limit=1))
        self.assertEqual(first["count"], 3)
        group = first["rows"][0]["key"]
        refined = dict(query, search="REDWOOD")
        self.assertEqual([r["pid"] for r in self.jobs.view(refined)["rows"]], [None, 4])
        with patch.object(workloads._Member, "matches", side_effect=AssertionError):
            rows = self.jobs.view(dict(refined, expanded=group, asc=False))["rows"]
            self.assertEqual([r["pid"] for r in rows], [None, 2, 1, 4])
        for search, expected in (("red", [None, 3, 4]), ("owl", [5]), ("", [None, None])):
            self.assertEqual([r["pid"] for r in self.jobs.view(dict(query, search=search))["rows"]], expected)

    def test_large_expansion_search_and_reselection_share_only_filtered_members(self):
        self.jobs._processes = {pid: process(pid, parent=10) for pid in range(11, 3011)}
        self.jobs._processes.update({10: process(10, b"writer"), 3010: process(3010, b"needle", parent=10),
                                     3011: process(3011, b"needle", uid=1001)})
        query = dict(mode="apps", mine=True, windows=[dict(pid=10, app="Writer", title="Work")],
                     selected="3010:3010", sort="pid", limit=50)
        first = self.jobs.view(query)
        parent = first["selectedParent"]
        self.assertEqual(first["rows"][0]["members"], 3001)
        with patch.object(self.jobs, "_rows", side_effect=AssertionError):
            expanded = dict(query, expanded=parent, search="NEEDLE")
            match = self.jobs.view(expanded)
            self.assertEqual((match["count"], match["selectedOffset"]), (3002, 3000))
            self.assertFalse(match["detail"]["canEnd"])
            last = self.jobs.view(dict(expanded, offset=3000))
            self.assertTrue(last["detail"]["canEnd"])
            self.assertEqual(last["parentOffset"], 0)
            last["rows"][-1].update(name="changed", canEnd=False)
            last["parent"]["name"] = "changed"
            again = self.jobs.view(dict(expanded, offset=3000))
            self.assertEqual((again["parent"]["name"], again["rows"][-1]["name"]), ("Writer", "needle"))
            self.assertTrue(again["rows"][-1]["canEnd"])
            hidden = self.jobs.view(dict(expanded, search="missing", asc=False))
            self.assertEqual(hidden["rows"], [])
            self.assertNotIn("selectedParent", hidden)
            self.assertFalse(hidden["detail"]["canEnd"])
            self.assertFalse(self.jobs._visible)
            self.assertNotIn("detail", self.jobs.view(dict(query, selected="3011:3011")))
            self.assertNotIn("detail", self.jobs.view(dict(query, selected="3010:1")))
        query["windows"][0]["title"] = "Revised"
        self.assertEqual(self.jobs.view(query)["detail"]["title"], "Revised")
        self.assertEqual(self.jobs.view(dict(query, mine=False, search="needle"))["count"], 2)
        self.scan.assert_not_called()

    def test_cached_pages_never_extend_visibility_or_survive_refresh(self):
        initial = {pid: process(pid) for pid in range(100, 2100)}
        query = dict(mode="processes", sort="pid", limit=50, selected="100:100")
        self.scan.return_value = initial
        self.assertTrue(self.jobs.poll(1, query)["detail"]["canEnd"])
        for offset in range(50, 2000, 50):
            page = self.jobs.view(dict(query, offset=offset))
            self.assertEqual(set(self.jobs._visible), {row["key"] for row in page["rows"]})
            self.assertEqual(page["selectedOffset"], 0)
            self.assertFalse(page["detail"]["canEnd"])
        self.assertLessEqual(len(self.jobs._listing.pages), 2)
        self.assertTrue(self.jobs.view(query)["detail"]["canEnd"])
        self.scan.return_value = {100: replace(initial[100], start=500, comm=b"new", protected=True)}
        refreshed = self.jobs.poll(2, query)
        self.assertNotIn("detail", refreshed)
        row, = refreshed["rows"]
        self.assertEqual((row["key"], row["name"], row["canEnd"]), ("100:500", "new", False))
        self.assertEqual(self.jobs._visible, {"100:500": None})

    def test_related_links_survive_caller_edits_but_never_a_filter_or_refresh(self):
        self.scan.return_value = {10: process(10), 11: process(11, parent=10, uid=1001)}
        query = dict(mode="processes", sort="pid", selected="10:10")
        child, = self.jobs.poll(1, query)["detail"]["relations"]["children"]
        child["key"] = "changed"
        with patch.object(workloads, "relationships", wraps=workloads.relationships) as lookup:
            self.jobs.view(dict(query, selected="11:11"))
            again = self.jobs.view(query)["detail"]["relations"]
            self.assertEqual(again["children"][0]["key"], "11:11")
            self.assertEqual(lookup.call_count, 1)
        hidden = self.jobs.view(dict(query, offset=1, limit=1))["detail"]
        self.assertNotIn("relations", hidden)
        self.assertFalse(hidden["canEnd"])
        self.assertFalse(self.jobs.view(dict(query, mine=True))["detail"]["relations"]["children"])
        self.assertEqual(self.jobs.view(query)["detail"]["relations"]["childCount"], 1)
        self.scan.return_value = {10: process(10), 11: process(11)}
        self.assertFalse(self.jobs.poll(2, query)["detail"]["relations"]["children"])


if __name__ == "__main__":
    unittest.main()
