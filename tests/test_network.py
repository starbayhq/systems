import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.history import History
from engine.network import Network, _lines


def link(name, rx, tx, errors=(0, 0), drops=(0, 0)):
    return (f" {name}: {rx} 0 {errors[0]} {drops[0]} 0 0 0 0 "
            f"{tx} 0 {errors[1]} {drops[1]} 0 0 0 0\n")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = root = Path(directory.name)
        (root / "proc/net").mkdir(parents=True)
        self.network = Network(root / "proc", root / "sys")
        self.dev, self.snmp = root / "proc/net/dev", root / "proc/net/snmp"

    def sample(self, now):
        with patch("engine.network.time.monotonic", return_value=now):
            return self.network.sample()

    def test_sleep_during_capture_cannot_move_bytes_into_the_new_month(self):
        midnight = datetime(2026, 2, 1).timestamp()
        clock = self.enterContext(patch("engine.network.time"))

        def at(now, suspended=0):
            clock.monotonic.return_value = now
            clock.clock_gettime.return_value = now + suspended
            clock.time.return_value = midnight - 12 + now + suspended

        def sleep(path):
            lines = _lines(path)
            if path == self.dev:
                # The counters advanced after the kernel supplied these
                # bytes but before suspend. There is no traffic after wake.
                self.dev.write_text(link("v0", 150, 30))
                at(12, 3600)
            return lines

        for live in (True, False):
            net = Network(self.network.proc, self.network.sys)
            with self.subTest(live=live), closing(History(self.root / str(live), boot="fixture")) as history:
                self.dev.write_text(link("v0", 100, 20))
                at(10)
                net.sample()
                history.sample(net.totals, net.sampled_at, net.wall)
                at(11)
                with patch("engine.network._lines", sleep):
                    reading = net.sample() if live else net.counters()
                history.sample(net.totals, net.sampled_at, net.wall, checkpoint=not live, read_start=net.read_start)
                at(14, 3600)
                fresh = net.sample()
                result = history.sample(net.totals, net.sampled_at, net.wall)
                self.assertEqual(result["month"], [0, 0])
                self.assertEqual(result["total"], [50, 10])
                self.assertEqual(result["unassignedMonth"], [50, 10])
                if live:
                    self.assertIsNone(reading["seconds"])
                    self.assertIsNone(reading["interfaces"][0]["read"])
                    self.assertEqual(fresh["interfaces"][0]["read"], 0)

    def test_retry_times_only_the_accepted_read_for_writer_handoff(self):
        midnight = datetime(2026, 2, 1).timestamp()
        net = self.network
        for event, before, after, boot in (
                ("steady", 1, 2, 11), ("midnight", -.5, .5, 11),
                ("clock forward", 1, 60, 11), ("clock back", 60, 1, 11),
                ("sleep with corrected clock", 1, 2, 3611)):
            with self.subTest(event=event), patch("engine.network.time") as clock, \
                    patch("engine.network._lines") as read:
                clock.monotonic.side_effect = (10, 11, 12, 13)
                clock.clock_gettime.side_effect = (10, boot, boot + 1, boot + 2)
                clock.time.side_effect = (midnight + before, midnight + after,
                                          midnight + after + 1, midnight + after + 2)
                read.side_effect = ([link("v0", 100, 20)], [link("v0", 150, 30)])
                totals = net.counters()
                if event == "steady":
                    self.assertEqual(read.call_count, 1)
                    self.assertEqual(totals, {"v0": (100, 20)})
                    self.assertEqual((net.read_start, net.sampled_at, net.wall), (10, 11, midnight + after))
                else:
                    self.assertEqual(read.call_count, 2)
                    self.assertEqual(totals, {"v0": (150, 30)})
                    self.assertEqual((net.read_start, net.sampled_at, net.wall), (12, 13, midnight + after + 2))

    def test_second_interruption_skips_the_sample_and_preserves_accounting(self):
        net = self.network
        self.dev.write_text(link("v0", 100, 20))
        self.sample(1)
        with closing(History(self.root / "history", boot="fixture")) as history:
            history.sample(net.totals, net.sampled_at, net.wall)
            self.dev.write_text(link("v0", 150, 30))
            with patch("engine.network.time.time", side_effect=[100, 200, 200, 300]):
                result = self.sample(2)
            self.assertEqual(result, dict(interfaces=[], retransmits=None, seconds=None))
            self.assertIsNone(history.sample(net.totals, net.sampled_at, net.wall))
            self.assertIsNone(self.sample(3)["seconds"])
            self.assertEqual(history.sample(net.totals, net.sampled_at, net.wall)["total"], [50, 10])

    def test_physical_only_and_interval_counts(self):
        (self.network.sys / "class/net/en0/device").mkdir(parents=True)
        self.dev.write_text(link("lo", 500, 500) + link("tun0", 500, 500) + link("en0", 10, 20))
        self.snmp.write_text("Tcp: MaxConn RetransSegs OutSegs\nTcp: -1 9 10\n")
        self.assertEqual(self.sample(0), dict(interfaces=[
            dict(name="en0", read=None, write=None, errors=None, drops=None)
        ], seconds=None, retransmits=None))
        self.assertEqual(self.network.totals, {"en0": (10, 20)})
        self.dev.write_text(link("en0", 40, 60, (2, 5), (4, 7)))
        self.snmp.write_text("Tcp: OutSegs RetransSegs\nTcp: 90 12\n")
        self.assertEqual(self.sample(2), dict(interfaces=[
            dict(name="en0", read=15, write=20, errors=7, drops=11)
        ], seconds=2, retransmits=3))

    def test_virtual_fallback_and_unlimited_totals(self):
        self.dev.write_text(link("lo", 800, 800) + "".join(link(f"v{i}", 0, 0) for i in range(10)))
        self.sample(1)
        previous = self.network.totals
        self.dev.write_text("".join(link(f"v{i}", 0, i) for i in range(10)))
        rows = self.sample(2)["interfaces"]
        self.assertEqual([r["name"] for r in rows], [f"v{i}" for i in range(9, 1, -1)])
        self.assertEqual(len(self.network.totals), 10)
        self.assertEqual(previous["v9"], (0, 0))

    def test_independent_resets_and_partial_counters(self):
        self.dev.write_text(link("v0", 50, 100, (2, 2), (8, 1)))
        self.snmp.write_text("Tcp: RetransSegs\nTcp: 5\n")
        self.sample(1)
        self.dev.write_text(link("v0", 2, 108, (1, 20), (8, 2)))
        self.snmp.write_text("Tcp: RetransSegs\nTcp: 0\n")
        result = self.sample(1.5)
        self.assertIsNone(result["retransmits"])
        self.assertEqual(result["interfaces"], [dict(name="v0", read=None, write=16, errors=None, drops=1)])
        self.dev.write_text("v0: 4 0 1 8 0 0 0 0 108\nbroken: 9\n")
        self.snmp.write_text("Tcp: OutSegs RetransSegs\nTcp: 2\n")
        result = self.sample(2)
        self.assertIsNone(result["retransmits"])
        self.assertEqual(result["interfaces"], [dict(name="v0", read=4, write=0, errors=None, drops=None)])

    def test_missing_files_and_nonpositive_intervals(self):
        self.dev.write_text(link("v0", 1, 1))
        self.sample(1)
        self.dev.unlink()
        self.assertEqual(self.sample(2)["interfaces"], [])
        self.assertEqual(self.network.totals, {})
        self.dev.write_text(link("v0", 4, 4))
        self.assertIsNone(self.sample(3)["interfaces"][0]["read"])
        self.assertIsNone(self.sample(3)["seconds"])
        self.assertIsNone(self.sample(2)["interfaces"][0]["write"])
