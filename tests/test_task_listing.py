"""Synthetic task listing checks. No process, cgroup or window reads."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import applications, task_listing, workloads


def process(pid, name=b"worker", *, cpu=None, parent=1, uid=1000):
    return workloads._Process(pid, pid, parent, uid, name, "S", 1, 4096, 10, None,
                              "/jobs", uid == 1000, cpu=cpu)


class TaskListingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(task_listing, "user_name", lambda uid: f"user{uid}"))
        self.enterContext(patch.multiple(workloads, _HAS_PIDFD=True,
                                         _host_ticks=lambda: 100, _cgroup_facts=lambda _: []))
        self.enterContext(patch.object(workloads.time, "clock_gettime", return_value=600))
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

    def test_mixed_app_totals_mark_only_the_incomplete_reading(self):
        owner = process(5, b"editor", cpu=0)
        child = process(6, b"child", parent=5)
        query = dict(mode="apps", windows=[dict(pid=5, app="Editor")], selected="app:1000:editor")
        for child_cpu, child_io in ((None, None), (0, 0), (2, 15)):
            self.jobs._processes = {5: owner, 6: replace(child, cpu=child_cpu, io=child_io)}
            self.jobs._listing = None
            result = self.jobs.view(query)
            for row in (result["rows"][0], result["detail"]):
                self.assertEqual(row["cpu"], child_cpu or 0)
                self.assertEqual(row["io"], child_io)
                self.assertEqual(row.get("cpuPartial", False), child_cpu is None)
                self.assertEqual(row.get("ioPartial", False), child_io is not None)
                self.assertEqual(row.get("cpuMeasured"), 1 if child_cpu is None else None)
                self.assertEqual(row.get("ioMeasured"), 1 if child_io is not None else None)

    def test_graph_and_list_break_app_ties_the_same_way(self):
        alpha = replace(process(51, cpu=3), cgroup="/app-alpha.scope", io=30)
        helper = replace(process(52), cgroup=alpha.cgroup)
        zulu = replace(process(20, cpu=3), cgroup="/app-Zulu.scope", io=30, memory=8192)
        with patch.object(self.jobs, "_sample"):
            for tasks in ((zulu, helper, alpha), (alpha, helper, zulu)):
                self.jobs._processes = {task.pid: task for task in tasks}
                self.jobs._listing = None
                leaders = self.jobs.app_leaders(1, [])
                for field in ("cpu", "memory", "io"):
                    first, second = self.jobs.view(dict(mode="apps", sort=field))["rows"]
                    self.assertEqual(first[field], second[field])
                    self.assertEqual(leaders[field]["name"], first["displayName"])
                    self.assertEqual(bool(leaders[field].get("partial")), field != "memory")

    def test_concurrent_appimage_launches_keep_the_oldest_app_label(self):
        def pair(pid, start, label):
            launcher = replace(process(pid), start=start, cgroup=f"/app.slice/tool-appimage-{pid}.scope")
            child = replace(process(pid + 1, label, parent=pid), start=start + 1,
                            cgroup=f"/app.slice/app-tool-{pid + 1}.scope")
            return launcher, child

        tasks = pair(30, 1, b"Editor") + pair(10, 5, b"New Editor")
        for order in (tasks, reversed(tasks)):
            self.scan.return_value = {task.pid: task for task in order}
            row, = self.jobs.poll(1, dict(mode="apps"))["rows"]
            self.assertEqual((row["displayName"], row["members"]), ("Editor", 4))

    def test_windowless_app_label_does_not_depend_on_scan_order(self):
        old = replace(process(12), cgroup="/app.slice/app-Editor-12.scope", start=1)
        new = replace(process(10), cgroup="/app.slice/app-editor-10.scope", start=2)
        for members in ((old, new), (new, old)):
            self.scan.return_value = {p.pid: p for p in members}
            app, = self.jobs.poll(10, dict(mode="apps"))["rows"]
            self.assertEqual((app["name"], app["displayName"], app["members"]), ("Editor", "Editor", 2))

    def test_user_sort_uses_displayed_names_then_task_names_across_pages(self):
        names = {1000: "zoe", 1001: "Alex", 1002: "daemon"}
        tasks = [process(2, b"editor"), process(3, b"worker", uid=1001),
                 process(4, b"helper", uid=1001), process(5, b"index", uid=1002)]
        self.jobs._processes = {task.pid: task for task in tasks}
        query = dict(mode="processes", sort="user", limit=2, selected="2:2", frozen=True)
        with patch.object(task_listing, "user_name", names.__getitem__):
            page = self.jobs.view(query)
            self.assertEqual([row["pid"] for row in page["rows"]], [4, 3])
            self.assertEqual(page["selectedOffset"], 2)
            self.assertFalse(page["detail"]["canEnd"])
            page = self.jobs.view(dict(query, offset=2))
            self.assertEqual([row["user"] for row in page["rows"]], ["daemon", "zoe"])
            page = self.jobs.view(dict(query, asc=False, limit=4))
            self.assertEqual([row["pid"] for row in page["rows"]], [2, 5, 4, 3])
            page = self.jobs.view(dict(query, search="AL", asc=False))
            self.assertEqual([row["pid"] for row in page["rows"]], [4, 3])
            self.assertEqual(self.jobs.view(dict(query, mine=True))["count"], 1)
            self.assertEqual(self.jobs.view(dict(query, mode="apps"))["count"], 1)
        self.scan.assert_not_called()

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

    def test_typing_preserves_order_across_pages_without_resorting_matches(self):
        self.jobs._processes = {i: process(i, f"worker {i % 3}".encode(), cpu=i % 4) for i in range(1, 201)}
        query = dict(mode="processes", sort="cpu", limit=200)
        initial = self.jobs.view(query)["rows"]
        with patch.object(task_listing, "sorted", side_effect=AssertionError, create=True):
            for term in ("work", "worker", "Worker 1"):
                expected = [r for r in initial if term.casefold() in r["name"]]
                for offset in (0, 40):
                    page = self.jobs.view(dict(query, search=term, limit=40, offset=offset))
                    self.assertEqual(page["count"], len(expected))
                    self.assertEqual(page["rows"], expected[offset:offset + 40])
        # A column change and a broader search must each get a fresh sort.
        reverse = self.jobs.view(dict(query, search="worker 1", asc=True))
        self.assertEqual(reverse["rows"], sorted(expected, key=lambda r: r["cpu"]))
        self.assertEqual(self.jobs.view(query)["rows"], initial)

    def test_filtered_background_order_survives_expansion_and_narrowing(self):
        self.jobs._processes = {i: process(i, f"editor {i % 2}".encode(), cpu=i % 3) for i in range(1, 51)}
        query = dict(mode="apps", windows=[dict(pid=1, app="Editor")], sort="cpu", search="edit")
        # Keep the other workers independent of the window owner's ancestry.
        for p in self.jobs._processes.values():
            p.parent = 0
        first = self.jobs.view(query)["rows"]
        self.assertEqual(len(first), 50)
        key = first[0]["key"]
        expanded = self.jobs.view(dict(query, expanded=key, limit=100))["rows"]
        self.assertEqual(expanded[2:], first[1:])
        with patch.object(task_listing.TaskListing, "name_order", side_effect=AssertionError):
            self.assertEqual(self.jobs.view(query)["rows"], first)
            result = self.jobs.view(dict(query, search="editor 1"))["rows"]
            self.assertEqual(result, [first[0]] + [r for r in first[1:] if r["pid"] % 2])
        reversed_rows = self.jobs.view(dict(query, asc=True))["rows"]
        self.assertEqual(reversed_rows[1:], sorted(first[1:], key=lambda r: r["cpu"]))
        self.assertEqual(self.jobs.view(dict(query, search=""))["rows"][-1]["members"], 49)

    def test_clear_search_can_reuse_only_the_same_unfiltered_order(self):
        self.jobs._processes = {i: process(i, f"helper {i}".encode(), cpu=i % 7) for i in range(1, 401)}
        query = dict(mode="processes", sort="cpu", limit=20, offset=100)
        first = self.jobs.view(query)
        with patch.object(task_listing, "sorted", side_effect=AssertionError, create=True):
            self.jobs.view(dict(query, search="helper 35"))
            self.jobs.view(dict(query, search="helper 3"))
            self.jobs.view(dict(query, search="helper 1"))
            self.assertEqual(self.jobs.view(query), first)
            by_name = self.jobs.view(dict(query, sort="name"))
            self.assertEqual(by_name["count"], 400)
        self.jobs.view(dict(query, search="helper 1", sort="pid", asc=False))
        page = self.jobs.view(dict(query, sort="pid", asc=False))
        self.assertEqual(page["rows"][0]["pid"], 300)
        self.assertEqual(page["count"], 400)
        self.assertEqual(self.jobs.view(query), first)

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
        with patch.object(task_listing.TaskListing, "matching", side_effect=AssertionError):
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
        with patch.object(applications.Applications, "groups", side_effect=AssertionError):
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

    def test_process_jump_returns_only_the_page_with_the_exact_visible_target(self):
        self.jobs._processes = {pid: process(pid) for pid in range(100, 271)}
        self.jobs._processes[270] = process(270, b"target", uid=1001)
        query = dict(mode="processes", sort="pid", selected="270:270", locate=True, limit=50)
        with patch.object(self.jobs, "_complete_row", wraps=self.jobs._complete_row) as complete:
            page = self.jobs.view(query)
            self.assertEqual(complete.call_count, 21)
        self.assertEqual((page["offset"], page["count"]), (150, 171))
        self.assertEqual(page["rows"][-1]["key"], page["detail"]["key"])
        self.assertTrue(page["detail"]["visible"])
        self.assertNotIn("selectedOffset", page)
        self.assertEqual(set(self.jobs._visible), {r["key"] for r in page["rows"]})
        for changes in ({"mine": True}, {"scope": "/other"}, {"selected": "270:269"},
                        {"selected": "270"}, {"selected": ["270:270"]}):
            result = self.jobs.view(dict(query, **changes))
            self.assertEqual(result["offset"], 0)
            self.assertNotIn("detail", result)
        for changes in ({"search": "worker"}, {"locate": False}, {"locate": "true"}):
            result = self.jobs.view(dict(query, **changes))
            self.assertEqual(result["offset"], 0)
            self.assertFalse(result["detail"]["visible"])
        self.scan.assert_not_called()

    def test_last_page_uses_the_filtered_count_from_the_new_sample(self):
        query = dict(mode="processes", sort="pid", offset=50, limit=50, lastPage=True)
        for count, offset in ((102, 100), (50, 0), (0, 0)):
            self.scan.return_value = {i: process(i) for i in range(100, 100 + count)}
            page = self.jobs.poll(1, query)
            self.assertEqual((page["offset"], len(page["rows"])), (offset, count - offset))
            if count > 100:
                self.assertEqual(self.jobs.view(dict(query, search="102"))["offset"], 0)
                self.assertEqual(self.jobs.view(dict(query, lastPage=False))["offset"], 50)

    def test_follow_moves_with_the_same_task_before_publishing_a_new_ranking(self):
        rows = {i: replace(process(i), memory=i * 4096) for i in range(10, 160)}
        self.scan.return_value = rows
        query = dict(mode="processes", sort="memory", limit=10, selected="159:159", follow=True)
        first = self.jobs.poll(1, query)
        self.assertEqual(first["offset"], 0)
        self.assertIsNone(self.jobs._listing.positions)
        self.scan.return_value = {**rows, 159: replace(rows[159], memory=0)}
        moved = self.jobs.poll(2, query)
        self.assertEqual(moved["offset"], 140)
        self.assertTrue(moved["detail"]["visible"])
        self.assertEqual(moved["detail"]["key"], query["selected"])
        self.assertEqual(set(self.jobs._visible), {r["key"] for r in moved["rows"]})
        for changes in [dict(mine=True, search="absent"), dict(scope="/hidden"), dict(selected="159:0"),
                        dict(follow=False), dict(follow="true")]:
            page = self.jobs.view(dict(query, **changes))
            self.assertEqual(page["offset"], 0)
            self.assertFalse(page.get("detail", {}).get("canEnd"))
        self.scan.return_value = {**rows, 159: replace(rows[159], start=500, memory=0)}
        replaced = self.jobs.poll(3, query)
        self.assertNotIn("detail", replaced)
        self.assertEqual(replaced["offset"], 0)

    def test_follow_handles_expanded_children_and_app_headers(self):
        self.jobs._processes = {i: process(i, parent=10, cpu=i) for i in range(10, 120)}
        windows = [dict(pid=10, app="Editor"), dict(pid=119, app="Music")]
        query = dict(mode="apps", windows=windows, limit=10, sort="name", follow=True,
                     expanded="app:1000:editor")
        music = self.jobs.view(dict(query, selected="app:1000:music"))
        self.assertTrue(music["detail"]["visible"])
        self.assertEqual(music["offset"], 110)
        child = self.jobs.view(dict(query, selected="72:72"))
        self.assertGreater(child["offset"], 0)
        self.assertTrue(child["detail"]["visible"])
        self.assertEqual(child["parentOffset"], 0)
        collapsed = self.jobs.view(dict(query, expanded="", selected="72:72"))
        self.assertEqual(collapsed["selectedParent"], query["expanded"])
        self.assertFalse(collapsed["detail"]["visible"])

    def test_flat_rows_resolve_window_context_only_when_needed(self):
        self.jobs._processes = {i: process(i, b"runner", parent=1) for i in range(1, 401)}
        self.jobs._processes[1].parent = 0
        query = dict(mode="processes", windows=[dict(pid=1, app="Writer", title="Document")], limit=10)
        with patch.object(applications.Applications, "context", autospec=True,
                          side_effect=applications.Applications.context) as context:
            page = self.jobs.view(query)
            self.assertEqual(context.call_count, 10)
            self.assertEqual({r["title"] for r in page["rows"]}, {"Document"})
            self.assertIsNone(self.jobs._listing.positions)
            self.jobs.view(query)
            self.assertEqual(context.call_count, 10)
            page = self.jobs.view(dict(query, search="run", selected="399:399"))
            self.assertEqual(context.call_count, 21)
            self.assertEqual(page["detail"]["app"], "Writer")
            self.assertFalse(page["detail"]["canEnd"])
            self.assertIn("selectedOffset", page)
        self.assertEqual(self.jobs.view(dict(query, search="Document"))["count"], 400)
        query["windows"][0]["title"] = "New file"
        self.assertEqual(self.jobs.view(dict(query, search="document"))["count"], 0)
        self.assertEqual(self.jobs.view(dict(query, search="new file"))["count"], 400)
        self.assertEqual(self.jobs.view(dict(query, search="writer", windows=[]))["count"], 0)

    def test_folded_search_preserves_display_spelling_and_individual_pid_fallbacks(self):
        tasks = [process(11, b"  "), process(12, b"  "), process(13, "Straße".encode()),
                 process(14, b"STRASSE"), process(15, b"reader-\xff")]
        self.jobs._processes = {task.pid: task for task in tasks}

        def names(search="", asc=True):
            query = dict(mode="processes", sort="name", asc=asc, search=search)
            return [row["name"] for row in self.jobs.view(query)["rows"]]

        self.assertEqual(names(), ["11", "12", "reader-\ufffd", "Straße", "STRASSE"])
        self.assertEqual(names("strasse", asc=False), ["Straße", "STRASSE"])
        self.assertEqual(names("11"), ["11"])
        self.assertEqual(names("12"), ["12"])
        self.assertEqual(names("\ufffd"), ["reader-\ufffd"])

    def test_menu_app_search_uses_the_leader_for_each_user_in_the_same_scope(self):
        scope = r"/app.slice/app-Hyprland-gtk\x2dlaunch-1234afae.scope"
        tasks = [process(10, b"gtk-launch"), process(11, b"Music"), process(12, b"worker"),
                 process(13, b"Photos", uid=1001), process(14, b"worker", uid=1001)]
        self.jobs._processes = {task.pid: replace(task, cgroup=scope) for task in tasks}
        query = dict(mode="processes", sort="pid", search="music")
        self.assertEqual([r["pid"] for r in self.jobs.view(query)["rows"]], [10, 11, 12])
        query.update(search="photos")
        self.assertEqual([r["pid"] for r in self.jobs.view(query)["rows"]], [13, 14])
        self.assertEqual(self.jobs.view(dict(query, mine=True))["count"], 0)

    def test_search_many_launch_scopes_reuses_only_labels_from_the_filtered_sample(self):
        rows = {i: replace(process(i), cgroup=f"/app.slice/app-Reader{i}.scope") for i in range(1, 701)}
        self.scan.return_value = rows
        query = dict(mode="processes", sort="pid", limit=10)
        self.jobs.poll(1, query)
        # More distinct paths than the parser cache can hold. None of the
        # rows are displayed, so matching shouldn't need to parse them again.
        with patch.object(applications, "app_scope", side_effect=AssertionError):
            self.assertFalse(self.jobs.view(dict(query, search="missing"))["rows"])
        query.update(search="rEaDeR700")
        match, = self.jobs.view(query)["rows"]
        self.assertEqual((match["pid"], match["app"]), (700, "Reader700"))
        self.scan.return_value = {**rows, 700: replace(rows[700], cgroup=None)}
        self.assertEqual(self.jobs.poll(2, query)["count"], 0)
        self.assertEqual(self.jobs.view(dict(query, search="reader", scope="/unrelated"))["count"], 0)

    def test_frozen_links_are_read_only_even_on_an_already_formatted_page(self):
        self.scan.return_value = {10: process(10), 11: process(11, parent=10)}
        query = dict(mode="processes", sort="pid", limit=1, selected="10:10")
        self.assertTrue(self.jobs.poll(1, query)["detail"]["canEnd"])
        self.jobs.release_readers()
        with (patch.object(workloads, "_cgroup_facts", side_effect=AssertionError),
              patch.object(workloads, "_app_pss", side_effect=AssertionError)):
            parent = self.jobs.view(dict(query, frozen=True))
            child, = parent["detail"]["relations"]["children"]
            page = self.jobs.view(dict(query, frozen=True, selected=child["key"], locate=True))
            self.assertEqual(page["offset"], 1)
            self.assertEqual(page["detail"]["relations"]["parent"]["key"], "10:10")
            for view in parent, page:
                self.assertTrue(view["detail"]["visible"])
                self.assertFalse(view["detail"]["canEnd"])
                self.assertFalse(view["rows"][0]["canEnd"])
            self.assertEqual(self.jobs._visible, {"11:11": None})
        self.scan.assert_called_once()
        self.scan.return_value = {11: replace(process(11), start=100)}
        self.assertNotIn("detail", self.jobs.poll(2, dict(query, selected=child["key"])))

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
        with patch.object(task_listing, "relationships", wraps=task_listing.relationships) as lookup:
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
