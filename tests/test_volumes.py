"""Only synthetic mount tables and injected capacity readings."""

from contextlib import contextmanager
from pathlib import Path
import select
import sys
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.volumes import Volumes


class VolumesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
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

    @patch("engine.volumes.inventory")
    def test_leaving_storage_drops_actions_without_mutating_last_reply(self, inventory):
        self.mount("/")
        inventory.return_value = [dict(name="sdb", volumes=[], actions=[dict(op="mount")])]
        self.volumes.sample(0, viewing=True)
        original = self.volumes.devices
        self.volumes.sample(1)
        self.assertNotIn("actions", self.volumes.devices[0])
        self.assertTrue(original[0]["actions"])
        inventory.assert_called_once()
        self.stat.assert_called_once()

    def background(self):
        proc = self.file.parent.parent
        volumes = Volumes(proc, Path("/home/example"), sys=proc / "sys", statvfs=self.stat, background=True)
        self.addCleanup(volumes.reset)
        return volumes

    @contextmanager
    def blocked_scan(self, volumes):
        entered, release = Event(), Event()

        def slow(path):
            entered.set()
            release.wait(2)
            return self.space

        self.stat.side_effect = slow
        try:
            self.assertEqual(volumes.sample(0, viewing=True), [])
            self.assertTrue(entered.wait(1))
            self.assertTrue(volumes.pending)
            yield
        finally:
            release.set()
            if volumes._worker:
                volumes._worker.join(1)
                self.assertFalse(volumes._worker.is_alive())
            self.stat.side_effect = None

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.select.poll")
    def test_mount_notification_refreshes_before_cache_expiry(self, poll):
        self.mount("/")
        pending = []
        watch = poll.return_value
        watch.poll.side_effect = lambda timeout: [pending.pop()] if pending else []
        volumes = self.background()
        self.assertEqual(len(volumes.sample(0)), 1)
        stream, events = watch.register.call_args.args
        self.assertEqual(events, select.POLLPRI)
        self.mount("/media/photos", "8:17", source="/dev/sdb1")
        self.assertEqual(len(volumes.sample(1)), 1)
        self.stat.assert_called_once()
        pending.append((stream.fileno(), select.POLLPRI | select.POLLERR))
        self.assertEqual(len(volumes.sample(2)), 2)
        self.file.write_text("")
        self.mount("/")
        pending.append((stream.fileno(), select.POLLPRI))
        self.assertEqual(len(volumes.sample(3)), 1)
        self.assertEqual(self.stat.call_count, 4)
        volumes.reset()
        self.assertTrue(stream.closed)

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.select.poll")
    def test_mount_change_during_collection_rejects_result(self, poll):
        self.mount("/")
        poll.return_value.poll.side_effect = [[], [(4, select.POLLPRI)], [], []]
        volumes = self.background()
        self.assertEqual(volumes.sample(0), [])
        self.assertEqual(volumes.devices, [])
        self.assertTrue(volumes.pending)
        self.mount("/media/new", "8:17", source="/dev/sdb1")
        self.assertEqual(len(volumes.sample(1)), 2)
        self.assertFalse(volumes.pending)

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.select.poll")
    @patch("engine.volumes.inventory")
    def test_lost_panel_watch_discards_actions_until_rescan(self, inventory, poll):
        self.mount("/")
        volumes = self.background()
        inventory.return_value = [dict(name="sdb", volumes=[], actions=[dict(op="mount")])]
        poll.return_value.poll.side_effect = [[], OSError(), [], []]
        self.assertEqual(volumes.sample(0, viewing=True), [])
        self.assertTrue(volumes.pending)
        self.assertEqual(volumes.devices, [])
        self.assertEqual(len(volumes.sample(1, viewing=True)), 1)
        self.assertFalse(volumes.pending)
        self.assertEqual(inventory.call_count, 2)

    @patch("engine.volumes.inventory", return_value=[])
    def test_blocked_probe_does_not_cross_a_new_automount_before_next_tick(self, inventory):
        self.mount("/")
        self.mount("/media/photos", "8:17", source="/dev/sdb1")
        volumes = self.background()
        with self.blocked_scan(volumes):
            # No panel tick to consume a notification or cancel the scan.
            self.file.write_text("")
            self.mount("/")
            self.mount("/media/photos", "0:77", "autofs", "systemd-1")
        self.stat.assert_called_once_with(Path("/"))
        inventory.assert_not_called()
        with patch("engine.volumes._WAIT", 1):
            row, = volumes.sample(1, viewing=True)
        self.assertEqual(row["path"], "/")
        self.assertFalse(volumes.pending)

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.select.poll")
    @patch("engine.volumes.inventory", return_value=[])
    def test_worker_watches_its_own_mountinfo_descriptor(self, inventory, poll):
        self.mount("/")
        self.mount("/mnt/backup", "8:17", source="/dev/sdb1")
        main, worker = Mock(), Mock()
        poll.side_effect = [main, worker]
        main.poll.return_value = []
        worker.poll.side_effect = [[], [(5, select.POLLPRI | select.POLLERR)]]
        volumes = self.background()
        # Simulate procfs, whose mountinfo reports a length of zero.
        with patch("engine.volumes.os.fstat", return_value=SimpleNamespace(st_size=0)):
            self.assertEqual(volumes.sample(0, viewing=True), [])
        self.assertTrue(volumes.pending)
        self.assertIsNot(main.register.call_args.args[0], worker.register.call_args.args[0])
        self.assertTrue(worker.register.call_args.args[0].closed)
        self.assertFalse(main.register.call_args.args[0].closed)
        self.stat.assert_called_once_with(Path("/"))
        inventory.assert_not_called()

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.inventory")
    def test_change_while_linking_devices_cannot_publish_actions(self, inventory):
        self.mount("/")
        volumes = self.background()

        def remount(*args, **kwargs):
            self.mount("/media/new", "8:17", source="/dev/sdb1")
            return [dict(name="sdb", volumes=[], actions=[dict(op="mount")])]

        inventory.side_effect = remount
        self.assertEqual(volumes.sample(0, viewing=True), [])
        self.assertEqual(volumes.devices, [])
        self.assertTrue(volumes.pending)
        inventory.assert_called_once()

    @patch("engine.volumes.monotonic", return_value=0)
    @patch("engine.volumes.inventory")
    def test_completion_time_controls_freshness_with_jitter(self, inventory, clock):
        self.mount("/")
        volumes = self.background()
        inventory.return_value = [dict(name="sda", volumes=[0], actions=[dict(op="mount")])]
        with self.blocked_scan(volumes):
            clock.return_value = 5.1
            self.assertEqual(volumes.sample(5.1, viewing=True), [])
            clock.return_value = 5.2
        clock.return_value = 10.2
        row, = volumes.sample(10.2, viewing=True)
        self.assertEqual(row["path"], "/")
        self.assertTrue(volumes.devices[0]["actions"])
        self.assertFalse(volumes.pending)
        self.stat.assert_called_once()
        inventory.assert_called_once()

    @patch("engine.volumes.monotonic", return_value=0)
    @patch("engine.volumes.inventory")
    def test_expired_uncollected_snapshot_cannot_restore_actions(self, inventory, clock):
        self.mount("/")
        volumes = self.background()
        inventory.return_value = [dict(name="sda", volumes=[0], actions=[dict(op="mount")])]
        with self.blocked_scan(volumes):
            clock.return_value = .1
        inventory.return_value = []
        self.file.write_text("")
        clock.return_value = 11
        with patch("engine.volumes._WAIT", 1):
            self.assertEqual(volumes.sample(11, viewing=True), [])
        self.assertEqual(volumes.devices, [])
        self.assertFalse(volumes.pending)
        self.assertEqual(inventory.call_count, 2)

    @patch("engine.volumes.inventory")
    def test_late_result_publishes_rows_and_links_together_at_slowest_tick(self, inventory):
        self.mount("/")
        volumes = self.background()
        inventory.return_value = [dict(name="sda", volumes=[0], actions=[dict(op="mount")])]
        with self.blocked_scan(volumes):
            self.assertEqual(volumes.devices, [])
        row, = volumes.sample(5.1, viewing=True)
        self.assertEqual(row["path"], "/")
        self.assertTrue(volumes.devices[0]["actions"])
        volumes.sample(6)
        self.assertEqual(volumes.devices, [dict(name="sda", volumes=[0])])
        self.stat.assert_called_once()
        inventory.assert_called_once()

    @patch("engine.volumes._WAIT", 1)
    @patch("engine.volumes.inventory")
    def test_worker_start_failure_never_reuses_actions_and_can_recover(self, inventory):
        inventory.return_value = [dict(name="sdb", volumes=[], actions=[dict(op="mount")])]
        self.mount("/")
        volumes = self.background()
        self.assertEqual(len(volumes.sample(0, viewing=True)), 1)
        self.assertTrue(volumes.devices[0]["actions"])
        with patch("engine.volumes.Thread.start", side_effect=RuntimeError):
            self.assertEqual(volumes.sample(5, viewing=True), [])
            self.assertEqual(volumes.devices, [])
        self.assertEqual(len(volumes.sample(10, viewing=True)), 1)

    @patch("engine.volumes.inventory", return_value=[])
    def test_stalled_capacity_cannot_restore_old_mounts_or_spawn_duplicate_workers(self, inventory):
        self.mount("/")
        self.mount("/media/old", "8:17", source="/dev/sdb1")
        volumes = self.background()
        with self.blocked_scan(volumes):
            worker = volumes._worker
            self.assertEqual(volumes.sample(1, viewing=True, changed=True), [])
            volumes.reset()
            self.assertEqual(volumes.sample(2), [])
            self.assertIs(volumes._worker, worker)
            self.stat.assert_called_once()
            self.file.write_text("")
            self.mount("/")
        inventory.assert_not_called()
        row, = volumes.sample(3)
        self.assertEqual(row["path"], "/")
        self.assertEqual(self.stat.call_count, 2)
        inventory.assert_called_once()


if __name__ == "__main__":
    unittest.main()
