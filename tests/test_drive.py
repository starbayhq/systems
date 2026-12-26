"""Synthetic metadata only. Never call a disk service from these tests."""
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import drive


class DriveTest(unittest.TestCase):
    def setUp(self):
        self.command = self.enterContext(patch.object(drive.subprocess, "run"))
        self.runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=self.runtime))
        self.token = "a" * 64
        self.action = dict(op="mount", name="sdb2", token=self.token, size=4096, fs="exfat", volume=None)
        self.probe = self.enterContext(patch.object(drive, "Volumes")).return_value
        self.probe.devices = [{"actions": [self.action]}]
        self.probe.sample.return_value = [{"path": "/run/media/test/Photos"}]
        self.block = dict(DeviceNumber=2066, Device=list(b"/dev/sdb2\0"), Size=4096, IdUsage="filesystem",
                          IdType="exfat", HintIgnore=False, Configuration=[])
        # Do not replace os.stat for other modules (including tempfile).
        self.os = self.enterContext(patch.object(drive, "os", wraps=os))
        for name in ("environ", "O_WRONLY", "O_CREAT", "O_NOFOLLOW", "O_NONBLOCK"):
            setattr(self.os, name, getattr(os, name))
        self.os.stat.return_value = SimpleNamespace(st_rdev=2066, st_mode=stat.S_IFBLK)

    def replies(self, points=None, error=None):
        def data(value):
            return SimpleNamespace(stdout=json.dumps({"data": value}).encode())
        self.command.reset_mock()
        self.command.side_effect = [
            data([{k: {"data": v} for k, v in self.block.items()}]), data(points or []),
            error or SimpleNamespace(returncode=0)]

    def test_checked_request_and_no_force(self):
        self.replies()
        self.assertEqual(drive.run("mount", self.token), "storage.mounted")
        self.assertEqual(self.probe.sample.call_count, 2)
        self.action.update(op="unmount", volume=0)
        self.replies([list(b"/run/media/test/Photos\0")])
        self.assertEqual(drive.run("unmount", self.token), "storage.unmountedDone")
        args, kwargs = self.command.call_args
        self.assertEqual(args[0], ["/usr/bin/gdbus", "call", "--system", "--interactive", "--timeout", "120", "--dest",
                                   "org.freedesktop.UDisks2", "--object-path",
                                   "/org/freedesktop/UDisks2/block_devices/sdb2", "--method",
                                   "org.freedesktop.UDisks2.Filesystem.Unmount", "{}"])
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)

    def test_unknown_stale_or_ambiguous_request(self):
        for op, token in (("force", self.token), ("mount", "/dev/sdb2"),
                          ("unmount", self.token), ("mount", "b"*64)):
            self.assertEqual(drive.run(op, token), "storage.changed")
        self.probe.devices *= 2
        self.assertEqual(drive.run("mount", self.token), "storage.changed")
        self.command.assert_not_called()

    def test_mount_changed_during_preflight(self):
        self.replies()
        with patch.object(drive, "_selected", side_effect=[(self.action, None), None]):
            self.assertEqual(drive.run("mount", self.token), "storage.changed")
        self.assertEqual(self.command.call_count, 2)

    def test_deny_configured_hidden_replaced_or_already_mounted(self):
        for key, value in [("Configuration", [["fstab", {}]]), ("HintIgnore", True), ("DeviceNumber", 42),
                           ("Device", list(b"/dev/sdb1\0")), ("Size", 8000), ("IdType", "ext4"),
                           ("IdUsage", "crypto")]:
            with patch.dict(self.block, {key:value}):
                self.replies()
                self.assertEqual(drive.run("mount", self.token), "storage.protected")
                self.assertEqual(self.command.call_count, 1)
        self.replies([list(b"/boot\0")])
        self.assertEqual(drive.run("mount", self.token), "storage.protected")
        self.assertEqual(self.command.call_count, 2)

    def test_busy_denied_cancelled_and_timeout_never_retry(self):
        for error, expected in (("DeviceBusy", "busy"), ("NotAuthorized", "denied"),
                                ("NotAuthorizedDismissed", "cancelled"), ("AlreadyMounted", "changed"),
                                ("Failed", "failed"), (None, "unknown")):
            msg = f"GDBus.Error:org.freedesktop.UDisks2.Error.{error}: private path"
            self.replies(error=SimpleNamespace(returncode=1, stderr=msg.encode()) if error
                         else subprocess.TimeoutExpired("gdbus", 125))
            self.assertEqual(drive.run("mount", self.token), "storage." + expected)
            self.assertEqual(self.command.call_count, 3)
        self.command.side_effect = FileNotFoundError()
        self.assertEqual(drive.run("mount", self.token), "storage.serviceUnavailable")

    def test_parallel_host_cannot_issue_a_second_request(self):
        with (Path(self.runtime) / "starbay-systems-drive.lock").open("wb") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertEqual(drive.run("mount", self.token), "storage.inProgress")
        self.command.assert_not_called()
