"""Resource history using only private temporary databases and fixture meters."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import trends
from engine.trends import RANGES, Trends


WALL = 20000 * 86400
HOUR, DAY = 3600, 86400


def meter(value, temp=None, key="cpu", **extra):
    return dict(key=key, kind=key.partition(":")[0], value=value,
                facts=[["Temperature", temp, "°C"]], **extra)


class TrendsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "trends/history.sqlite3"

    def store(self):
        instance = Trends(self.path)
        self.addCleanup(instance.close)
        return instance

    def report(self, store, offset=0, key="cpu", span=HOUR, meters=(), **kwargs):
        result = store.sample(meters, offset, WALL + offset, key=key, span=span, **kwargs)
        self.assertTrue(result["available"])
        self.assertEqual(result["history"]["key"], key)
        json.dumps(result, allow_nan=False)
        return result["history"]["rows"]

    def test_default_is_off_without_sqlite_or_even_a_directory(self):
        store = self.store()
        with patch.dict(sys.modules, {"sqlite3": None}):
            self.assertFalse(store.enabled())
            for choice in (None, 1, "on", False):
                result = store.sample([meter(90)], 0, WALL, recording=choice)
                self.assertIs(result["recording"], False)
                self.assertIsNone(result["history"])
            empty = self.report(store)[-1]
            self.assertEqual(empty, dict(at=WALL, count=0, average=None, peak=None,
                                         tempCount=0, tempAverage=None, tempPeak=None))
            self.assertTrue(store.sample([], 0, WALL, clear=True)["cleared"])
        self.assertFalse(self.path.parent.exists())

    def test_default_path_and_unrelated_data_are_private(self):
        root = self.path.parent.parent
        with patch.dict("os.environ", XDG_STATE_HOME=str(root)), closing(Trends()) as store:
            row = meter(25, 50, name="SECRET MODEL", apps=["SECRET APP"])
            row["facts"].append(["Process name", "SECRET FACT", ""])
            self.assertTrue(store.sample([row, meter(18, key="network")], 1, WALL,
                                         recording=True)["recording"])
            self.assertEqual(store.path, root / "systems/trends/history.sqlite3")
            self.assertTrue(store.enabled())
            for folder in (root / "systems", store.path.parent):
                self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"SECRET", store.path.read_bytes())
            self.assertNotIn(b"network", store.path.read_bytes())

    def test_measurements_are_independent_and_survive_reopen(self):
        writer = self.store()
        writer.sample([meter(None, 50), meter(58, key="memory")], 0, WALL, recording=True)
        writer.sample([meter(0), meter(60, key="memory")], 1, WALL + 1)
        writer.sample([meter(90, 54), meter(62, key="memory")], 2, WALL + 2)
        expected = dict(at=WALL, count=2, average=45, peak=90, tempCount=2, tempAverage=52, tempPeak=54)
        self.assertEqual(self.report(writer, 3)[-1], expected)
        writer.close()
        reader = self.store()
        self.assertTrue(reader.enabled())
        self.assertEqual(self.report(reader, 4)[-1], expected)
        memory = self.report(reader, 4, "memory")[-1]
        self.assertEqual((memory["count"], memory["average"], memory["peak"]), (3, 60, 62))
        self.assertIsNone(memory["tempPeak"])

    def test_gpu_keys_not_display_name_or_order_and_sleeping_cards_are_gaps(self):
        first, second = "gpu:0000:01:00.0", "gpu:0000:04:00.0"
        store = self.store()
        store.sample([meter(69, 63, first, name="GPU"), meter(3, 44, second, name="GPU")],
                     1, WALL, recording=True)
        data = [meter(0, 0, second, sleeping=True), meter(None, 75, first)]
        a = self.report(store, 60, first, meters=data)
        b = self.report(store, 60, second)
        self.assertEqual((a[-2]["peak"], a[-2]["tempPeak"]), (69, 63))
        self.assertEqual((b[-2]["peak"], b[-2]["tempPeak"]), (3, 44))
        self.assertEqual((a[-1]["count"], a[-1]["tempPeak"]), (0, 75))
        self.assertEqual((b[-1]["average"], b[-1]["tempAverage"]), (None, None))

    def test_invalid_sensors_and_ranges_never_supply_points(self):
        store = self.store()
        fake = meter(None)
        fake["facts"] = [["Temperature", 45, "°F"], ["VRAM used", 60, "B"], None]
        bad = [fake, meter(True, False), meter(-1, -51), meter(101, 151),
               meter(float("nan"), float("inf")), meter(10, key="gpu:bad/path"), {}]
        row = self.report(store, meters=bad, recording=True)[-1]
        self.assertEqual((row["count"], row["tempCount"]), (0, 0))
        for key, span in [("disk", HOUR), ("cpu", HOUR + 1), ("memory", "3600"), ([], HOUR)]:
            self.assertIsNone(store.sample([], 1, WALL, key=key, span=span)["history"])
        for now, wall in [(True, WALL), (0, -1), (0, float("inf")), (float("nan"), WALL)]:
            self.assertFalse(store.sample([meter(100)], now, wall)["available"])

    def test_each_range_has_aligned_buckets_and_real_gaps(self):
        store = self.store()
        store.sample([meter(20, 40)], 0, WALL, recording=True)
        for span, step in RANGES.items():
            report = store.sample([], step + 16, WALL + step + 16, key="cpu", span=span)["history"]
            self.assertEqual((report["span"], report["step"]), (span, step))
            self.assertEqual(report["buckets"], span // step)
            self.assertEqual(report["start"], WALL + step * 2 - span)
            self.assertEqual([row["at"] for row in report["rows"]],
                             list(range(report["start"], WALL + step + 1, step)))
            self.assertEqual(report["rows"][-2]["average"], 20)
            self.assertIsNone(report["rows"][-1]["average"])
        self.assertTrue(all(r["peak"] is None for r in self.report(store, HOUR)))

    def test_coarse_ranges_weight_observations_not_minute_averages(self):
        store = self.store()
        store.sample([meter(5, -5)], 1, WALL, recording=True)
        store.sample([meter(10)], 2, WALL + 1)
        store.sample([meter(90, -1)], 240, WALL + 240)
        result = self.report(store, 241, span=DAY)[-1]
        self.assertEqual((result["average"], result["peak"], result["count"]), (35, 90, 3))
        self.assertEqual((result["tempAverage"], result["tempPeak"]), (-3, -1))
        minutes = self.report(store, 241)
        self.assertEqual([r["count"] for r in minutes[-5:]], [2, 0, 0, 0, 1])

    def test_coarse_buckets_exclude_later_minutes_and_adjacent_intervals(self):
        store = self.store()
        for span in (DAY, 7 * DAY, 30 * DAY):
            step = RANGES[span]
            with self.subTest(span=span):
                store.sample([], 0, WALL, clear=True)
                store.sample([meter(10, -3)], 0, WALL, recording=True)
                store.sample([meter(40, 44)], step - 60, WALL + step - 60)
                store.sample([meter(None, 29)], step, WALL + step)
                store.sample([meter(100, 80)], step + 60, WALL + step + 60)
                previous, current = self.report(store, step, span=span)[-2:]
                self.assertEqual((previous["count"], previous["average"], previous["tempPeak"]), (2, 25, 44))
                self.assertEqual((current["count"], current["peak"], current["tempPeak"]), (0, None, 29))
                self.assertEqual(self.report(store, step + 60, span=span)[-1]["peak"], 100)

    def test_unrecognized_thermal_channel_keeps_history_unavailable(self):
        store = self.store()
        store.sample([meter(22)], 0, WALL, recording=True)
        self.assertEqual(self.report(store, span=DAY)[-1]["peak"], 22)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE readings SET thermal=2")
        self.assertFalse(store.sample([], 1, WALL + 1, key="cpu", span=DAY)["available"])

    def test_unchanged_chart_reuses_buckets_and_adds_pending_readings_once(self):
        store = self.store()
        self.report(store, span=30 * DAY, meters=[meter(10, 62)], recording=True)
        with patch.object(trends, "_bucket", wraps=trends._bucket) as read:
            pending = self.report(store, 2, span=30 * DAY, meters=[meter(70, 68)])[-1]
            self.assertEqual((pending["count"], pending["average"], pending["tempAverage"]), (2, 40, 65))
            self.assertEqual(self.report(store, 3, span=30 * DAY)[-1], pending)
            read.assert_not_called()
            # A newly published minute belongs to the same six-hour interval.
            current = self.report(store, 60, span=30 * DAY, meters=[meter(40)])[-1]
            self.assertEqual((current["count"], current["average"]), (3, 40))
            self.assertTrue(read.called)
        self.assertEqual(self.report(store, 61, span=30 * DAY, key="memory")[-1]["count"], 0)
        self.assertEqual(self.report(store, 62, span=30 * DAY)[-1], current)
        self.assertFalse(any(r["count"] for r in self.report(store, 63, span=30 * DAY, clear=True)))

    def test_open_chart_sees_second_writer_and_external_clear_in_same_minute(self):
        panel, window = self.store(), self.store()
        self.report(panel, meters=[meter(20)], recording=True)
        window.sample([meter(90)], 1, WALL + 1)
        self.assertEqual(self.report(panel, 2)[-1]["average"], 55)
        self.report(panel, 3, meters=[meter(40)])
        self.assertTrue(window.sample([], 4, WALL + 4, clear=True)["cleared"])
        self.assertEqual(self.report(panel, 5)[-1]["count"], 0)

    def test_interleaved_windows_merge_each_measured_second_once(self):
        panel, window = self.store(), self.store()
        self.report(panel, meters=[meter(20)], recording=True)
        self.report(panel, 1, meters=[meter(30, 60)])
        window.sample([meter(30)], 1.3, WALL + 1.3)
        window.sample([meter(50, 70)], 2, WALL + 2)
        window.close()
        visible = self.report(panel, 3)[-1]
        self.assertEqual((visible["count"], visible["tempCount"]), (3, 2))
        self.assertAlmostEqual(visible["average"], 100 / 3)
        self.assertEqual(visible["tempAverage"], 65)
        panel.close()
        self.assertEqual(self.report(self.store(), 4)[-1], visible)

    def test_changes_keep_recorded_readings_but_drop_unsaved_stale_windows(self):
        panel, window = self.store(), self.store()
        panel.sample([meter(5)], 1, WALL, recording=True)
        panel.sample([meter(95)], 2, WALL + 2)
        window.sample([meter(15)], 3, WALL + 3)
        window.sample([meter(25)], 4, WALL + 4)
        stopped = window.sample([meter(100)], 5, WALL + 5, recording=False)
        self.assertFalse(stopped["recording"])
        self.assertFalse(panel.enabled())
        self.assertEqual(self.report(window, 60, meters=[meter(80)])[-2]["peak"], 25)
        started = window.sample([meter(30)], 120, WALL + 120, recording=True)
        self.assertNotEqual(stopped["revision"], started["revision"])
        panel.close()
        rows = self.report(window, 121)
        self.assertEqual([r["peak"] for r in rows[-3:]], [25, None, 30])

    def test_clear_revokes_pending_writes_even_after_immediate_reenable(self):
        previous, other = self.store(), self.store()
        previous.sample([meter(70, 65)], 0, WALL, recording=True)
        previous.sample([meter(95, 80)], 5, WALL + 5)
        cleared = other.sample([meter(100)], 10, WALL + 10, clear=True, recording=True)
        self.assertTrue(cleared["cleared"])
        self.assertFalse(cleared["recording"])
        self.assertFalse(previous.enabled())
        self.assertTrue(all(r["count"] == 0 for r in self.report(other, 10)))
        other.sample([meter(7)], 11, WALL + 11, recording=True)
        previous.close()
        row = self.report(other, 12)[-1]
        self.assertEqual((row["count"], row["peak"], row["tempCount"]), (1, 7, 0))

    def test_expected_revision_checks_stale_actions_inside_the_transaction(self):
        panel, window = self.store(), self.store()
        missing = panel.sample([], 0, WALL, recording=True, expected_revision="gone")
        self.assertTrue(missing["conflict"])
        self.assertFalse(self.path.exists())
        first = panel.sample([meter(5)], 1, WALL + 1, recording=True, expected_revision="")
        self.assertTrue(first["recording"])
        stopped = window.sample([], 2, WALL + 2, recording=False, expected_revision=first["revision"])
        self.assertFalse(stopped["recording"])
        refused = panel.sample([meter(100)], 3, WALL + 3, recording=True, expected_revision=first["revision"])
        self.assertTrue(refused["conflict"])
        self.assertFalse(refused["recording"])
        self.assertEqual(refused["revision"], stopped["revision"])
        current = window.sample([meter(30)], 5, WALL + 5, recording=True, expected_revision=stopped["revision"])
        result = panel.sample([meter(99)], 6, WALL + 6, clear=True, expected_revision=first["revision"])
        self.assertTrue(result["conflict"])
        self.assertTrue(result["recording"])
        self.assertFalse(result["cleared"])
        self.assertEqual(result["revision"], current["revision"])
        self.assertEqual(self.report(panel, 7)[-1]["count"], 2)
        done = panel.sample([], 8, WALL + 8, clear=True, expected_revision=current["revision"])
        self.assertTrue(done["cleared"])
        self.assertFalse(done["conflict"])

    def test_reading_already_in_flight_when_consent_changes_is_ignored(self):
        panel, other = self.store(), self.store()
        panel.sample([meter(62)], 0, WALL, recording=True)
        other.sample([], 2, WALL + 2, clear=True)
        other.sample([], 3, WALL + 3, recording=True)
        panel.sample([meter(96)], 1, WALL + 1)
        panel.sample([meter(4)], 4, WALL + 4)
        row = self.report(other, 5)[-1]
        self.assertEqual((row["count"], row["peak"]), (1, 4))

    def test_resume_keeps_last_partial_minute_and_does_not_fill_sleep(self):
        store = self.store()
        store.sample([meter(20)], 0, WALL, recording=True)
        store.sample([meter(52)], 5, WALL + 5)
        store.sample([meter(30)], 7, WALL + 600)
        rows = self.report(store, 601)
        self.assertEqual((rows[-11]["count"], rows[-11]["peak"]), (2, 52))
        self.assertTrue(all(not r["count"] for r in rows[-10:-1]))
        self.assertEqual(rows[-1]["peak"], 30)

    def test_no_write_per_tick_or_graph_request(self):
        store = self.store()
        store.sample([meter(5)], 0, WALL, recording=True)
        with closing(sqlite3.connect(self.path)) as db:
            def version():
                return db.execute("PRAGMA data_version").fetchone()[0]
            initial = version()
            for i in range(1, 60):
                result = store.sample([meter(i)], i, WALL + i)
                self.assertIsNone(result["history"])
            self.assertEqual(self.report(store, 59)[-1]["count"], 60)
            self.assertEqual(version(), initial)
            store.sample([meter(9)], 60, WALL + 60)
            self.assertNotEqual(version(), initial)

    def test_expire_older_than_retention_on_the_next_write(self):
        store, dormant = self.store(), self.store()
        store.sample([meter(88)], 1, WALL, recording=True)
        dormant.sample([meter(12)], 2, WALL + 2)
        dormant.sample([meter(42)], 3, WALL + 3)
        store.sample([meter(44)], 2, WALL + max(RANGES) + 60)
        dormant.close()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT peak FROM readings").fetchall(), [(44,)])

    def test_failure_during_initialization_or_publication_can_be_retried(self):
        store = self.store()
        with patch("engine.trends.os.link", side_effect=OSError):
            self.assertFalse(store.sample([], 0, WALL, recording=True)["available"])
        self.assertFalse(self.path.exists())
        self.assertTrue(store.sample([meter(10)], 1, WALL, recording=True)["recording"])
        store.sample([meter(20)], 2, WALL + 2)
        with patch("engine.trends._publish", side_effect=OSError):
            self.assertFalse(store.sample([meter(30)], 60, WALL + 60)["available"])
        rows = self.report(store, 61, meters=[meter(40)])
        self.assertEqual([row["average"] for row in rows[-2:]], [15, 35])

    def test_replaced_database_cannot_be_overwritten_by_old_helper(self):
        old, new = self.store(), self.store()
        old.sample([meter(8)], 0, WALL, recording=True)
        old.sample([meter(89)], 1, WALL + 1)
        self.path.rename(self.path.with_name("previous"))
        new.sample([meter(12)], 3, WALL + 3, recording=True)
        old.close()
        self.assertEqual(self.report(new, 4)[-1]["peak"], 12)

    def test_contention_reports_unavailable_and_can_recover(self):
        store = self.store()
        store.sample([meter(7)], 0, WALL, recording=True)
        with closing(sqlite3.connect(self.path)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            failed = store.sample([meter(9)], 1, WALL + 1, clear=True)
            self.assertFalse(failed["available"])
            self.assertFalse(failed["cleared"])
            self.assertIsNone(failed["recording"])
            lock.rollback()
        self.assertTrue(store.enabled())
        self.assertEqual(self.report(store, 2)[-1]["count"], 1)

    def blocked_change(self, store, revision, **change):
        # A shared reader lets the writer stage changes but blocks COMMIT.
        # Create the empty, disabled database first for the first-enable case.
        with store._store(create=True) as db, closing(sqlite3.connect(self.path)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM settings").fetchall()
            statements = []
            db.set_trace_callback(statements.append)
            try:
                result = store.sample([meter(99, 80)], 2, WALL + 2, key="cpu", span=HOUR,
                                      expected_revision=revision, **change)
            finally:
                db.set_trace_callback(None)
            self.assertIn("COMMIT", statements)
            self.assertFalse(result["available"])
            self.assertFalse(result["cleared"])
            self.assertIsNone(result["recording"])

    def test_blocked_first_enable_never_saves_unapproved_readings(self):
        store = self.store()
        self.blocked_change(store, "", recording=True)
        self.assertFalse(store.enabled())
        self.assertEqual(self.report(store, 3, meters=[meter(77)])[-1]["count"], 0)
        self.assertTrue(store.sample([meter(8)], 4, WALL + 4, recording=True, expected_revision="")["recording"])
        store.close()
        row = self.report(self.store(), 5)[-1]
        self.assertEqual((row["count"], row["peak"], row["tempCount"]), (1, 8, 0))

    def test_blocked_clear_or_disable_keeps_prior_pending_readings_until_retry(self):
        for change in (dict(clear=True), dict(recording=False)):
            with self.subTest(change=change):
                self.path = self.path.with_name("clear.sqlite3" if "clear" in change else "disable.sqlite3")
                store = self.store()
                revision = store.sample([meter(10)], 0, WALL, recording=True)["revision"]
                store.sample([meter(90, 66)], 1, WALL + 1)
                self.blocked_change(store, revision, **change)
                self.assertTrue(store.enabled())
                row = self.report(store, 3)[-1]
                self.assertEqual((row["count"], row["peak"], row["tempPeak"]), (2, 90, 66))
                result = store.sample([], 4, WALL + 4, expected_revision=revision, **change)
                self.assertIs(result["recording"], False)
                self.assertEqual(result["cleared"], "clear" in change)
                store.close()
                saved = self.report(self.store(), 5)[-1]
                if "clear" in change:
                    self.assertEqual((saved["count"], saved["tempCount"]), (0, 0))
                else:
                    self.assertEqual(saved, row)

    def test_external_clear_revokes_pending_after_a_blocked_change(self):
        panel, window = self.store(), self.store()
        revision = panel.sample([meter(10)], 0, WALL, recording=True)["revision"]
        panel.sample([meter(90)], 1, WALL + 1)
        self.blocked_change(panel, revision, recording=False)
        self.assertTrue(window.sample([], 3, WALL + 3, clear=True)["cleared"])
        window.sample([meter(12)], 4, WALL + 4, recording=True)
        retry = panel.sample([], 5, WALL + 5, expected_revision=revision, recording=False)
        self.assertTrue(retry["conflict"])
        self.assertTrue(retry["recording"])
        panel.close()
        row = self.report(window, 6)[-1]
        self.assertEqual((row["count"], row["peak"]), (1, 12))

    def test_bad_or_future_state_is_not_overwritten(self):
        self.path.parent.mkdir(mode=0o700)
        self.path.write_bytes(b"unknown")
        self.path.chmod(0o600)
        with closing(self.store()) as store:
            self.assertFalse(store.sample([meter(5)], 1, WALL, recording=True)["available"])
        self.assertEqual(self.path.read_bytes(), b"unknown")
        self.path.unlink()
        with closing(self.store()) as store:
            store.sample([meter(6)], 2, WALL, recording=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE settings SET version=99")
        saved = self.path.read_bytes()
        self.assertFalse(self.store().sample([], 3, WALL, clear=True)["available"])
        self.assertEqual(self.path.read_bytes(), saved)

    def test_invalid_saved_measurements_do_not_break_the_protocol(self):
        store = self.store()
        store.sample([meter(28)], 0, WALL, recording=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE readings SET peak=?", (float("inf"),))
        report = store.sample([], 1, WALL + 1, key="cpu", span=HOUR)
        self.assertFalse(report["available"])
        self.assertIsNone(report["history"])
        json.dumps(report, allow_nan=False)

    def test_unsafe_paths_are_never_followed(self):
        self.path.parent.mkdir(mode=0o700)
        other = self.path.with_name("other")
        other.write_bytes(b"untouched")
        other.chmod(0o600)
        for link in (self.path.symlink_to, self.path.hardlink_to):
            link(other)
            self.assertFalse(self.store().sample([], 1, WALL, recording=True)["available"])
            self.path.unlink()
        journal = Path(str(self.path) + "-journal")
        journal.symlink_to(other)
        self.assertFalse(self.store().sample([], 1, WALL, recording=True)["available"])
        self.assertFalse(self.path.exists())
        journal.unlink()
        self.assertEqual(other.read_bytes(), b"untouched")
        self.path.parent.chmod(0o755)
        self.assertFalse(self.store().sample([], 1, WALL, recording=True)["available"])
        self.assertFalse(self.path.exists())
        self.assertFalse(Trends("relative/path").sample([], 1, WALL, recording=True)["available"])
