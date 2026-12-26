"""Only synthetic mount tables and injected capacity readings."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.volumes import Volumes


class VolumesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        proc = Path(temp.name)
        self.file = proc / "self/mountinfo"
        self.file.parent.mkdir()
        self.space = SimpleNamespace(f_frsize=4096, f_bsize=8192, f_blocks=100,
                                     f_bfree=40, f_bavail=30)
        self.stat = Mock(return_value=self.space)
        self.volumes = Volumes(proc, Path("/home/example"), sys=proc / "sys", statvfs=self.stat)

    def mount(self, point, device="8:1", fs="ext4", source="/dev/sda1", sub="/", flags="rw"):
        with self.file.open("a") as f:
            f.write(f"28 12 {device} {sub} {point} {flags} shared:9 - {fs} {source} rw\n")

    def test_reserved_blocks_and_shared_root(self):
        self.mount("/")
        self.mount("/mnt/bind", sub="/data")
        row, = self.volumes.sample(1)
        self.assertEqual(row, dict(path="/", fs="ext4", root=True, home=True, readOnly=False,
                                   total=409600, used=245760, available=122880, percent=100 * 60 / 90))
        self.stat.assert_called_once_with(Path("/"))

    def test_home_first_and_decoding(self):
        self.mount("/home/ex", "8:3")
        self.mount("/")
        self.mount("/home", "8:2")
        self.mount("/run", "0:2", "tmpfs")
        self.mount(r"/run/media/example/Fast\040drive\134new", "8:4", "exfat")
        rows = self.volumes.sample(1)
        self.assertEqual([r["path"] for r in rows], ["/home", "/", "/home/ex", r"/run/media/example/Fast drive\new"])
        self.assertEqual([r["home"] for r in rows], [True, False, False, False])
        self.assertEqual([r["root"] for r in rows], [False, True, False, False])

    def test_btrfs_subvolumes(self):
        self.mount("/", "0:11", "btrfs", sub="/@")
        self.mount("/home", "0:12", "btrfs", sub="/@home")
        self.mount("/var/log", "0:13", "btrfs", sub="/@log")
        row, = self.volumes.sample(5)
        self.assertTrue(row["root"] and row["home"])
        self.assertEqual(self.stat.call_count, 1)

    def test_btrfs_identical_device_with_alternate_source(self):
        self.mount("/", "0:11", "btrfs", sub="/@")
        self.mount("/home", "0:11", "btrfs", source="/dev/mapper/home", sub="/@home")
        row, = self.volumes.sample(5)
        self.assertTrue(row["root"] and row["home"])
        self.stat.assert_called_once_with(Path("/"))

    def test_unsafe_paths_never_stat_and_remote_home(self):
        self.file.write_text("truncated record\n")
        self.mount("/")
        self.mount("/home", "0:25", "nfs4")
        self.mount("/home/example/a", "8:9")
        for i, fs in enumerate(("tmpfs", "cifs", "autofs", "fuse.sshfs", "fuseblk", "proc")):
            self.mount(f"/mnt/{i}", f"0:{i}", fs)
        self.mount("/mnt/2/auto", "8:7")
        self.mount("/mnt/../bad", "8:8")
        row, = self.volumes.sample(2)
        self.assertTrue(row["root"])
        self.assertFalse(row["home"])
        self.stat.assert_called_once_with(Path("/"))

    def test_expiration_removal_and_reset(self):
        self.assertEqual(self.volumes.sample(0), [])
        self.mount("/")
        self.assertEqual(self.volumes.sample(24), [])
        self.space.f_frsize = 0
        self.space.f_bavail = -3
        row, = self.volumes.sample(25)
        self.assertEqual((row["percent"], row["total"], row["available"]), (100, 819200, 0))
        self.file.unlink()
        self.assertEqual(self.volumes.sample(26), [row])
        self.assertEqual(self.volumes.sample(1), [])

    def test_unreadable_mounts_do_not_hide_later_disks(self):
        self.mount("/")
        for i in range(15):
            self.mount(f"/mnt/data{i}", f"8:{i+2}")
        self.stat.side_effect = [PermissionError(), SimpleNamespace(f_frsize=4096, f_blocks=0, f_bfree=0),
                                 *([self.space] * 15)]
        self.assertEqual(len(self.volumes.sample(0)), 14)
        self.assertEqual(self.stat.call_count, 16)

    @patch("engine.volumes.inventory")
    def test_volume_links_survive_sorting_aliases_and_unmeasurable_mounts(self, inventory):
        self.mount("/media/data", "8:17", "exfat", "/dev/sdb1", flags="ro,nosuid")
        self.mount("/", "0:32", "btrfs", "/dev/mapper/root")
        self.mount("/home", "0:33", "btrfs", "/dev/mapper/root")
        self.mount("/media/fuse", "0:99", "fuseblk", "/dev/sdc1")
        self.mount("/media/denied", "8:49", "ext4", "/dev/sdd1")
        self.stat.side_effect = [self.space, self.space, PermissionError()]
        inventory.return_value = [dict(name="sdb", volumes=[1]), dict(name="sdc", volumes=[]),
                                  dict(name="nvme0n1", volumes=[0])]
        main, data = self.volumes.sample(0)
        self.assertTrue(main["root"] and main["home"])
        self.assertTrue(data["readOnly"])
        self.assertEqual([d["name"] for d in self.volumes.devices], ["nvme0n1", "sdb", "sdc"])
        links, = inventory.call_args.args
        self.assertEqual([index for _, _, index in links], [1, 0, 0, None, None])
        self.assertEqual(links[1][1], "/dev/mapper/root")
        self.assertEqual(self.stat.call_count, 3)

    @patch("engine.volumes.inventory", return_value=[])
    def test_invalidates_both_caches_on_entry_and_hotplug(self, inventory):
        self.mount("/")
        self.volumes.sample(0)
        self.mount("/mnt/files", "8:17", source="/dev/sdb1")
        self.assertEqual(len(self.volumes.sample(1)), 1)
        self.assertEqual(len(self.volumes.sample(2, viewing=True)), 2)
        self.assertEqual(len(self.volumes.sample(6, viewing=True)), 2)
        self.assertEqual(inventory.call_count, 2)
        self.assertEqual(len(self.volumes.sample(7, viewing=True)), 2)
        self.assertEqual(inventory.call_count, 3)
        self.file.write_text("")
        self.assertFalse(self.volumes.sample(8, viewing=True, changed=True))
        self.assertEqual(inventory.call_args.args, (None,))
        self.file.unlink()
        self.assertFalse(self.volumes.sample(9, changed=True))
        self.assertEqual(inventory.call_args.args, (None,))


if __name__ == "__main__":
    unittest.main()
