import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.network import Network


def link(name, rx, tx, errors=(0, 0), drops=(0, 0)):
    return (f" {name}: {rx} 0 {errors[0]} {drops[0]} 0 0 0 0 "
            f"{tx} 0 {errors[1]} {drops[1]} 0 0 0 0\n")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "proc/net").mkdir(parents=True)
        self.network = Network(root / "proc", root / "sys")
        self.dev, self.snmp = root / "proc/net/dev", root / "proc/net/snmp"

    def sample(self, now):
        with patch("engine.network.time.monotonic", return_value=now):
            return self.network.sample()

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
