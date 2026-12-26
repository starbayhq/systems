import json
import os
import tempfile
import unittest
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
