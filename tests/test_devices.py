"""Drive inventory fixtures never read host block devices or udev state."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.devices import inventory


class DevicesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.sys = Path(temp.name) / "sys"
        self.udev = Path(temp.name) / "udev"
        self.block = self.sys / "block"
        self.block.mkdir(parents=True)
        self.udev.mkdir()

    def disk(self, name, number, sectors=2000):
        disk = self.block / name
        (disk / "device").mkdir(parents=True)
        (disk / "dev").write_text(number)
        (disk / "size").write_text(str(sectors))
        return disk

    def partition(self, disk, name, number):
        part = disk / name
        part.mkdir()
        (part / "partition").write_text("1")
        (part / "dev").write_text(number)
        return part

    def stack(self, name, number, *slaves):
        disk = self.disk(name, number)
        (disk / "slaves").mkdir()
        for path in slaves:
            (disk / "slaves" / path.name).symlink_to(path)
        return disk

    def rows(self, mounts):
        return inventory(mounts, sys=self.sys, udev=self.udev)

    def with_actions(self, mounts=(), volumes=()):
        return inventory(mounts, sys=self.sys, udev=self.udev, actions=True, volumes=volumes)

    def data_disk(self, name="sdb", number="8:16"):
        disk = self.disk(name, number, 10000)
        (disk / "diskseq").write_text("54")
        (disk / "holders").mkdir()
        return disk

    def data_partition(self, disk, number, index=1, fs="ext4"):
        suffix = ("p" if disk.name[-1].isdigit() else "") + str(index)
        part = self.partition(disk, disk.name + suffix, number)
        (part / "holders").mkdir()
        (part / "partition").write_text(str(index))
        (part / "start").write_text(str(index * 2048))
        (part / "size").write_text("2000")
        (self.udev / ("b" + number)).write_text(
            f"E:ID_FS_TYPE={fs}\nE:ID_FS_USAGE=filesystem\nE:ID_FS_UUID=private-filesystem-{index}\n"
            f"E:ID_PART_ENTRY_UUID=private-partition-{index}\nE:ID_PART_ENTRY_NUMBER={index}\n"
            "E:ID_PART_ENTRY_TYPE=0fc63daf-8483-4772-8e79-3d69d8477de4\n")
        return part

    def test_separate_mount_choices_and_opt_in(self):
        disk = self.data_disk("nvme1n1", "259:4")
        self.data_partition(disk, "259:5")
        self.data_partition(disk, "259:6", 2, "exfat")
        props = self.udev / "b259:6"
        props.write_text(props.read_text().replace("0fc63daf-8483-4772-8e79-3d69d8477de4",
                                                   "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"))
        self.assertNotIn("actions", self.rows([])[0])
        self.assertNotIn("actions", self.with_actions(None)[0])
        self.assertNotIn("actions", inventory([], sys=self.sys, udev=None, actions=True)[0])
        row, = self.with_actions()
        self.assertNotIn("private", str(row))
        first, second = row["actions"]
        for i, action in enumerate((first, second), 1):
            self.assertRegex(action["token"], "^[0-9a-f]{64}$")
            self.assertEqual(action, dict(name=f"nvme1n1p{i}", fs="ext4" if i == 1 else "exfat",
                                          op="mount", size=2000 * 512, volume=None, token=action["token"]))
        self.assertNotEqual(first["token"], second["token"])
        self.assertEqual(self.with_actions(), [row])

    def test_whole_filesystem_and_safe_media_paths(self):
        drive = self.data_disk()
        props = self.udev / "b8:16"
        props.write_text("E:ID_FS_USAGE=filesystem\nE:ID_FS_TYPE=exfat\nE:ID_FS_UUID=01AB-1234\n")
        action, = self.with_actions()[0]["actions"]
        self.assertEqual((action["name"], action["size"], action["op"]), ("sdb", 5120000, "mount"))
        for point in ("/mnt", "/mnt/Backup", "/media/Photos", "/run/media/example/family photos"):
            mount = ("8:16", "/dev/sdb", 0, point)
            volume = dict(path=point, fs="exfat", home=False, root=False)
            choice, = self.with_actions([mount], [volume])[0]["actions"]
            self.assertEqual((choice["op"], choice["volume"]), ("unmount", 0))
            self.assertNotEqual(action["token"], choice["token"])
        props.write_text(props.read_text() + "E:ID_PART_TABLE_TYPE=gpt\n")
        self.assertNotIn("actions", self.with_actions()[0])
        props.write_text(props.read_text().split("E:ID_PART_TABLE_TYPE")[0])
        self.partition(drive, "sdb1", "8:17")
        self.assertNotIn("actions", self.with_actions()[0])

    def test_identity_tracks_replacement_geometry_mount_and_private_ids(self):
        disk = self.data_disk()
        part = self.data_partition(disk, "8:17")
        props = self.udev / "b8:17"
        token = self.with_actions()[0]["actions"][0]["token"]
        for path, replacement in ((disk / "diskseq", "55"), (disk / "size", "9000"),
                                  (part / "size", "1700"), (part / "start", "2049"),
                                  (props, props.read_text().replace("private-filesystem", "reformatted")),
                                  (props, props.read_text().replace("private-partition", "repartitioned"))):
            previous = path.read_text()
            path.write_text(replacement)
            self.assertNotEqual(token, self.with_actions()[0]["actions"][0]["token"])
            path.write_text(previous)
        mount = ("8:17", "/dev/sdb1", 0, "/mnt/Data", True)
        volume = dict(path=mount[3], fs="ext4", home=False, root=False)
        original = self.with_actions([mount + ("70",)], [volume])[0]["actions"][0]
        remounted = self.with_actions([mount + ("71",)], [volume])[0]["actions"][0]
        self.assertNotEqual(original["token"], remounted["token"])
        self.assertNotEqual(token, original["token"])

    def test_no_actions_for_ambiguous_or_system_mounts(self):
        self.data_partition(self.data_disk(), "8:17")
        mount = ("8:17", "/dev/sdb1", 0, "/mnt/Data", True, 32)
        volume = dict(path=mount[3], fs="ext4", home=False, root=False)

        def refused(links, views):
            self.assertNotIn("actions", self.with_actions(links, views)[0], links)

        for path in ("/", "/home", "/boot", "/boot/efi", "/usr", "/media", "/run/media/example",
                     "/mnt/../home", "/mnt//Data", "/mnt/./Data", "/mnt-similar", "/mnt/Data\n"):
            refused([mount[:3] + (path,)], [dict(volume, path=path)])
        for changes in (dict(home=True), dict(root=True), dict(fs="fuseblk"), dict(path="/mnt/moved")):
            refused([mount], [dict(volume, **changes)])
        refused([mount], [])
        refused([mount[:4] + (False,)], [volume])
        refused([mount[:5] + (None,)], [volume])
        for other in (mount, ("8:17", "/dev/sdb1", 0, "/home"),
                      ("8:33", "/dev/sdc1", 0, "/media/alias"),
                      ("8:33", "/dev/sdc1", 1, "/mnt/Data"),
                      ("0:13", "tmpfs", None, "/mnt/Data/hidden"),
                      ("8:33", "/dev/sdc1", 1, "/mnt")):
            refused([mount, other], [volume])
        for other in (("0:33", "/dev/sdb1"), ("8:17", "/dev/other"), ("0:38", "/dev/sdb"),
                      ("0:41", "/dev/disk/by-uuid/private-filesystem-1"),
                      ("0:42", "PARTUUID=private-partition-1"),
                      ("8:17", "/dev/sdb1")):
            refused([other + (None, "/mnt/Data")], [])
        # A different disk sharing the same initial path letters is unrelated.
        other = ("8:33", "/dev/sdc1", 1, "/mnt/Database")
        self.assertEqual(self.with_actions([mount, other], [volume])[0]["actions"][0]["op"], "unmount")

    def test_overlap_and_alias_block_only_unsafe_actions(self):
        disk = self.data_disk()
        self.data_partition(disk, "8:17")
        two = self.data_partition(disk, "8:18", 2)
        with (self.udev / "b8:17").open("a") as db:
            db.write("S:disk/by-label/Data\n")
        alias = ("0:81", "/dev/disk/by-label/Data", None, "/mnt/Data")
        choice, = self.with_actions([alias])[0]["actions"]
        self.assertEqual((choice["op"], choice["name"]), ("mount", "sdb2"))
        (two / "start").write_text("3000")
        self.assertNotIn("actions", self.with_actions([alias])[0])
        self.assertNotIn("actions", self.with_actions()[0])

    def test_strict_kernel_names(self):
        disk = self.data_disk("sdb-not-a-drive")
        self.data_partition(disk, "8:17")
        self.assertNotIn("actions", self.with_actions()[0])

    def test_reject_stale_ignored_or_non_data_metadata(self):
        disk = self.data_disk()
        part = self.data_partition(disk, "8:17")
        props = self.udev / "b8:17"
        identity = props.read_text()
        for key, value in (
                ("ID_PART_ENTRY_TYPE", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
                ("ID_PART_ENTRY_TYPE", "0xef"), ("ID_PART_ENTRY_FLAGS", "0x80"),
                ("ID_PART_ENTRY_DISK", "8:32"), ("ID_PART_ENTRY_NUMBER", "2"),
                ("ID_PART_ENTRY_OFFSET", "55"), ("ID_PART_ENTRY_SIZE", "3"),
                ("ID_FS_TYPE", "crypto_LUKS"), ("ID_FS_TYPE", "btrfs"), ("ID_FS_TYPE", "swap"),
                ("ID_FS_TYPE", "linux_raid_member"), ("ID_FS_USAGE", "raid"), ("DISKSEQ", "9"),
                ("UDISKS_IGNORE", "1"), ("UDISKS_SYSTEM", "true")):
            props.write_text(identity + f"E:{key}={value}\n")
            self.assertNotIn("actions", self.with_actions()[0], key)
        for missing in ("ID_FS_TYPE", "ID_FS_USAGE", "ID_PART_ENTRY_TYPE", "UUID"):
            props.write_text("\n".join(line for line in identity.splitlines() if missing not in line))
            self.assertNotIn("actions", self.with_actions()[0], missing)
        props.write_text(identity)
        for path, value in ((disk / "diskseq", "0"), (disk / "dev", "0:0"), (part / "dev", "8:16"),
                            (part / "partition", "2"), (part / "size", "0"), (part / "start", "9000")):
            previous = path.read_text()
            path.write_text(value)
            self.assertNotIn("actions", self.with_actions()[0])
            path.write_text(previous)
        for node in (disk, part):
            (node / "holders/dm-0").mkdir()
            self.assertNotIn("actions", self.with_actions()[0])
            (node / "holders/dm-0").rmdir()
            (node / "holders").rmdir()
            self.assertNotIn("actions", self.with_actions()[0])
            (node / "holders").mkdir()
        self.stack("dm-1", "253:1", part)
        self.assertNotIn("actions", self.with_actions()[0])

    def test_whole_disk_and_partitions(self):
        disk = self.disk("nvme0n1", "259:0")
        (disk / "device/model").write_text(" Example    SSD \n")
        (disk / "queue").mkdir()
        (disk / "queue/logical_block_size").write_text("4096")
        self.partition(disk, "nvme0n1p1", "259:1")
        self.partition(disk, "nvme0n1p2", "259:2")
        self.disk("sda", "8:0")
        rows = self.rows([("259:1", "/dev/disk/by-label/startup", 1),
                          ("259:2", "/dev/root", 0), ("259:2", "/dev/nvme0n1p2", 0),
                          ("8:0", "/dev/sda", 2)])
        self.assertEqual(rows, [
            dict(name="nvme0n1", size=1024000, model="Example SSD", usb=False, state="mounted", volumes=[0, 1]),
            dict(name="sda", size=1024000, model="", usb=False, state="mounted", volumes=[2])])

    def test_usb_and_missing_udev(self):
        drive = self.disk("sdb", "8:16")
        (drive / "removable").write_text("0")
        (self.udev / "b8:16").write_text("E:ID_BUS=usb\nE:ID_SERIAL=private\nE:ID_MODEL=Pocket_SSD\n")
        row, = self.rows([])
        self.assertEqual(row, dict(name="sdb", size=1024000, model="Pocket SSD", usb=True,
                                   state="unmounted", volumes=[]))
        target = self.sys / "devices/pci/usb8/8-2/block/sdb"
        target.parent.mkdir(parents=True)
        drive.rename(target)
        drive.symlink_to(target)
        row, = inventory([], sys=self.sys, udev=None)
        self.assertTrue(row["usb"])
        self.assertEqual(row["model"], "")

    def test_recover_truncated_model_without_losing_punctuation(self):
        a = self.disk("sda", "8:0")
        b = self.disk("sdb", "8:16")
        (a / "device/model").write_text("Example SSD 800")
        (b / "device/model").write_text("Example_BLACK X200")
        (self.udev / "b8:0").write_text("E:ID_MODEL=Example_SSD_800_PLUS_1TB\n")
        (self.udev / "b8:16").write_text("E:ID_MODEL=Example_BLACK_X200\n")
        self.assertEqual([r["model"] for r in self.rows([])], ["Example SSD 800 PLUS 1TB", "Example_BLACK X200"])
        (self.udev / "b8:0").write_text("E:ID_MODEL=USB_external_adapter\n")
        self.assertEqual(self.rows([])[0]["model"], "Example SSD 800")

    def test_luks_with_efi_then_mapper_and_lvm(self):
        disk = self.disk("nvme1n1", "259:3")
        self.partition(disk, "nvme1n1p1", "259:4")
        data = self.partition(disk, "nvme1n1p2", "259:5")
        (self.udev / "b259:4").write_text("E:ID_FS_TYPE=vfat\n")
        (self.udev / "b259:5").write_text("E:ID_FS_TYPE=crypto_LUKS\n")
        self.assertEqual(self.rows([])[0]["state"], "locked")
        self.assertEqual(self.rows(None)[0]["state"], "unavailable")
        (data / "holders/missing").mkdir(parents=True)
        self.assertEqual(self.rows([])[0]["state"], "unavailable")
        (data / "holders/missing").rmdir()
        crypt = self.stack("dm-0", "253:0", data)
        self.assertEqual(self.rows([])[0]["state"], "unavailable")
        system = self.stack("dm-1", "253:1", crypt)
        (system / "dm").mkdir()
        (system / "dm/name").write_text("system\n")
        row, = self.rows([("0:39", "/dev/mapper/system", 0), ("0:42", "/dev/dm-1", 0),
                          ("259:4", "/dev/nvme1n1p1", 1)])
        self.assertEqual((row["state"], row["volumes"]), ("mounted", [0, 1]))

    def test_multidevice_filesystems(self):
        a = self.partition(self.disk("sda", "8:0"), "sda1", "8:1")
        b = self.partition(self.disk("sdb", "8:16"), "sdb1", "8:17")
        md = self.stack("md127", "9:127", a, b)
        self.partition(md, "md127p1", "259:1")
        rows = self.rows([("259:1", "/dev/md127p1", 2)])
        self.assertEqual([(r["name"], r["volumes"]) for r in rows], [("sda", [2]), ("sdb", [2])])
        devices = self.sys / "fs/btrfs/sample/devices"
        devices.mkdir(parents=True)
        for path in (a, b):
            (devices / path.name).symlink_to(path)
        rows = self.rows([("0:42", "/dev/sda1", 0), ("0:44", "/dev/sdb1", 0)])
        self.assertEqual([(r["name"], r["volumes"]) for r in rows], [("sda", [0]), ("sdb", [0])])
        self.assertTrue(all(r["state"] == "unavailable" for r in self.rows([])))

    def test_unknown_is_not_unmounted(self):
        disk = self.disk("sda", "8:0")
        self.assertEqual(self.rows(None)[0]["state"], "unavailable")
        self.assertEqual(self.rows([("0:30", "/dev/sda", None)])[0]["state"], "unavailable")
        self.assertEqual(self.rows([("0:30", "/dev/../dev/sda", 1)])[0]["state"], "unmounted")
        (disk / "dev").write_text("../../other")
        self.assertEqual(self.rows([])[0]["state"], "unavailable")
        (disk / "dev").write_text("8:0")
        (disk / "size").unlink()
        row, = self.rows([])
        self.assertIsNone(row["size"])
        self.assertEqual(row["state"], "unavailable")

    def test_hotplug_and_many_disks(self):
        for i, letter in enumerate("abcdefghijkl"):
            self.disk("sd" + letter, f"8:{16 * i}")
        rows = self.rows([("8:176", "/dev/sdl", 11)])
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[-1]["volumes"], [11])
        (self.block / "sdl").rename(self.sys / "disconnected")
        self.assertEqual(len(self.rows([])), 11)
        self.disk("sdl", "8:176", 1000)
        replacement = self.rows([])[-1]
        self.assertEqual((replacement["size"], replacement["volumes"]), (512000, []))

    def test_skip_virtual_devices_empty_readers_and_cycles(self):
        self.assertEqual(self.rows([]), [])
        self.disk("sda", "8:0", 0)
        for n, name in enumerate(("zram0", "loop0", "ram0", "nbd0", "mmcblk0boot1", "md0")):
            self.disk(name, f"1:{n}")
        self.stack("dm-0", "253:0", self.block / "dm-1")
        self.stack("dm-1", "253:1", self.block / "dm-0")
        self.assertEqual(self.rows([("253:0", "/dev/dm-0", 0)]), [])


if __name__ == "__main__":
    unittest.main()
