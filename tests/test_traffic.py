import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from engine.traffic import Traffic


class TrafficTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "traffic"

    def persistent(self, path=None):
        traffic = Traffic(persist=True, path=path or self.path)
        self.addCleanup(traffic.close)
        return traffic

    def test_no_io_or_preexisting_bytes(self):
        with patch("engine.traffic._state_file", side_effect=AssertionError):
            traffic = Traffic(persist=False, path=self.path)
            self.assertIsNone(traffic.sample({}, 0)["started"])
            with patch("engine.traffic.time.time", return_value=12345):
                self.assertEqual(traffic.sample({"eth0": (500, 700)}, 1),
                                 dict(download=0, upload=0, started=12345, persisted=False))
            traffic.close()

    def test_churn_resets_and_out_of_order_samples(self):
        traffic = Traffic()
        traffic.sample({"a": (10, 80)}, 1)
        traffic.sample({"a": (500, 900)}, 1)
        traffic.sample({"a": (900, 900)}, 0)
        traffic.sample({"a": (30, 2), "b": (500, 400)}, 2)
        traffic.sample({"a": (40, 3)}, 3)
        traffic.sample({}, 4)
        result = traffic.sample({"a": (80, 100), "b": (700, 600)}, 5)
        self.assertEqual((result["download"], result["upload"]), (30, 1))

    def test_exclusive_checkpoints_and_restart(self):
        traffic = self.persistent()
        first = traffic.sample({"a": (100, 900)}, 1)
        self.assertTrue(first["persisted"])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        baseline = self.path.read_bytes()
        self.assertFalse(self.persistent().sample({"a": (10, 20)}, 2)["persisted"])
        traffic.sample({"a": (110, 950)}, 3)
        self.assertEqual(self.path.read_bytes(), baseline)
        traffic.sample({"a": (130, 990)}, 31)
        self.assertNotEqual(self.path.read_bytes(), baseline)
        traffic.sample({"a": (2, 3)}, 32)
        traffic.close()
        result = self.persistent().sample({"a": (7, 4)}, 35)
        self.assertEqual(result, dict(download=35, upload=91, started=first["started"], persisted=True))

    def test_second_window_follows_login_and_adopts_newer_owner_flush(self):
        owner = self.persistent()
        first = owner.sample({"a": (100, 200)}, 1)
        saved = self.path.read_bytes()
        reader = Traffic(persist=True, path=self.path, follow=True)
        self.addCleanup(reader.close)
        for stamp in (2, 3):
            result = reader.sample({"a": (120, 230)}, stamp)
            self.assertEqual(result, dict(download=20, upload=30, started=first["started"], persisted=True))
        self.assertEqual(self.path.read_bytes(), saved)
        owner.sample({"a": (130, 250)}, 4)
        owner.sample({"a": (2, 7)}, 5)
        self.assertEqual(reader.sample({"a": (5, 8)}, 6)["download"], 33)
        owner.sample({"a": (12, 19)}, 8)
        owner.close()
        # The second window read the adapters just before handoff.
        self.assertEqual(reader.sample({"a": (8, 10)}, 7)["download"], 40)
        result = reader.sample({"a": (16, 21)}, 9)
        self.assertEqual(result, dict(download=44, upload=64, started=first["started"], persisted=True))
        reader.close()
        self.assertEqual(self.persistent().sample({"a": (16, 21)}, 10), result)

    def test_closing_reader_never_flushes_its_projection(self):
        owner = self.persistent()
        owner.sample({"a": (100, 200)}, 1)
        saved = self.path.read_bytes()
        reader = Traffic(persist=True, path=self.path, follow=True)
        try:
            self.assertEqual(reader.sample({"a": (400, 800)}, 80)["download"], 300)
        finally:
            reader.close()
        self.assertEqual(self.path.read_bytes(), saved)

    def test_closing_reader_saves_a_confirmed_recovery_without_a_newer_sample(self):
        owner = self.persistent()
        reader = self.enterContext(closing(Traffic(True, self.path, follow=True)))
        owner.sample({"a": (100, 0)}, 1)
        reader.sample({"a": (150, 0)}, 2)
        reader.sample({"a": (120, 0)}, 3)
        owner.sample({"a": (120, 0)}, 5, checkpoint=True)
        # The reader's poll completed after the writer had already saved
        # a newer reading. There is a correction but no tail to adopt.
        self.assertEqual(reader.sample({"a": (120, 0)}, 4)["download"], 50)
        owner.close()
        reader.close()
        self.assertEqual(json.loads(self.path.read_bytes())["bytes"], [50, 0])

    def test_failed_reopen_after_a_checkpoint_does_not_discard_earlier_evidence(self):
        owner = self.persistent()
        reader = self.enterContext(closing(Traffic(True, self.path, follow=True)))
        owner.sample({"a": (100, 0)}, 1)
        reader.sample({"a": (150, 0)}, 2)
        reader.sample({"a": (120, 0)}, 3)
        owner.sample({"a": (120, 0)}, 4, checkpoint=True)
        with patch("engine.traffic._state_file", side_effect=OSError):
            reader.sample({"a": (125, 0)}, 5)
        owner.close()
        self.assertEqual(reader.sample({"a": (130, 0)}, 6)["download"], 60)
        reader.close()
        self.assertEqual(json.loads(self.path.read_bytes())["bytes"], [60, 0])

    def test_reader_keeps_observed_bytes_until_the_writer_publishes_a_reset(self):
        owner = self.persistent()
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        owner.sample({"a": (100, 200)}, 1)
        owner.sample({"a": (120, 230)}, 2)
        reader.sample({"a": (120, 230)}, 2)
        saved = self.path.read_bytes()
        # The reader sees the reset and then the disconnect first. Neither
        # event should erase what it measured since the last checkpoint.
        for now, links in [(3, {"a": (2, 240)}), (4, {})]:
            result = reader.sample(links, now)
            self.assertEqual((result["download"], result["upload"]), (20, 40))
            self.assertEqual(self.path.read_bytes(), saved)
        owner.sample({"a": (125, 235)}, 2.5)
        owner.sample({"a": (2, 240)}, 3)
        owner.sample({}, 4)
        current = reader.sample({"a": (900, 950)}, 5)
        self.assertEqual((current["download"], current["upload"]), (25, 40))

    def test_clock_correction_during_handoff_cannot_revive_older_counters(self):
        owner = self.persistent()
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        with patch("engine.traffic.time.time", return_value=1500) as clock:
            owner.sample({"a": (100, 100)}, 1)
            reader.sample({"a": (110, 110)}, 2)
            owner.sample({"a": (130, 130)}, 4)
            owner.close()
            clock.return_value = 1440
            self.assertEqual(reader.sample({"a": (105, 105)}, 3)["download"], 30)
            current = reader.sample({"a": (140, 140)}, 5)
            self.assertEqual(current["started"], 1500)
            self.assertEqual(current["download"], 40)

    def test_reader_adopts_observed_disconnect_if_owner_stayed_paused(self):
        writer = self.persistent()
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        writer.sample({"a": (100, 100)}, 1)
        original = self.path.read_bytes()
        reader.sample({"a": (130, 105)}, 2)
        reader.sample({}, 3)
        reader.sample({"a": (5000, 6000)}, 4)
        reader.sample({"a": (5010, 6001)}, 5)
        self.assertEqual(self.path.read_bytes(), original)
        writer.close()
        result = reader.sample({"a": (5020, 6002)}, 6, checkpoint=True)
        self.assertEqual((result["download"], result["upload"]), (50, 7))
        self.assertEqual(json.loads(self.path.read_bytes())["bytes"], [50, 7])

    def test_handoff_publishes_observed_reset_before_another_reader_opens(self):
        writer = self.persistent()
        writer.sample({"a": (100, 100)}, 1)
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        reader.sample({"a": (130, 100)}, 2)
        reader.sample({}, 3)
        reader.sample({"a": (5000, 100)}, 4)
        writer.close()
        self.assertEqual(reader.sample({"a": (5010, 100)}, 5)["download"], 40)
        reopened = Traffic(True, self.path, follow=True)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.sample({"a": (5020, 100)}, 6)["download"], 50)

    def test_reopen_after_clock_correction_keeps_monotonic_login_total(self):
        writer = self.persistent()
        writer.sample({"a": (10, 20)}, 1, wall=1500)
        writer.sample({"a": (40, 25)}, 2, wall=1510)
        writer.close()
        current = self.persistent().sample({"a": (45, 26)}, 3, wall=1440)
        self.assertEqual((current["download"], current["upload"]), (35, 6))

    def test_failed_handoff_read_never_overwrites_the_owners_final_checkpoint(self):
        owner = self.persistent()
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        owner.sample({"a": (100, 100)}, 1)
        reader.sample({"a": (110, 110)}, 2)
        owner.sample({"a": (130, 130)}, 4)
        owner.close()
        saved = self.path.read_bytes()
        with patch("engine.traffic.json.loads", side_effect=OSError):
            stale = reader.sample({"a": (105, 105)}, 3, checkpoint=True)
        self.assertFalse(stale["persisted"])
        self.assertEqual(self.path.read_bytes(), saved)
        current = reader.sample({"a": (140, 140)}, 5)
        self.assertTrue(current["persisted"])
        self.assertEqual(current["download"], 40)

    def test_transient_write_failure_retries_the_reset_without_losing_ownership(self):
        owner = self.persistent()
        owner.sample({"a": (100, 200)}, 1)
        owner.sample({"a": (110, 220)}, 2)
        with patch.object(owner._file, "write", side_effect=OSError):
            failed = owner.sample({"a": (2, 3)}, 3)
        self.assertFalse(failed["persisted"])
        self.assertFalse(self.persistent().sample({"a": (3, 4)}, 3.5)["persisted"])
        current = owner.sample({"a": (4, 6)}, 4)
        self.assertTrue(current["persisted"])
        self.assertEqual(json.loads(self.path.read_bytes())["bytes"], [12, 23])

    def test_reader_opening_during_a_shorter_checkpoint_sees_whole_totals(self):
        owner = self.persistent()
        first = owner.sample({"a": (100, 200), "temporary": (123456, 789012)}, 1)
        previous_size = self.path.stat().st_size
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        truncate = owner._file.truncate
        observed = []

        def during_write(*args):
            # A second panel can read the new counters before the writer
            # finishes removing the old interface from the end of the file.
            observed.append(reader.sample({"a": (140, 225)}, 3))
            return truncate(*args)

        with patch.object(owner._file, "truncate", side_effect=during_write):
            owner.sample({"a": (130, 217)}, 2)
        self.assertLess(self.path.stat().st_size, previous_size)
        self.assertEqual(observed, [dict(download=40, upload=25, started=first["started"], persisted=True)])

    def test_first_open_or_read_failure_retries_the_previous_login_checkpoint(self):
        for target in ("engine.traffic._state_file", "engine.traffic.json.loads"):
            with self.subTest(target=target):
                path = self.root / target
                owner = self.persistent(path)
                owner.sample({"a": (100, 100)}, 1)
                owner.sample({"a": (110, 120)}, 2)
                owner.close()
                with patch(target, side_effect=OSError):
                    panel = Traffic(True, path, follow=True)
                    self.addCleanup(panel.close)
                    self.assertFalse(panel.sample({"a": (120, 130)}, 3)["persisted"])
                current = panel.sample({"a": (130, 140)}, 4)
                self.assertTrue(current["persisted"])
                self.assertEqual((current["download"], current["upload"]), (30, 40))

    def test_read_only_retries_after_failed_open_and_ignores_stale_readings(self):
        owner = self.persistent()
        owner.sample({"a": (100, 200)}, 1)
        reader = Traffic(persist=True, path=self.path, follow=True)
        self.addCleanup(reader.close)
        first = reader.sample({"a": (140, 201)}, 3)
        self.assertEqual(reader.sample({"a": (113, 200)}, 2), first)
        self.assertEqual(reader.sample({"a": (199, 211)}, 3), first)
        with patch("engine.traffic._state_file", side_effect=OSError):
            self.assertEqual(reader.sample({"a": (149, 208)}, 4)["download"], 49)
        owner.sample({"a": (150, 209)}, 5)
        owner.sample({"a": (2, 3)}, 6)
        owner.close()
        current = reader.sample({"a": (8, 5)}, 7)
        self.assertTrue(current["persisted"])
        self.assertEqual((current["download"], current["upload"]), (56, 11))
        reader.close()
        self.assertEqual(self.persistent().sample({"a": (8, 5)}, 8), current)

    def test_reopen_failure_preserves_disconnect_on_close_and_next_read(self):
        for target in ("engine.traffic._state_file", "engine.traffic.json.loads"):
            for close in (False, True):
                with self.subTest(target=target, close=close):
                    path = self.root / f"{target}-{close}"
                    writer = self.persistent(path)
                    writer.sample({"a": (100, 100)}, 1)
                    writer.sample({"a": (110, 104)}, 2)
                    reader = Traffic(True, path, follow=True)
                    self.addCleanup(reader.close)
                    reader.sample({"a": (130, 105)}, 3)
                    with patch(target, side_effect=OSError):
                        reader.sample({}, 4)
                    writer.close()
                    if close:
                        reader.close()
                        reader = self.persistent(path)
                    result = reader.sample({"a": (5000, 6000)}, 5)
                    self.assertEqual((result["download"], result["upload"]), (30, 5))

    def test_disconnect_before_the_first_successful_reader_open(self):
        owner = self.persistent()
        owner.sample({"a": (100, 100)}, 1)
        with patch("engine.traffic._state_file", side_effect=OSError):
            reader = Traffic(True, self.path, follow=True)
            self.addCleanup(reader.close)
            reader.sample({"a": (130, 105)}, 2)
            reader.sample({}, 3)
        owner.close()
        reader.close()
        current = self.persistent().sample({"a": (5000, 6000)}, 4)
        self.assertEqual((current["download"], current["upload"]), (30, 5))

    def test_previous_owner_keeps_observations_when_it_becomes_the_reader(self):
        reader = Traffic(True, self.path, follow=True)
        self.addCleanup(reader.close)
        reader.sample({"a": (100, 100)}, 1)
        reader.yield_writer()
        writer = self.persistent()
        writer.sample({"a": (110, 104)}, 2)
        reader.sample({"a": (130, 105)}, 3)
        reader.sample({}, 4)
        writer.close()
        reader.close()
        current = self.persistent().sample({"a": (5000, 6000)}, 5)
        self.assertEqual((current["download"], current["upload"]), (30, 5))

    def test_immediate_checkpoints_for_resets_and_disappearing_adapters(self):
        traffic = self.persistent()
        traffic.sample({"a": (100, 200)}, 1)
        traffic.sample({"a": (115, 210)}, 2)
        traffic.sample({"a": (1, 230)}, 3)
        reset = json.loads(self.path.read_bytes())
        self.assertEqual(reset["bytes"], [15, 30])
        self.assertEqual(reset["links"], {"a": [1, 230]})
        traffic.sample({"a": (5, 250)}, 4)
        traffic.sample({}, 5)
        gap = json.loads(self.path.read_bytes())
        self.assertEqual(gap["bytes"], [19, 50])
        self.assertEqual(gap["links"], {})
        traffic.close()
        restored = self.persistent()
        restored.sample({"a": (2000, 3000)}, 6)
        result = restored.sample({"a": (2002, 3003)}, 7)
        self.assertEqual((result["download"], result["upload"]), (21, 53))

    def test_stale_or_corrupt_file_restarts_at_zero(self):
        traffic = self.persistent()
        traffic.sample({"a": (1, 2)}, 100)
        traffic.close()
        for data in (self.path.read_bytes(), b"{", b'{"started": 1, "last": 0, "bytes": [0,-5], "links": {}}'):
            self.path.write_bytes(data)
            traffic = self.persistent()
            result = traffic.sample({"a": (300, 500)}, 1)
            self.assertEqual((result["download"], result["upload"]), (0, 0))
            traffic.close()

    def test_unsafe_files_untouched(self):
        target = self.root / "target"
        target.write_bytes(b"private")
        target.chmod(0o644)
        self.path.symlink_to(target)
        for path in (self.path, target):
            self.assertFalse(self.persistent(path).sample({"a": (1, 2)}, 1)["persisted"])
        self.assertEqual(target.read_bytes(), b"private")

    def test_environment_requires_private_runtime_and_safe_session_id(self):
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}, clear=True):
            for session in ("", "../invalid", "c5", "c6"):
                os.environ["XDG_SESSION_ID"] = session
                traffic = Traffic(persist=True)
                self.addCleanup(traffic.close)
                result = traffic.sample({"a": (50, 75)}, 1)
                self.assertEqual(result["persisted"], session in ("c5", "c6"))
            self.assertEqual(len(list(self.root.iterdir())), 2)
