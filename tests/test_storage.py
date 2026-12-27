import sys
import tempfile
import unittest
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.storage import Storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.proc, self.block = root / "proc", root / "sys/block"
        self.proc.mkdir()
        self.disk = self.block / "nvme0n1"
        (self.disk / "device").mkdir(parents=True)
        self.storage = Storage(self.proc, root / "sys")

    def read(self, now, stats):
        (self.proc / "diskstats").write_text(f"259 0 nvme0n1 {stats}\n")
        return self.storage.sample(now)[0]

    def assert_unknown(self, row):
        for key in ("read", "write", "busy", "latency", "queue"):
            self.assertIsNone(row[key], key)

    def test_interval(self):
        first = self.read(0, "1 0 2 10 3 0 8 40 9 210 320")
        self.assert_unknown(first)
        self.assertEqual(first["pending"], 9)
        # Declining in-flight count, concurrent operations, extra discard/flush fields.
        stats = "4 1 18 40 4 2 12 110 2 710 3320 6 0 0 710 8 800"
        self.assertEqual(self.read(2, stats), dict(name="nvme0n1", read=4096, write=1024,
                                                  busy=25, latency=25, queue=1.5, pending=2))
        idle = self.read(3, stats)
        self.assertIsNone(idle["latency"])
        self.assertEqual((idle["read"], idle["write"], idle["busy"], idle["queue"]), (0, 0, 0, 0))

    def test_resets_and_missing_data(self):
        stats = "1 0 2 10 3 0 4 8 0 20 24"
        self.read(0, stats)
        self.assert_unknown(self.read(0, stats))
        self.assert_unknown(self.read(1, "0 0 2 10 4 0 4 8 1 20 24"))
        self.assert_unknown(self.read(2, "1 0 2 10 4 0 4 8 1 missing 24"))
        self.assert_unknown(self.read(3, stats))
        self.assertIsNone(self.read(4, "0 0")["pending"])
        (self.proc / "diskstats").unlink()
        self.assertEqual(self.storage.sample(5), [])
        self.assert_unknown(self.read(6, stats))

    def test_reused_device(self):
        stats = "4 0 9 30 2 0 7 50 0 100 200"
        (self.disk / "diskseq").write_text("12")
        self.read(0, stats)
        (self.disk / "diskseq").write_text("13")
        self.assert_unknown(self.read(1, stats))
        self.assertEqual(self.read(2, stats)["read"], 0)
        (self.disk / "device").rmdir()
        self.assertEqual(self.storage.sample(3), [])
        (self.disk / "device").mkdir()
        self.assert_unknown(self.read(4, stats))

    def test_live_topology_and_partial_counters(self):
        stats = "1 0 2 3 4 5 6 7 8 9 10"
        self.read(0, stats)
        slave = self.disk / "slaves/sda"
        slave.mkdir(parents=True)
        self.assertEqual(self.storage.sample(1), [])
        self.assertFalse(self.storage.totals)
        slave.rmdir()
        self.assert_unknown(self.read(2, stats))
        partial = self.read(3, "1 0 3 3 4 5 7 7 6")
        self.assert_unknown(partial)
        self.assertEqual(partial["pending"], 6)
        self.assertEqual(list(self.storage.totals.values()), [(1536, 3584)])
        self.assert_unknown(self.read(4, stats))

    def test_embedded_flash_boot_regions_are_not_extra_drives(self):
        names = ["mmcblk0", "mmcblk0boot0", "mmcblk0boot1", "mmcblk0rpmb"]
        for name in names:
            (self.block / name / "device").mkdir(parents=True)
        (self.proc / "diskstats").write_text("".join(
            f"179 {i} {name} 1 0 4 1 3 0 8 2 0 3 6\n" for i, name in enumerate(names)))
        self.assertEqual([row["name"] for row in self.storage.sample(0)], ["mmcblk0"])
        self.assertEqual(list(self.storage.totals.values()), [(2048, 4096)])

    def test_all_whole_disks_including_the_ninth(self):
        (self.block / "nvme0n1p1/device").mkdir(parents=True)
        (self.block / "nvme0n1p1/partition").touch()
        (self.block / "dm-0/device").mkdir(parents=True)
        (self.block / "dm-0/slaves/nvme0n1").mkdir(parents=True)
        (self.block / "loop0").mkdir()
        names = ["nvme0n1p1", "dm-0", "loop0", "nvme0n1"]
        for letter in "abcdefgh":
            names.append("sd" + letter)
            (self.block / names[-1] / "device").mkdir(parents=True)
        (self.proc / "diskstats").write_text("".join(
            f"8 {i} {name} 1 0 4 1 3 0 8 2 0 3 6\n" for i, name in enumerate(names)))
        self.assertEqual([row["name"] for row in self.storage.sample(0)], names[3:])


if __name__ == "__main__":
    unittest.main()
