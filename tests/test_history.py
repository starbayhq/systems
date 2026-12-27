import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.history import History
from engine.traffic import Traffic


# Naive timestamps deliberately follow the machine's local calendar.
NOON = datetime(2025, 1, 30, 12).timestamp()


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "history.json"

    def history(self, boot="boot-a"):
        return closing(History(path=self.path, boot=boot))

    def legacy(self, **changes):
        # The old writer marked both dates but saved no cause or amount.
        data = dict(version=1, started=NOON, boot="boot-a", last=10, links={"a": [6000, 3000]},
                    total=[4132, 2067], days={"2025-01-30": [15, 7], "2025-01-31": [21, 12]},
                    months={"2025-01": [4132, 2067]}, day="2025-01-31", partial=True,
                    gaps={"2025-01-30": True, "2025-01-31": True})
        data.update(changes)
        self.path.write_text(json.dumps(data))
        self.path.chmod(0o600)
        return data

    def test_first_reading_and_reopen(self):
        with self.history() as history:
            first = history.sample({"a": (9000, 7000)}, 100, NOON)
            self.assertEqual(first["started"], NOON)
            for key in ("today", "month", "total"):
                self.assertEqual(first[key], [0, 0])
            history.sample({"a": (9010, 7020)}, 101, NOON + 1)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.history() as history:
            result = history.sample({"a": (9050, 7023)}, 104, NOON + 4)
            self.assertEqual(result["started"], NOON)
            self.assertEqual(result["total"], [50, 23])
            self.assertIsInstance(result["partial"], bool)

    def test_known_day_skips_calendar_work_until_local_midnight(self):
        midnight = datetime(2025, 1, 31).timestamp()
        with self.history() as history:
            first = history.sample({"a": (100, 200)}, 1, midnight - 2)
            self.assertEqual(first["day"], "2025-01-30")
            with patch("engine.history.sorted", side_effect=AssertionError, create=True):
                current = history.sample({"a": (107, 211)}, 2, midnight - 1, known_day=first["day"])
            self.assertNotIn("days", current)
            self.assertNotIn("months", current)
            self.assertEqual(current["day"], first["day"])
            for key in ("today", "month", "total"):
                self.assertEqual(current[key], [7, 11])
                self.assertEqual(first[key], [0, 0])
            new = history.sample({"a": (107, 211)}, 3, midnight, known_day=current["day"])
            self.assertEqual(new["day"], "2025-01-31")
            self.assertEqual(new["today"], [0, 0])
            self.assertEqual(new["days"], [dict(date="2025-01-31", download=0, upload=0),
                                           dict(date="2025-01-30", download=7, upload=11)])
            self.assertEqual(new["months"], [dict(date="2025-01", download=7, upload=11)])

    def test_known_day_distinguishes_missing_readings_from_first_valid_baseline(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as history:
            history.sample({"a": (1, 2)}, 1, midnight - 2)
            jan = history.sample({"a": (4, 7)}, 2, midnight - 1)
            morning = history.sample({}, 3, midnight, known_day=jan["day"])
            self.assertEqual(morning["day"], "2025-02-01")
            self.assertEqual(morning["days"], [dict(jan["days"][0], partial=True, gap=True)])
            self.assertEqual(morning["months"], [dict(jan["months"][0], partial=True, gap=True)])
            gap = history.sample({}, 4, midnight + 1, known_day=morning["day"])
            first = history.sample({"a": (1000, 2000)}, 5, midnight + 2, known_day=morning["day"])
            for sample in (gap, first):
                self.assertEqual(sample["day"], "2025-02-01")
                self.assertEqual(sample["total"], [3, 5])
            for key, rows in (("today", "days"), ("month", "months")):
                self.assertNotIn(rows, gap)
                self.assertIsNone(gap[key])
                self.assertEqual(first[key], [0, 0])
                # The panel updates existing rows by date. It cannot insert a
                # new day or month from a compact reply after a reconnect.
                self.assertEqual(first[rows][0]["date"], "2025-02-01" if rows == "days" else "2025-02")
            again = history.sample({"a": (1001, 2001)}, 5.5, midnight + 2.5, known_day=morning["day"])
            self.assertNotIn("days", again)
            full = history.sample({"a": (1002, 2001)}, 6, midnight + 3)
            self.assertEqual(full["days"][0], dict(date="2025-02-01", download=2, upload=1, partial=True, gap=True))
            self.assertEqual(full["months"][0], dict(date="2025-02", download=2, upload=1, partial=True, gap=True))

    def test_local_days_and_months(self):
        jan31 = datetime(2025, 1, 31).timestamp()
        feb1 = datetime(2025, 2, 1).timestamp()
        with self.history() as history:
            def sample(wall, rx, tx):
                return history.sample({"a": (rx, tx)}, 100 + wall - NOON, wall)

            sample(NOON, 10, 20)
            sample(jan31 - 1, 20, 22)
            next_day = sample(jan31, 20, 22)
            self.assertEqual(next_day["today"], [0, 0])
            self.assertEqual(next_day["month"], [10, 2])
            sample(feb1 - 1, 27, 25)
            next_month = sample(feb1, 27, 25)
            self.assertEqual(next_month["month"], [0, 0])
            result = sample(feb1 + 1, 36, 30)
            self.assertEqual(result["today"], [9, 5])
            self.assertEqual(result["month"], [9, 5])
            self.assertEqual(result["total"], [26, 10])
            self.assertIn(dict(date="2025-01-31", download=7, upload=3), result["days"])
            self.assertIn(dict(date="2025-01", download=17, upload=5), result["months"])

    def test_same_month_midnight_transfer_goes_to_month_but_neither_day(self):
        midnight = datetime(2025, 1, 31).timestamp()
        with self.history() as history:
            history.sample({"a": (100, 200)}, 99, midnight - 1)
            result = history.sample({"a": (107, 202)}, 101, midnight + 1)
            self.assertTrue(result["partial"])
            self.assertTrue(result["partialToday"])
            self.assertFalse(result["partialMonth"])
            self.assertFalse(result["partialTotal"])
            self.assertEqual(result["unassignedToday"], [7, 2])
            self.assertNotIn("unassignedMonth", result)
            self.assertFalse(any(result.get(f"gap{period}") for period in ("Today", "Month", "Total")))
            self.assertNotIn("partial", result["months"][0])
            self.assertEqual(result["total"], [7, 2])
            self.assertEqual(result["month"], [7, 2])
            self.assertEqual(result["today"], [0, 0])
            for row in result["days"]:
                self.assertTrue(row["partial"])
                self.assertEqual(row["unassigned"], [7, 2])
                self.assertNotIn("gap", row)
                self.assertEqual((row["download"], row["upload"]), (0, 0))

    def test_cross_month_transfer_goes_only_to_lifetime(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as history:
            history.sample({"a": (100, 200)}, 99, midnight - 1)
            result = history.sample({"a": (107, 202)}, 101, midnight + 1)
            self.assertTrue(result["partial"])
            self.assertTrue(result["partialToday"])
            self.assertTrue(result["partialMonth"])
            self.assertFalse(result["partialTotal"])
            self.assertEqual(result["unassignedToday"], [7, 2])
            self.assertEqual(result["unassignedMonth"], [7, 2])
            self.assertFalse(any(result.get(f"gap{period}") for period in ("Today", "Month", "Total")))
            self.assertEqual(result["total"], [7, 2])
            self.assertEqual(result["today"], [0, 0])
            self.assertEqual(result["month"], [0, 0])
            for row in result["days"] + result["months"]:
                self.assertTrue(row["partial"])
                self.assertEqual(row["unassigned"], [7, 2])
                self.assertNotIn("gap", row)
                self.assertEqual((row["download"], row["upload"]), (0, 0))
        with self.history() as history, patch("engine.history.sorted", side_effect=AssertionError, create=True):
            compact = history.sample({"a": (110, 210)}, 102, midnight + 2, known_day=result["day"])
            self.assertNotIn("days", compact)
            self.assertNotIn("months", compact)
            self.assertEqual(compact["unassignedToday"], [7, 2])
            self.assertEqual(compact["unassignedMonth"], [7, 2])
            self.assertEqual(compact["total"], [10, 10])

    def test_each_period_tracks_its_own_boundaries_even_with_a_counter_reset(self):
        jan31 = datetime(2025, 1, 31).timestamp()
        feb1 = datetime(2025, 2, 1).timestamp()
        with self.history() as history:
            history.sample({"a": (100, 200)}, 1, NOON)
            first = history.sample({"a": (110, 205)}, 2, jan31)
            # Download resets on the second boundary. The measured upload
            # remains in the total even though other bytes may be missing.
            result = history.sample({"a": (1, 212)}, 3, feb1)
            self.assertEqual(first["unassignedToday"], [10, 5])
            self.assertEqual(first["days"][0]["unassigned"], [10, 5])
            self.assertEqual(result["total"], [10, 12])
            self.assertEqual(result["unassignedToday"], [0, 7])
            self.assertEqual(result["unassignedMonth"], [0, 7])
            self.assertEqual([row["unassigned"] for row in result["days"]], [[0, 7], [10, 12], [10, 5]])
            self.assertEqual([row["unassigned"] for row in result["months"]], [[0, 7], [0, 7]])
            self.assertEqual([row["download"] for row in result["months"]], [0, 10])
            self.assertNotIn("gap", result["days"][-1])
            for row in result["days"][:2] + result["months"]:
                self.assertTrue(row["gap"])
        with self.history() as history:
            restored = history.sample({"a": (1, 212)}, 4, feb1 + 1)
            self.assertEqual(restored, result)
            for key in ("gapToday", "gapMonth", "gapTotal"):
                self.assertTrue(restored[key])

    def test_recording_off_marks_missing_readings_separately_from_the_previous_boundary(self):
        jan31 = datetime(2025, 1, 31).timestamp()
        with self.history() as history:
            history.sample({"a": (10, 20)}, 1, NOON)
            before = history.sample({"a": (17, 23)}, 2, jan31)
            stopped = history.sample({}, 3, jan31 + 1, recording=False)
            self.assertEqual(stopped, before)
            resumed = history.sample({"a": (100, 200)}, 4, jan31 + 2, recording=True)
            self.assertEqual(resumed["total"], [7, 3])
            self.assertEqual(resumed["unassignedToday"], [7, 3])
            self.assertNotIn("unassignedMonth", resumed)
            for key in ("gapToday", "gapMonth", "gapTotal"):
                self.assertTrue(resumed[key])
            self.assertTrue(resumed["days"][0]["gap"])
            self.assertNotIn("gap", resumed["days"][1])

    def test_reboot_marks_only_the_affected_periods_and_total(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 11, NOON)
            history.sample({"a": (107, 202)}, 12, NOON + 1)
        with self.history("boot-b") as history:
            reboot = history.sample({"a": (900, 500)}, 5, NOON + 2, known_day="2025-01-30")
            self.assertNotIn("days", reboot)
            self.assertTrue(reboot["partialToday"])
            self.assertTrue(reboot["partialMonth"])
            self.assertTrue(reboot["partialTotal"])
            for key in ("gapToday", "gapMonth", "gapTotal"):
                self.assertTrue(reboot[key])
            self.assertNotIn("unassignedToday", reboot)
            next_day = history.sample({"a": (900, 500)}, 6, datetime(2025, 1, 31).timestamp())
            self.assertFalse(next_day["partialToday"])
            self.assertNotIn("gapToday", next_day)
            self.assertTrue(next_day["partialMonth"])
        with self.history("boot-b") as history:
            fresh = history.sample({"a": (900, 500)}, 7, datetime(2025, 2, 1).timestamp())
            self.assertFalse(fresh["partialToday"])
            self.assertFalse(fresh["partialMonth"])
            self.assertTrue(fresh["partialTotal"])
            self.assertTrue(fresh["gapTotal"])
            self.assertNotIn("gapMonth", fresh)
            self.assertEqual(fresh["total"], [7, 2])
            self.assertEqual([r["date"] for r in fresh["days"] if r.get("partial")], ["2025-01-30"])
            self.assertEqual([r["date"] for r in fresh["months"] if r.get("partial")], ["2025-01"])

    def test_legacy_checkpoint_keeps_cumulative_caveat_without_guessing_dates(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 100, NOON)
            history.sample({"a": (120, 230)}, 101, NOON + 1)
        old = json.loads(self.path.read_bytes())
        old.pop("gaps")
        old.pop("details")
        old.pop("detailsAt")
        old["partial"] = True
        self.path.write_text(json.dumps(old))
        with self.history() as history:
            fresh = history.sample({"a": (125, 235)}, 102, NOON + 2)
            self.assertEqual(fresh["total"], [25, 35])
            self.assertEqual(fresh["started"], NOON)
            self.assertTrue(fresh["partialTotal"])
            self.assertFalse(fresh["partialToday"])
            self.assertFalse(fresh["partialMonth"])
            self.assertNotIn("gapTotal", fresh)

    def test_legacy_single_midnight_reconciles_without_moving_any_bytes(self):
        old = self.legacy()
        morning = datetime(2025, 1, 31, 8).timestamp()
        with self.history() as history:
            result = history.sample(old["links"], 11, morning)
            self.assertEqual(result["unassignedToday"], [4096, 2048])
            self.assertFalse(result["partialMonth"])
            self.assertFalse(result["partialTotal"])
            self.assertNotIn("gapToday", result)
            self.assertNotIn("unassignedMonth", result)
            for row in result["days"]:
                self.assertTrue(row["partial"])
                self.assertEqual(row["unassigned"], [4096, 2048])
                self.assertNotIn("gap", row)
        saved = json.loads(self.path.read_bytes())
        for key in ("version", "started", "days", "months", "total", "gaps", "links"):
            self.assertEqual(saved[key], old[key])
        with self.history() as history:
            later = history.sample({"a": (6010, 3005)}, 12, morning + 1, known_day=old["day"])
            self.assertEqual(later["today"], [31, 17])
            self.assertEqual(later["month"], [4142, 2072])
            self.assertEqual(later["total"], later["month"])
            self.assertEqual(later["unassignedToday"], [4096, 2048])
            self.assertNotIn("days", later)

    def test_legacy_cross_month_can_be_explained_while_stopped_without_rewriting(self):
        with self.history() as history:
            history.sample({}, 1, NOON, recording=False)
            old = self.legacy(started=datetime(2025, 1, 31, 12).timestamp(), day="2025-02-01",
                              days={"2025-01-31": [15, 7], "2025-02-01": [21, 12]},
                              months={"2025-01": [15, 7], "2025-02": [21, 12]},
                              gaps=dict.fromkeys(("2025-01-31", "2025-02-01", "2025-01", "2025-02"), True))
            before = self.path.read_bytes()
            result = history.sample(None, 11, datetime(2025, 2, 1, 8).timestamp())
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(result["total"], old["total"])
            self.assertEqual(result["unassignedMonth"], [4096, 2048])
            self.assertEqual(result["unassignedToday"], [4096, 2048])
            for row in result["months"] + result["days"]:
                self.assertEqual(row["unassigned"], [4096, 2048])
            # Older versions could start after a recording break with both
            # the initial day and month marked, without marking the total.
            old["generation"] = "a" * 24
            self.path.write_text(json.dumps(old))
            uncertain = history.sample(None, 12, datetime(2025, 2, 1, 8).timestamp())
            self.assertTrue(uncertain["partialMonth"])
            self.assertNotIn("unassignedMonth", uncertain)
            self.assertNotIn("unassignedToday", uncertain)

    def test_legacy_ambiguous_or_incomplete_counts_stay_partial_without_a_guess(self):
        morning = datetime(2025, 1, 31, 8).timestamp()
        cases = [
            dict(started=datetime(2025, 1, 29).timestamp()),  # Earlier rows expired.
            dict(total=[4132, 2068]),                        # Total and month disagree.
            dict(months={"2025-01": [4133, 2067]}),
            dict(days={"2025-01-30": [4112, 7], "2025-01-31": [21, 12]}),
            dict(days={"2025-01-30": [4111, 2055], "2025-01-31": [21, 12]}),
            dict(gaps={"total": True, "2025-01-30": True, "2025-01-31": True}),
            dict(gaps={"2025-01-31": True}),
            dict(gaps={"2025-01": True, "2025-01-30": True, "2025-01-31": True}),
            dict(started=datetime(2025, 1, 29).timestamp(),
                 days={"2025-01-29": [3, 3], "2025-01-30": [12, 4], "2025-01-31": [21, 12]},
                 gaps={"2025-01-29": True, "2025-01-30": True, "2025-01-31": True}),
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.history() as history:
                old = self.legacy(**changes)
                result = history.sample(old["links"], 11, morning)
                self.assertEqual(result["total"], old["total"])
                self.assertTrue(result["partialToday"])
                self.assertNotIn("unassignedToday", result)
                self.assertNotIn("gapToday", result)
                for row in result["days"] + result["months"]:
                    self.assertNotIn("unassigned", row)
                # The next known transfer cannot explain the older caveat.
                later = history.sample({"a": (6002, 3004)}, 12, datetime(2025, 2, 1).timestamp())
                self.assertEqual(later["unassignedToday"], [2, 4])
                self.assertTrue(later["days"][1]["partial"])
                self.assertNotIn("unassigned", later["days"][1])

    def test_second_bar_cannot_overwrite_a_reset_or_pending_bytes(self):
        with self.history() as timer:
            with self.history() as panel:
                panel.sample({"a": (100, 200)}, 100, NOON)
                first = self.path.read_bytes()
                panel.sample({"a": (180, 220)}, 101, NOON + 1)
                self.assertEqual(self.path.read_bytes(), first)
                panel.sample({"a": (5, 2)}, 102, NOON + 2)
                checkpoint = self.path.read_bytes()
                self.assertEqual(json.loads(checkpoint)["total"], [80, 20])
                self.assertEqual(json.loads(checkpoint)["links"], {"a": [5, 2]})
                result = panel.sample({"a": (15, 7)}, 104, NOON + 4)
                self.assertEqual(result["total"], [90, 25])
                self.assertIsNone(timer.sample({"a": (17, 8)}, 104.5, NOON + 4.5))
                self.assertEqual(self.path.read_bytes(), checkpoint)
            # Once the panel closes, the timer can retry and load its final checkpoint.
            result = timer.sample({"a": (18, 8)}, 105, NOON + 5)
            self.assertEqual(result["total"], [93, 26])
        with self.history() as restored:
            result = restored.sample({"a": (18, 8)}, 106, NOON + 6)
            self.assertEqual(result["today"], [93, 26])
            self.assertEqual(result["month"], [93, 26])
            self.assertEqual(result["total"], [93, 26])
            self.assertTrue(result["partial"])

    def test_no_initial_reading_does_not_claim_a_checkpoint(self):
        with self.history() as empty, self.history() as other:
            self.assertIsNone(empty.sample({}, 1, NOON))
            self.assertFalse(self.path.exists())
            self.assertEqual(other.sample({"a": (10, 20)}, 2, NOON + 1)["total"], [0, 0])

    def test_second_window_follows_without_saving_or_changing_preferences(self):
        with closing(History(self.path, "boot-a", follow=True)) as reader:
            with self.history() as owner:
                owner.sample({"a": (100, 200)}, 1, NOON)
                saved = self.path.read_bytes()
                with patch("engine.history._save", side_effect=AssertionError):
                    result = reader.sample({"a": (120, 230)}, 2, NOON + 1, recording=False)
                    self.assertTrue(reader.read_only)
                    self.assertTrue(reader.recording)
                    self.assertEqual(result["total"], [20, 30])
                    self.assertEqual(result["days"][0]["download"], 20)
                    again = reader.sample({"a": (120, 230)}, 3, NOON + 2, known_day=result["day"])
                    self.assertEqual(again["total"], [20, 30])
                    self.assertNotIn("days", again)
                self.assertEqual(self.path.read_bytes(), saved)
                self.assertFalse(self.path.with_name("network-recording").exists())
                owner.sample({"a": (135, 250)}, 4, NOON + 3)
                owner.sample({"a": (1, 4)}, 5, NOON + 4)
                self.assertEqual(reader.sample({"a": (9, 6)}, 6, NOON + 5)["total"], [43, 52])
                owner.sample({"a": (10, 9)}, 7, NOON + 6)
            result = reader.sample({"a": (11, 10)}, 8, NOON + 7)
            self.assertFalse(reader.read_only)
            self.assertEqual(result["total"], [45, 56])
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [45, 56])

    def test_second_window_honours_stop_and_resume_even_if_first_resume_write_failed(self):
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (10, 100)}, 1, NOON)
            owner.sample({"a": (14, 106)}, 2, NOON + 1)
            saved = owner.sample({"a": (15, 109)}, 3, NOON + 2, recording=False)
            self.assertEqual(reader.sample({"a": (100, 200)}, 4, NOON + 3), saved)
            self.assertFalse(reader.recording)
            with patch("engine.history._save", side_effect=OSError):
                self.assertIsNone(owner.sample({"a": (800, 900)}, 5, NOON + 4, recording=True))
                self.assertEqual(reader.sample({"a": (810, 910)}, 6, NOON + 5)["total"], [4, 6])
                self.assertTrue(reader.read_only)
            owner.sample({"a": (820, 950)}, 7, NOON + 6)
            self.assertEqual(reader.sample({"a": (830, 960)}, 8, NOON + 7)["total"], [34, 66])

    def test_handoff_keeps_an_observed_reconnect_after_a_paused_writer(self):
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 100)}, 1, NOON)
            saved = self.path.read_bytes()
            reader.sample({"a": (130, 105)}, 2, NOON + 1)
            reader.sample({}, 3, NOON + 2)
            reader.sample({"a": (5000, 6000)}, 4, NOON + 3)
            reader.sample({"a": (5010, 6001)}, 5, NOON + 4)
            self.assertEqual(self.path.read_bytes(), saved)
            writer.close()
            adopted = reader.sample({"a": (5020, 6002)}, 6, NOON + 5)
            self.assertTrue(adopted["gapTotal"])
            for period in ("today", "month", "total"):
                self.assertEqual(adopted[period], [50, 7])
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [50, 7])

    def test_reader_checkpoint_keeps_disconnect_and_midnight_without_writing_or_reporting(self):
        midnight = datetime(2026, 2, 1).timestamp()
        for observed in ({}, {"a": (130, 200)}):
            path = self.path.with_name("crossing" if observed else "disconnected")
            with (self.subTest(observed=observed), closing(History(path, "boot")) as owner,
                  closing(History(path, "boot", follow=True)) as reader):
                owner.sample({"a": (100, 200)}, 1, midnight - 3)
                before = path.read_bytes()
                reader.sample({"a": (130, 200)}, 2, midnight - 1)
                with patch("engine.history._summary", side_effect=AssertionError):
                    self.assertIsNone(reader.sample(observed, 3, midnight, checkpoint=True))
                self.assertEqual(path.read_bytes(), before)
                owner.close()
                new = 130 if observed else 5000
                measured = reader.sample({"a": (new + 10, 200)}, 4, midnight + 1)
                self.assertEqual(measured["month"], [10 if observed else 0, 0])
                final = reader.sample({"a": (new + 30, 200)}, 5, midnight + 2)
                self.assertEqual(final["total"], [60 if observed else 50, 0])
                self.assertEqual(final["month"], [30 if observed else 20, 0])
                self.assertEqual(final["partialTotal"], not observed)

    def test_last_reader_adopts_a_disconnect_on_exit_even_without_another_poll(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            writer.sample({"a": (100, 100)}, 1, NOON)
            first.sample({"a": (100, 100)}, 1, wall=NOON)
            writer.sample({"a": (110, 100)}, 2, NOON + 1)
            first.sample({"a": (110, 100)}, 2)
            reader.sample({"a": (130, 100)}, 3, NOON + 2)
            second.sample({"a": (130, 100)}, 3)
            reader.sample({}, 4, NOON + 3)
            second.sample({}, 4)
            # The bar closed while the desktop was off screen. The desktop
            # retires before the next scheduled reading.
            writer.close()
            first.close()
        with self.history() as fresh, closing(Traffic(True, login)) as current:
            self.assertEqual(current.sample({"a": (5000, 100)}, 6)["download"], 30)
            result = fresh.sample({"a": (5000, 100)}, 6, NOON + 5)
            self.assertTrue(result["gapTotal"])
            self.assertEqual(result["total"], [30, 0])

    def test_transient_failure_does_not_erase_earlier_confirmed_reader_observations(self):
        for failed in ("_lock", "_load", "read_setting"):
            for final_read in (False, True):
                with self.subTest(failed=failed, final_read=final_read):
                    path = self.path.with_name(f"{failed}-{final_read}")
                    with (closing(History(path, "boot-a")) as writer,
                          closing(History(path, "boot-a", follow=True)) as reader):
                        writer.sample({"a": (100, 100)}, 1, NOON)
                        writer.sample({"a": (110, 100)}, 2, NOON + 1)
                        reader.sample({"a": (130, 100)}, 3, NOON + 2)
                        reader.sample({}, 4, NOON + 3)
                        if final_read:
                            writer.close()
                        with patch("engine.history." + failed, side_effect=OSError):
                            self.assertIsNone(reader.sample({"a": (800, 100)}, 5, NOON + 4))
                        writer.close()
                    with closing(History(path, "boot-a")) as reopened:
                        result = reopened.sample({"a": (5000, 100)}, 6, NOON + 5)
                        self.assertEqual(result["total"], [30, 0])
                        self.assertTrue(result["gapTotal"])

    def test_adapter_disappears_while_a_reader_cannot_check_the_setting(self):
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 100)}, 1, NOON)
            reader.sample({"a": (130, 100)}, 3, NOON + 2)
            with patch("engine.history.read_setting", side_effect=OSError):
                self.assertIsNone(reader.sample({}, 4, NOON + 3))
                self.assertIsNone(reader.sample({"a": (800, 100)}, 5, NOON + 4))
            writer.close()
        with self.history() as reopened:
            result = reopened.sample({"a": (5000, 100)}, 6, NOON + 5)
            self.assertEqual(result["total"], [30, 0])
            self.assertTrue(result["gapTotal"])

    def test_closing_reader_discards_prior_observations_after_a_recording_change(self):
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 100)}, 1, NOON)
            reader.sample({"a": (130, 100)}, 3, NOON + 2)
            writer.sample({}, 4, NOON + 3, recording=False)
            saved = self.path.read_bytes()
            with patch("engine.history.read_setting", side_effect=OSError):
                reader.sample({}, 5, NOON + 4)
            reader.close()
            self.assertEqual(self.path.read_bytes(), saved)

    def test_late_writer_flush_does_not_erase_a_later_disconnect(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            def update(history, traffic, stamp, count):
                totals = {"a": (count, count)} if count else {}
                wall = NOON + stamp
                session = traffic.sample(totals, stamp, wall=wall)
                return history.sample(totals, stamp, wall), session

            update(writer, first, 1, 100)
            update(writer, first, 2, 120)
            for stamp, count in enumerate((130, 0, 5000, 5010), 3):
                update(reader, second, stamp, count)
            # Both files now publish t=2. The later disconnect still matters.
            writer.close()
            first.close()
            history, session = update(reader, second, 7, 5020)
            self.assertEqual(session["download"], 50)
            self.assertEqual(history["total"], [50, 50])
            self.assertTrue(history["gapTotal"])
        self.assertEqual(json.loads(login.read_bytes())["bytes"], [50, 50])
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [50, 50])

    def test_reader_keeps_totals_across_repeated_disconnects_while_writer_is_paused(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            initial = {"a": (100, 200)}
            writer.sample(initial, 1, NOON)
            first.sample(initial, 1, wall=NOON)
            saved = self.path.read_bytes(), login.read_bytes()
            for i in range(30):
                baseline = 1000 * (i + 1)
                for t, links in enumerate(({}, {"a": (baseline, baseline)},
                                           {"a": (baseline + 5, baseline + 2)}), 3 * i + 2):
                    preview = reader.sample(links, t, NOON + t)
                    session = second.sample(links, t, wall=NOON + t)
                self.assertEqual(preview["total"], [5 * (i + 1), 2 * (i + 1)])
                self.assertEqual(session["download"], preview["total"][0])
            self.assertEqual((self.path.read_bytes(), login.read_bytes()), saved)
            writer.close()
            first.close()
            adopted = reader.sample(links, t + 1, NOON + t + 1)
            second.sample(links, t + 1, wall=NOON + t + 1)
            self.assertEqual(adopted["today"], [150, 60])
            self.assertTrue(adopted["gapTotal"])
        self.assertEqual(json.loads(login.read_bytes())["bytes"], [150, 60])
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [150, 60])

    def test_handoff_attributes_readings_after_the_first_one_in_a_new_month(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 200)}, 1, midnight - 1)
            reader.sample({"a": (130, 220)}, 2, midnight)
            reader.sample({"a": (150, 230)}, 3, midnight + 1)
            writer.close()
            result = reader.sample({"a": (160, 240)}, 4, midnight + 2)
            self.assertEqual(result["today"], [30, 20])
            self.assertEqual(result["month"], [30, 20])
            self.assertEqual(result["total"], [60, 40])
            self.assertEqual(result["unassignedMonth"], [30, 20])

    def test_reader_reloads_calendar_after_clock_moves_forward_and_back(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 100)}, 1, midnight - 12)
            first = reader.sample({"a": (110, 100)}, 2, midnight - 11)
            writer.sample({"a": (120, 100)}, 3, midnight)
            writer.sample({"a": (130, 100)}, 4, midnight + 1)
            writer.sample({"a": (140, 100)}, 5, midnight - 8)
            refreshed = reader.sample({"a": (150, 100)}, 6, midnight - 7, known_day=first["day"])
            self.assertEqual(refreshed["months"][0]["date"], "2025-02")
            self.assertEqual(refreshed["days"][0]["download"], 10)

    def test_reader_prefers_newer_writer_evidence_and_keeps_subsequent_observations(self):
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (100, 200)}, 1, NOON)
            saved = self.path.read_bytes()
            reader.sample({"a": (120, 230)}, 2, NOON + 1)
            reset = reader.sample({"a": (2, 240)}, 3, NOON + 2)
            disconnected = reader.sample({}, 4, NOON + 3)
            for result in (reset, disconnected):
                self.assertTrue(result["gapTotal"])
                for period in ("today", "month", "total"):
                    self.assertEqual(result[period], [20, 40])
            self.assertEqual(self.path.read_bytes(), saved)
            # The writer saw more bytes before the reset, and published
            # them after the reader saw the disconnect.
            owner.sample({"a": (125, 235)}, 2.5, NOON + 1.5)
            owner.sample({"a": (2, 240)}, 3, NOON + 2)
            owner.sample({}, 4, NOON + 3)
            new = reader.sample({"a": (900, 950)}, 5, NOON + 4)
            self.assertEqual(new["total"], [25, 40])
            reader.sample({"a": (980, 960)}, 6, NOON + 5)
            owner.close()
            adopted = reader.sample({"a": (985, 965)}, 7, NOON + 6)
            # The writer confirmed the disconnect. The reader then measured
            # another 85/15 from the first comparable reading after reconnect.
            self.assertEqual(adopted["total"], [110, 55])
            self.assertTrue(adopted["gapTotal"])
            self.assertFalse(reader.read_only)
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [110, 55])

    def test_recovered_reset_survives_later_publications_and_reader_exit(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            def read(history, traffic, stamp, count):
                links = {"a": (count, 100 + stamp)}
                session = traffic.sample(links, stamp, checkpoint=True)
                report = history.sample(links, stamp, NOON + stamp)
                self.assertEqual(report["total"], [session["download"], session["upload"]])
                return report

            read(writer, first, 1, 100)
            read(reader, second, 2, 150)
            read(reader, second, 3, 120)
            for stamp, count in ((4, 125), (6, 140)):
                read(writer, first, stamp, count)
                writer._flush()
                preview = read(reader, second, stamp + 1, count + 5)
                self.assertTrue(reader.read_only)
                self.assertEqual(preview["today"], [count - 65, stamp])
                self.assertTrue(preview["gapTotal"])
            writer.close()
            first.close()
            # No further sample. The last reader must commit its own tail.
        self.assertEqual(json.loads(self.path.read_bytes())["total"], [75, 6])
        self.assertEqual(json.loads(login.read_bytes())["bytes"], [75, 6])

    def test_reset_reconciliation_never_bridges_another_adapters_disconnect(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            start = {"a": (100, 0), "b": (100, 0)}
            peak = {"a": (110, 0), "b": (150, 0)}
            fresh = {"a": (145, 0), "b": (90, 0)}
            for stamp, links in enumerate((start, peak, peak, {}, fresh), 1):
                history, traffic = (reader, second) if stamp == 3 else (writer, first)
                history.sample(links, stamp, NOON + stamp)
                traffic.sample(links, stamp)
            writer.close()
            first.close()
            # b fell, but a's extra 35 arrived on a new interface.
            self.assertEqual(reader.sample(fresh, 6, NOON + 6)["total"], [60, 0])
            self.assertEqual(second.sample(fresh, 6)["download"], 60)

    def test_independent_reader_corrections_keep_their_dates_until_handoff(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            def read(view, stamp, rx):
                return view.sample({"a": (rx, 0)}, stamp, midnight + stamp - 6, checkpoint=view is writer)

            read(writer, 1, 100)
            read(reader, 2, 150)
            read(reader, 3, 120)
            read(writer, 4, 120)
            self.assertEqual(read(reader, 5, 120)["today"], [50, 0])
            read(writer, 6, 120)  # No bytes spanned the month boundary.
            read(reader, 7, 175)
            read(reader, 8, 140)
            read(writer, 9, 140)
            report = read(reader, 10, 140)
            self.assertEqual(report["total"], [105, 0])
            for field in ("days", "months"):
                self.assertEqual([r["download"] for r in report[field]], [55, 50])
                self.assertTrue(all(r["gap"] and "unassigned" not in r for r in report[field]))
            writer.close()
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved["total"], [105, 0])
        self.assertEqual(saved["days"], {"2025-01-31": [50, 0], "2025-02-01": [55, 0]})
        self.assertEqual(saved["months"], {"2025-01": [50, 0], "2025-02": [55, 0]})

    def test_reader_reset_across_month_does_not_guess_the_date(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader:
            writer.sample({"a": (100, 0)}, 1, midnight - 2)
            reader.sample({"a": (150, 0)}, 2, midnight - 1)
            reader.sample({"a": (120, 0)}, 3, midnight)
            writer.sample({"a": (120, 0)}, 4, midnight + 1)
            writer.close()
            report = reader.sample({"a": (125, 0)}, 5, midnight + 2)
            self.assertEqual(report["total"], [55, 0])
            self.assertEqual(report["month"], [5, 0])
            self.assertTrue(report["gapTotal"])
            for key in ("days", "months"):
                self.assertEqual([r["unassigned"] for r in report[key]], [[50, 0], [50, 0]])

    def test_two_readers_cannot_publish_the_same_correction_twice(self):
        login = self.path.with_name("login")
        views = [(self.enterContext(closing(History(self.path, "boot-a", follow=True))),
                  self.enterContext(closing(Traffic(True, login, follow=True)))) for _ in range(3)]

        def read(index, stamp, count, checkpoint=False):
            history, traffic = views[index]
            links = {"a": (count, 0)}
            session = traffic.sample(links, stamp, checkpoint=checkpoint)
            report = history.sample(links, stamp, NOON + stamp, checkpoint=checkpoint)
            if report:
                self.assertEqual(report["total"][0], session["download"])
                return session["download"]

        read(0, 1, 100)
        read(1, 2, 135)
        read(2, 3, 150)
        read(1, 4, 120)
        read(2, 5, 120)
        read(0, 6, 120, checkpoint=True)
        self.assertEqual(read(1, 7, 120), 35)
        self.assertEqual(read(2, 8, 120), 50)
        for current in views[0]:
            current.close()
        self.assertEqual(read(1, 9, 125), 40)
        with patch("engine.traffic._state_file", side_effect=OSError):
            views[2][1].sample({"a": (125, 0)}, 9.25)
        for current in views[1]:
            current.close()
        # The second reader can supply the missing 15, not the whole 50.
        self.assertEqual(read(2, 10, 130), 60)

    def test_faster_reader_overlapping_writer_cannot_invent_a_reset(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            # Writer captures 110 first, but its read finishes last.
            for h, t, start, end, count in ((writer, first, 1, 1, 100), (reader, second, 3, 3.001, 120),
                                          (writer, first, 2.999, 3.002, 110)):
                h.sample({"a": (count, 0)}, end, NOON + end, read_start=start)
                t.sample({"a": (count, 0)}, end, read_start=start)
            writer.close()
            first.close()
            result = reader.sample({"a": (125, 0)}, 4, NOON + 4)
            self.assertEqual(result["total"], [25, 0])
            self.assertFalse(result["partialTotal"])
            self.assertEqual(second.sample({"a": (125, 0)}, 4)["download"], 25)

    def test_later_traffic_before_a_second_reset_is_not_an_earlier_correction(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            # The reader saw the first 50. Only the writer saw the next 55.
            for stamp, count in enumerate((100, 150, 120, 120, 120, 175, 100), 1):
                h, t = (reader, second) if stamp in (2, 3, 5) else (writer, first)
                h.sample({"a": (count, 0)}, stamp, NOON + stamp, checkpoint=h is writer)
                t.sample({"a": (count, 0)}, stamp, checkpoint=t is first)
            writer.close()
            first.close()
            self.assertEqual(reader.sample({"a": (105, 0)}, 8, NOON + 8)["total"], [110, 0])
            self.assertEqual(second.sample({"a": (105, 0)}, 8)["download"], 110)

    def test_unpublished_disconnect_prevents_cross_adapter_repair(self):
        login = self.path.with_name("login")
        with (self.history() as writer, closing(History(self.path, "boot-a", follow=True)) as reader,
              closing(Traffic(True, login)) as first, closing(Traffic(True, login, follow=True)) as second):
            start = {"a": (100, 0), "b": (100, 0)}
            fresh = {"a": (5000, 0), "b": (90, 0)}
            writer.sample(start, 1, NOON)
            first.sample(start, 1)
            # The disconnect is captured first but reaches the writer after
            # the reader has compared the new devices to the old checkpoint.
            reader.sample(fresh, 3, NOON + 3)
            second.sample(fresh, 3)
            writer.sample({}, 2, NOON + 2)
            first.sample({}, 2)
            writer.sample(fresh, 4, NOON + 4)
            first.sample(fresh, 4)
            writer.close()
            first.close()
            self.assertEqual(reader.sample(fresh, 5, NOON + 5)["total"], [0, 0])
            self.assertEqual(second.sample(fresh, 5)["download"], 0)

    def test_reader_reopens_a_checkpoint_replaced_between_open_and_stat(self):
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (10, 20)}, 1, NOON)
            fstat = os.fstat

            def publish(fd):
                if stat.S_ISREG(fstat(fd).st_mode):
                    owner.sample({"a": (20, 30)}, 2, NOON + 1, checkpoint=True)
                return fstat(fd)

            with patch("engine.history.os.fstat", side_effect=publish):
                result = reader.sample({"a": (30, 40)}, 3, NOON + 2)
            self.assertTrue(reader.read_only)
            self.assertEqual(result["total"], [20, 20])
            self.assertEqual(json.loads(self.path.read_bytes())["total"], [10, 10])

    def test_reader_refreshes_previous_month_after_earlier_midnight_projection(self):
        midnight = datetime(2025, 2, 1).timestamp()
        for handoff in (False, True):
            path = self.path.with_name(f"history-{handoff}")
            with (self.subTest(handoff=handoff), closing(History(path, "boot-a")) as owner,
                  closing(History(path, "boot-a", follow=True)) as reader):
                owner.sample({"a": (100, 200)}, 1, midnight - 10)
                owner.sample({"a": (133, 266)}, 2, midnight - 1)
                # The reader crosses midnight before the writer publishes its
                # final January reading. January's figures are provisional.
                first = reader.sample({"a": (133, 266)}, 3, midnight)
                self.assertTrue(first["days"][1]["partial"])
                self.assertTrue(first["months"][1]["partial"])
                known = first["day"]
                projected = reader.sample({"a": (133, 266)}, 4, midnight + 1, known_day=known)
                self.assertNotIn("days", projected)
                if handoff:
                    owner.close()
                else:
                    owner.sample({"a": (133, 266)}, 5, midnight + 2)
                final = reader.sample({"a": (133, 266)}, 6, midnight + 3, known_day=known)
                self.assertEqual(reader.read_only, not handoff)
                self.assertEqual(final["days"][1], dict(date="2025-01-31", download=33, upload=66))
                self.assertEqual(final["months"][1], dict(date="2025-01", download=33, upload=66))
                again = reader.sample({"a": (144, 277)}, 7, midnight + 4, known_day=known)
                self.assertEqual(again["total"], [44, 77])
                self.assertEqual(again["today"], [11, 11])
                self.assertNotIn("days", again)

    def test_reader_refreshes_stopped_calendar_after_resume_without_adapters(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (10, 20)}, 1, midnight - 2)
            owner.sample({}, 2, midnight - 1, recording=False)
            stopped = reader.sample({}, 3, midnight)
            self.assertNotIn("gap", stopped["days"][0])
            owner.sample({}, 4, midnight + 1, recording=True)
            resumed = reader.sample({}, 5, midnight + 2, known_day=stopped["day"])
            self.assertTrue(resumed["days"][0]["gap"])
            self.assertTrue(resumed["months"][0]["gap"])
            self.assertIsNone(resumed["today"])
            owner.sample({"a": (400, 500)}, 6, midnight + 3, checkpoint=True)
            fresh = reader.sample({"a": (410, 520)}, 7, midnight + 4, known_day=stopped["day"])
            self.assertEqual(fresh["days"][0]["date"], "2025-02-01")
            self.assertEqual(fresh["months"][0]["date"], "2025-02")
            self.assertEqual(fresh["total"], [10, 20])

    def test_first_history_seed_waits_for_counters_as_new_as_the_login_handoff(self):
        path = self.path.with_name("login.json")
        with (patch("engine.traffic.time.time", return_value=NOON), self.history() as history,
              closing(Traffic(True, path)) as owner, closing(Traffic(True, path, follow=True)) as reader):
            owner.sample({"a": (100, 200)}, 1)
            reader.sample({"a": (110, 210)}, 2)
            # The login checkpoint is newer than the adapters already read by
            # the second view. Pairing them would count 15/30 bytes twice.
            owner.sample({"a": (130, 250)}, 4)
            owner.close()
            stale = {"a": (115, 220)}
            login = reader.sample(stale, 3)
            self.assertEqual(login["download"], 30)
            self.assertIsNone(history.sample(stale, 3, NOON, login))
            self.assertFalse(self.path.exists())
            current = {"a": (140, 260)}
            result = history.sample(current, 5, NOON + 1, reader.sample(current, 5))
            self.assertEqual(result["total"], [40, 60])
            self.assertEqual(result["today"], [40, 60])

    def test_reader_counts_transfers_after_its_first_midnight_reading(self):
        midnight = datetime(2025, 1, 31).timestamp()
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (10, 20)}, 1, midnight - 1)
            saved = self.path.read_bytes()
            first = reader.sample({"a": (15, 21)}, 2, midnight)
            second = reader.sample({"a": (16, 22)}, 3, midnight + 1, known_day=first["day"])
            self.assertEqual(first["days"][1]["unassigned"], [5, 1])
            self.assertEqual(second["unassignedToday"], [5, 1])
            self.assertEqual(second["today"], [1, 1])
            self.assertNotIn("days", second)
            self.assertEqual(self.path.read_bytes(), saved)
            owner.sample({"a": (15, 21)}, 2, midnight)
            final = reader.sample({"a": (16, 22)}, 4, midnight + 2, known_day=first["day"])
            self.assertEqual(final["days"][1]["unassigned"], [5, 1])
            self.assertEqual(final["today"], [1, 1])
            self.assertEqual(final["total"], [6, 2])

    def test_checkpoint_does_not_consume_a_pending_calendar_refresh(self):
        midnight = datetime(2025, 2, 1).timestamp()
        with self.history() as owner, closing(History(self.path, "boot-a", follow=True)) as reader:
            owner.sample({"a": (100, 200)}, 1, midnight - 10)
            owner.sample({"a": (130, 220)}, 2, midnight - 1)
            first = reader.sample({"a": (130, 220)}, 3, midnight)
            self.assertTrue(first["months"][1]["partial"])
            # Paused checkpoints have no visible calendar to update. Even
            # after taking ownership, leave the refresh for the next tick.
            with patch("engine.history._summary", side_effect=AssertionError):
                owner.sample({"a": (130, 220)}, 4, midnight + 1, checkpoint=True)
                reader.sample({"a": (137, 225)}, 5, midnight + 2, checkpoint=True)
                self.assertTrue(reader.read_only)
                owner.close()
                reader.sample({"a": (139, 229)}, 6, midnight + 3, checkpoint=True)
                self.assertFalse(reader.read_only)
            fresh = reader.sample({"a": (140, 230)}, 7, midnight + 4, known_day=first["day"])
            self.assertEqual(fresh["months"][1], dict(date="2025-01", download=30, upload=20))
            self.assertEqual(fresh["total"], [40, 30])
            self.assertEqual(fresh["today"], [10, 10])

    def test_missing_periods_are_not_zero_usage_or_a_bridge_to_a_new_device(self):
        jan31 = datetime(2025, 1, 31).timestamp()
        feb1 = datetime(2025, 2, 1).timestamp()
        mar1 = datetime(2025, 3, 1).timestamp()
        with self.history() as history:
            history.sample({"a": (100, 200)}, 100, NOON)
            history.sample({"a": (130, 212)}, 101, NOON + 1)
            gap = history.sample({}, 102, NOON + 2)
            self.assertEqual(gap["today"], [30, 12])
            self.assertTrue(gap["partial"])
            self.assertEqual(json.loads(self.path.read_bytes())["links"], {})
            day = history.sample({}, 103, jan31)
            self.assertIsNone(day["today"])
            self.assertEqual(day["month"], [30, 12])
        with self.history() as history:
            month = history.sample({}, 104, feb1)
            self.assertIsNone(month["today"])
            self.assertIsNone(month["month"])
            self.assertEqual(month["total"], [30, 12])
            history.sample({"a": (9000, 5500)}, 105, mar1)
            result = history.sample({"a": (9003, 5504)}, 106, mar1 + 1)
            self.assertEqual([row["date"] for row in result["days"]], ["2025-03-01", "2025-01-30"])
            self.assertEqual([row["date"] for row in result["months"]], ["2025-03", "2025-01"])
            self.assertEqual(result["today"], [3, 4])
            self.assertEqual(result["month"], [3, 4])
            self.assertEqual(result["total"], [33, 16])

    def test_failed_reset_save_retries_without_double_counting(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 100, NOON)
            original = self.path.read_bytes()
            history.sample({"a": (110, 210)}, 101, NOON + 1)
            with patch("engine.history.os.replace", side_effect=OSError):
                self.assertIsNone(history.sample({"a": (1, 215)}, 102, NOON + 2))
            self.assertEqual(self.path.read_bytes(), original)
            result = history.sample({"a": (3, 223)}, 103, NOON + 3)
            self.assertEqual(result["total"], [12, 23])
            self.assertEqual(json.loads(self.path.read_bytes())["total"], [12, 23])

    def test_same_boot_stale_and_duplicate_samples_do_not_move_baseline(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 100, NOON)
            history.sample({"a": (115, 230)}, 105, NOON + 5)
        with self.history() as history:
            for now, counts in ((102, (1, 2)), (105, (5000, 7000))):
                result = history.sample({"a": counts}, now, NOON + 6)
                self.assertEqual(result["total"], [15, 30])
            result = history.sample({"a": (120, 235)}, 107, NOON + 7)
            self.assertEqual(result["total"], [20, 35])

    def test_retention_limits_observed_periods_without_losing_lifetime_bytes(self):
        # Four distinct observations per month leave deliberate gaps in the calendar.
        dates = [datetime(2023 + i // 12, i % 12 + 1, day, 12)
                 for i in range(26) for day in (1, 8, 15, 22)]
        with self.history() as history:
            for i, stamp in enumerate(dates):
                wall = stamp.timestamp()
                now = wall - dates[0].timestamp()
                history.sample({"a": (3 * i, 2 * i)}, now, wall)
                history.sample({"a": (3 * i + 3, 2 * i + 2)}, now + 1, wall + 1)
        with self.history() as history:
            totals = [3 * len(dates), 2 * len(dates)]
            result = history.sample({"a": totals}, now + 2, wall + 2)
            self.assertEqual(result["started"], dates[0].timestamp())
            self.assertEqual(result["total"], totals)
            self.assertEqual(result["today"], [3, 2])
            self.assertEqual(result["month"], [12, 8])
            self.assertEqual([row["date"] for row in result["days"]],
                             [dt.date().isoformat() for dt in dates[-90:][::-1]])
            self.assertEqual([row["date"] for row in result["months"]],
                             [dt.strftime("%Y-%m") for dt in dates[::4][-24:][::-1]])

    def test_seed_persisted_session_only_once_and_keep_metadata_private(self):
        session = dict(started=NOON - 60, download=35, upload=5, persisted=True,
                       destination="198.51.100.42", app="SyntheticBrowser")
        with self.history() as history:
            first = history.sample({"a": (400, 500)}, 100, NOON, session)
            self.assertEqual(first["today"], [35, 5])
        with self.history() as history:
            result = history.sample({"a": (400, 500)}, 101, NOON + 1, session)
            self.assertEqual(result["total"], [35, 5])
            updated = dict(session, download=45, upload=6)
            result = history.sample({"a": (410, 501)}, 102, NOON + 2, updated)
            self.assertEqual(result["total"], [45, 6])
        for field in ("destination", "app"):
            self.assertNotIn(session[field].encode(), self.path.read_bytes())

    def test_gap_marks_expire_with_their_calendar_rows(self):
        with self.history() as history:
            for month in range(26):
                for index in range(4):
                    wall = datetime(2023 + month // 12, month % 12 + 1, 1 + index).timestamp()
                    history.sample({"a": (4 * month + index, 0)}, wall, wall)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(set(saved["gaps"]), set(saved["days"]) | set(saved["months"]))
        self.assertEqual(len(saved["gaps"]), 90 + 24)
        self.assertEqual(set(saved["details"]), set(saved["gaps"]))
        with self.history() as history:
            restored = history.sample({"a": (103, 0)}, wall + 1, wall + 1)
            self.assertEqual(restored["total"], [103, 0])
            self.assertFalse(restored["partialTotal"])

    def test_older_writer_cannot_leave_stale_boundary_amounts_after_a_gap(self):
        old = self.legacy()
        morning = datetime(2025, 1, 31, 8).timestamp()
        with self.history() as history:
            result = history.sample(old["links"], 11, morning)
            self.assertEqual(result["unassignedToday"], [4096, 2048])
        saved = json.loads(self.path.read_bytes())
        saved["last"] = 12
        saved["gaps"].update({"total": True, "2025-01": True})
        self.path.write_text(json.dumps(saved))
        with self.history() as history:
            result = history.sample(old["links"], 13, morning + 2)
            self.assertEqual(result["total"], old["total"])
            self.assertTrue(result["partialToday"])
            self.assertTrue(result["partialTotal"])
            self.assertNotIn("unassignedToday", result)

    def test_invalid_details_do_not_overwrite_the_checkpoint(self):
        old = self.legacy()
        morning = datetime(2025, 1, 31, 8).timestamp()
        with self.history() as history:
            history.sample(old["links"], 11, morning)
        saved = json.loads(self.path.read_bytes())
        with self.history() as history:
            broken = json.dumps(dict(saved, detailsAt=None))
            self.path.write_text(broken)
            self.assertIsNone(history.sample(old["links"], 12, morning + 1))
            self.assertEqual(self.path.read_text(), broken)
        for details in (None, [], {"2025-02-01": {"gap": True}}, {old["day"]: {"gap": False}},
                        {old["day"]: {"unassigned": [True, 0]}}, {old["day"]: {"unassigned": [0, 0]}},
                        {old["day"]: {"unassigned": [4132, 0]}}, {old["day"]: {"unknown": 1}}):
            with self.subTest(details=details), self.history() as history:
                broken = json.dumps(dict(saved, details=details))
                self.path.write_text(broken)
                self.assertIsNone(history.sample(old["links"], 12, morning + 1))
                self.assertEqual(self.path.read_text(), broken)

    def test_invalid_gap_marks_do_not_overwrite_the_checkpoint(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 1, NOON)
        saved = json.loads(self.path.read_bytes())
        with self.history() as history:
            for gaps in (None, [], {"total": False}, {"2025-01-31": True}):
                broken = json.dumps(dict(saved, gaps=gaps))
                self.path.write_text(broken)
                self.assertIsNone(history.sample({"a": (105, 205)}, 2, NOON + 1))
                self.assertEqual(self.path.read_text(), broken)

    def test_reset_and_reboot_do_not_add_previous_counts(self):
        with self.history() as history:
            history.sample({"a": (500, 700)}, 100, NOON)
            history.sample({"a": (520, 710)}, 101, NOON + 1)
            history.sample({"a": (2, 3)}, 102, NOON + 2)
            result = history.sample({"a": (10, 8)}, 103, NOON + 3)
            self.assertEqual(result["total"], [28, 15])
        with self.history("boot-b") as history:
            # A different boot can already have higher counters and uptime.
            result = history.sample({"a": (4000, 6000)}, 120, NOON + 200)
            self.assertEqual(result["total"], [28, 15])
            result = history.sample({"a": (4001, 6007)}, 121, NOON + 201)
            self.assertEqual(result["total"], [29, 22])

    def test_malformed_state_is_preserved(self):
        self.path.write_bytes(b'{"truncated":')
        self.path.chmod(0o600)
        with self.history() as history:
            self.assertIsNone(history.sample({"a": (100, 200)}, 100, NOON))
        self.assertEqual(self.path.read_bytes(), b'{"truncated":')

    def test_missing_period_state_releases_lock_and_recovers_after_repair(self):
        with self.history() as owner:
            owner.sample({"a": (100, 200)}, 100, NOON)
            owner.sample({"a": (106, 211)}, 101, NOON + 1)
        valid = self.path.read_bytes()
        with self.history() as retry:
            for field in ("days", "months"):
                damaged = json.loads(valid)
                damaged[field] = {}
                broken = json.dumps(damaged).encode()
                self.path.write_bytes(broken)
                self.assertIsNone(retry.sample({"a": (120, 230)}, 102, NOON + 2))
                self.assertEqual(self.path.read_bytes(), broken)
            self.path.write_bytes(valid)
            with self.history() as other:
                recovered = other.sample({"a": (125, 250)}, 103, NOON + 3)
                self.assertEqual(recovered["total"], [25, 50])
            recovered = retry.sample({"a": (127, 251)}, 104, NOON + 4)
            self.assertEqual(recovered["today"], [27, 51])

    def test_symlink_to_valid_state_is_never_followed_or_replaced(self):
        with self.history() as history:
            history.sample({"a": (100, 200)}, 100, NOON)
        target = self.path.rename(self.path.with_name("other.json"))
        original = target.read_bytes()
        self.path.symlink_to(target)
        with self.history() as history:
            self.assertIsNone(history.sample({"a": (110, 250)}, 101, NOON + 1))
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), original)
