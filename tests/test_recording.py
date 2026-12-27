"""Saved history opt-out using only private, disposable state."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.history import History
from engine.traffic import Traffic

NOON = datetime(2026, 1, 31, 12).timestamp()


class RecordingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "network-history.json"
        self.marker = root / "network-recording"
        self.session = dict(started=NOON - 10, download=77, upload=33, persisted=True)

    def history(self):
        return closing(History(self.path, boot="synthetic"))

    def test_stop_preserves_pending_readings_and_starts_no_more_writes(self):
        with self.history() as panel:
            first = panel.sample({"a": (100, 200)}, 1, NOON, self.session)
            self.assertTrue(panel.recording)
            self.assertFalse(self.marker.exists())
            panel.sample({"a": (110, 205)}, 2, NOON + 1)
            stopped = panel.sample({"a": (120, 220)}, 3, NOON + 2, recording=False, known_day=first["day"])
            self.assertFalse(panel.recording)
            self.assertEqual(stopped["total"], [87, 38])
            self.assertEqual(stopped["days"], [dict(date="2026-01-31", download=87, upload=38)])
            self.assertEqual(stopped["months"], [dict(date="2026-01", download=87, upload=38)])
            saved = self.path.read_bytes()
            self.assertEqual(json.loads(saved)["total"], [87, 38])
            self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
            with patch("engine.recording.os.replace", side_effect=AssertionError):
                self.assertEqual(panel.sample({"a": (600, 800)}, 4, NOON + 3, recording=False), stopped)
                with self.history() as timer:
                    self.assertEqual(timer.sample({"a": (800, 900)}, 5, NOON + 4, self.session), stopped)
                    self.assertFalse(timer.recording)
        self.assertEqual(self.path.read_bytes(), saved)

        february = datetime(2026, 2, 1).timestamp()
        with self.history() as panel:
            resumed = panel.sample({"a": (5000, 8000)}, 6, february, self.session, recording=True)
            self.assertTrue(panel.recording)
            self.assertTrue(resumed["partial"])
            self.assertTrue(resumed["partialTotal"])
            self.assertTrue(all(row["partial"] for row in resumed["days"] + resumed["months"]))
            self.assertEqual(resumed["started"], first["started"])
            self.assertEqual(resumed["total"], [87, 38])
            self.assertEqual(resumed["today"], [0, 0])
            self.assertEqual(resumed["months"][1]["download"], 87)
        with self.history() as timer:
            next_day = timer.sample({"a": (5020, 8005)}, 7, february + 1, recording=True)
            self.assertEqual(next_day["total"], [107, 43])
            self.assertEqual(next_day["month"], [20, 5])

    def test_stopped_calendar_uses_local_date_without_advancing_or_writing(self):
        february = datetime(2026, 2, 1).timestamp()
        with self.history() as panel:
            panel.sample({"a": (100, 200)}, 1, NOON, self.session)
            stopped = panel.sample({}, 2, NOON + 1, recording=False)
        with (self.history() as timer,
              patch("engine.history._advance", side_effect=AssertionError),
              patch("engine.history._save", side_effect=AssertionError)):
            # Even without any usable device or boot ID, the file is readable.
            timer.boot = None
            today = timer.sample(None, 3, february - 1, known_day=stopped["day"])
            self.assertNotIn("days", today)
            self.assertNotIn("months", today)
            self.assertEqual(today["today"], [77, 33])
            self.assertEqual(today["month"], [77, 33])
            later = timer.sample(None, 4, february, known_day=today["day"])
            self.assertFalse(timer.recording)
            self.assertIsNone(timer.boot)
            self.assertEqual(later["day"], "2026-02-01")
            self.assertIsNone(later["today"])
            self.assertIsNone(later["month"])
            for field in ("days", "months", "total", "started", "partial"):
                self.assertEqual(later[field], stopped[field])

    def test_stopping_after_failed_flush_only_returns_the_saved_bytes(self):
        with self.history() as panel:
            first = panel.sample({"a": (100, 200)}, 1, NOON, self.session)
            panel.sample({"a": (150, 225)}, 2, NOON + 1)
            with patch("engine.history._save", side_effect=OSError):
                self.assertEqual(panel.sample({}, 3, NOON + 2, recording=False), first)
            self.assertFalse(panel.recording)
            self.assertEqual(panel.sample({}, 4, NOON + 3), first)

    def test_stopped_read_error_does_not_enable_recording_or_keep_the_lock(self):
        with self.history() as panel, self.history() as other:
            panel.sample({"a": (100, 200)}, 1, NOON, self.session)
            stopped = panel.sample({}, 2, NOON + 1, recording=False)
            original = self.path.read_bytes()
            self.path.write_bytes(b"bad")
            self.assertIsNone(panel.sample({}, 3, NOON + 2))
            self.assertFalse(panel.recording)
            self.assertEqual(self.path.read_bytes(), b"bad")
            self.path.write_bytes(original)
            self.assertEqual(other.sample({}, 4, NOON + 3), stopped)
            self.assertFalse(other.recording)

    def test_no_previous_history_or_adapter_never_backfills_disabled_session(self):
        with self.history() as panel:
            self.assertIsNone(panel.sample({}, 1, NOON, self.session, recording=False))
            self.assertFalse(panel.recording)
        self.assertFalse(self.path.exists())
        with self.history() as timer:
            self.assertIsNone(timer.sample({"a": (500, 800)}, 2, NOON + 1, self.session))
        with self.history() as panel:
            self.assertIsNone(panel.sample({}, 3, NOON + 2, self.session, recording=True))
            self.assertTrue(panel.recording)
        self.assertFalse(self.path.exists())
        with self.history() as timer:
            fresh = timer.sample({"a": (600, 950)}, 4, NOON + 3, self.session)
            self.assertEqual(fresh["started"], NOON + 3)
            self.assertEqual(fresh["total"], [0, 0])
            self.assertTrue(fresh["partial"])
            self.assertFalse(fresh["partialTotal"])
            self.assertEqual(timer.sample({"a": (601, 953)}, 5, NOON + 4)["total"], [1, 3])

    def test_interrupted_resume_never_bridges_old_counters(self):
        with self.history() as panel:
            panel.sample({"a": (10, 10)}, 1, NOON)
            panel.sample({"a": (15, 12)}, 2, NOON + 1)
            panel.sample({}, 3, NOON + 2, recording=False)
            with patch("engine.history._save", side_effect=OSError):
                self.assertIsNone(panel.sample({"a": (600, 700)}, 4, NOON + 3, recording=True))
                panel.close()
        with self.history() as timer:
            after = timer.sample({"a": (999, 900)}, 5, NOON + 4, self.session)
            self.assertEqual(after["total"], [5, 2])
            self.assertTrue(after["partial"])
            self.assertEqual(timer.sample({"a": (1001, 901)}, 6, NOON + 5)["total"], [7, 3])

    def test_late_sample_from_before_stop_cannot_become_the_resume_baseline(self):
        with self.history() as panel:
            panel.sample({"a": (10, 10)}, 1, NOON)
            panel.sample({"a": (20, 30)}, 3, NOON + 2)
            panel.sample({}, 4, NOON + 3, recording=False)
            with patch("engine.history._save", side_effect=OSError):
                panel.sample({"a": (600, 700)}, 5, NOON + 4, recording=True)
                panel.close()
        with self.history() as timer:
            # A second process read these counters before the stop request,
            # but acquired the lock after the interrupted resume.
            timer.sample({"a": (15, 20)}, 2, NOON + 1)
            resumed = timer.sample({"a": (800, 900)}, 6, NOON + 5)
            self.assertEqual(resumed["total"], [10, 20])
            self.assertTrue(resumed["gapTotal"])
            self.assertEqual(timer.sample({"a": (801, 902)}, 7, NOON + 6)["total"], [11, 22])

    def test_sample_captured_while_off_cannot_seed_an_interrupted_resume(self):
        with self.history() as panel:
            panel.sample({"a": (100, 200)}, 1, NOON)
            panel.sample({"a": (110, 220)}, 2, NOON + 1)
            panel.sample({}, 3, NOON + 2, recording=False)
            with patch("engine.history._save", side_effect=OSError):
                panel.sample({"a": (900, 920)}, 5, NOON + 4, recording=True)
                panel.close()
        with self.history() as reader:
            # This reading predates the resume, but reaches the writer later.
            reader.sample({"a": (200, 310)}, 4, NOON + 3)
            result = reader.sample({"a": (920, 940)}, 6, NOON + 5)
            self.assertEqual(result["total"], [10, 20])
            next_reading = reader.sample({"a": (926, 950)}, 7, NOON + 6)
            self.assertEqual(next_reading["total"], [16, 30])

    def test_interrupted_resume_guard_expires_on_reboot_and_returns_to_legacy_format(self):
        with self.history() as panel:
            panel.sample({"a": (10, 10)}, 100, NOON)
            panel.sample({"a": (15, 12)}, 101, NOON + 1)
            panel.sample({}, 102, NOON + 2, recording=False)
            with patch("engine.history._save", side_effect=OSError):
                panel.sample({"a": (900, 700)}, 103, NOON + 3, recording=True)
                panel.close()
        with closing(History(self.path, boot="different")) as panel:
            first = panel.sample({"a": (700, 800)}, 1, NOON + 60)
            self.assertEqual(first["total"], [5, 2])
            self.assertTrue(first["gapTotal"])
            self.assertRegex(self.marker.read_bytes(), rb"^on [0-9a-f]{24}\n$")
            second = panel.sample({"a": (704, 801)}, 2, NOON + 61)
            self.assertEqual(second["total"], [9, 3])

    def test_legacy_off_marker_remains_disabled_until_explicit_resume(self):
        self.marker.write_bytes(b"off\n")
        self.marker.chmod(0o600)
        with self.history() as panel:
            self.assertIsNone(panel.sample({"a": (20, 30)}, 2, NOON))
            self.assertFalse(panel.recording)
            self.assertFalse(self.path.exists())
            first = panel.sample({"a": (200, 250)}, 3, NOON + 1, self.session,
                                 recording=True, expected_revision=panel.revision)
            self.assertEqual(first["total"], [0, 0])
            self.assertTrue(panel.recording)

    def test_nonboolean_requests_are_ignored_and_a_second_writer_cannot_toggle(self):
        with self.history() as owner, self.history() as second:
            owner.sample({"a": (5, 5)}, 1, NOON, recording=0)
            self.assertTrue(owner.recording)
            self.assertIsNone(second.sample({}, 2, NOON + 1, recording=False))
            self.assertIsNone(second.recording)
            self.assertFalse(self.marker.exists())
            stopped = owner.sample({}, 3, NOON + 2, recording=False)
            for value in (1, "yes", [], None):
                self.assertEqual(second.sample({"a": (8, 9)}, 4, NOON + 3, recording=value), stopped)
                self.assertFalse(second.recording)

    def test_unsafe_and_unreadable_markers_block_counting_and_toggles(self):
        target = self.path.with_name("elsewhere")
        target.write_bytes(b"off\n")
        target.chmod(0o600)
        with self.history() as panel:
            for kind in ("symlink", "hardlink", "malformed", "public"):
                if kind == "symlink":
                    self.marker.symlink_to(target)
                elif kind == "hardlink":
                    self.marker.hardlink_to(target)
                else:
                    self.marker.write_bytes(b"off\n" if kind == "public" else b"unknown")
                    self.marker.chmod(0o644 if kind == "public" else 0o600)
                before = self.marker.read_bytes()
                for requested in (None, False, True):
                    self.assertIsNone(panel.sample({"a": (10, 20)}, 1, NOON, recording=requested))
                    self.assertIsNone(panel.recording)
                self.assertEqual(self.marker.read_bytes(), before)
                self.marker.unlink()
                self.assertFalse(self.path.exists())
        self.assertEqual(target.read_bytes(), b"off\n")

    def test_runtime_session_still_counts_while_saved_history_is_off(self):
        with closing(Traffic(persist=True, path=self.path.with_name("session.json"))) as session, self.history() as panel:
            for step in range(1, 4):
                totals = {"test": (100 * step, 30 * step)}
                counted = session.sample(totals, step)
                panel.sample(totals, step, NOON + step, counted, recording=False if step == 1 else None)
            self.assertTrue(counted["persisted"])
            self.assertEqual((counted["download"], counted["upload"]), (200, 60))
            self.assertFalse(self.path.exists())
