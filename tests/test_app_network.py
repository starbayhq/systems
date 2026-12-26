"""Synthetic kernel datagrams and private procfs. Never query real connections."""

import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import app_network as net
from engine import workloads


def message(body, *, family=2, kind=20, flags=2):
    return struct.pack("=IHHII", len(body) + 16, kind, flags, family, 123) + body


def done(family=2):
    return message(bytes(4), family=family, kind=3)


def record(inode=888, cookie=902, received=23, acked=19, *, family=2, uid=1000,
           state=1, length=240):
    base = bytearray(72)
    base[0:2] = bytes((family, state))
    base[8:24] = b"private-endpoint"
    struct.pack_into("=Q", base, 44, cookie)
    struct.pack_into("=II", base, 64, uid, inode)
    payload = bytearray(256)
    struct.pack_into("=QQ", payload, 120, acked, received)
    # A one-byte unknown attribute plus padding precedes TCP_INFO.
    data = struct.pack("=HHB3xHH", 5, 8, 3, length + 4, 2) + payload[:length]
    return message(base + data, family=family)


class DiagnosticsTest(unittest.TestCase):
    def channel(self, *chunks):
        channel = MagicMock()
        channel.__enter__.return_value = channel
        channel.recvmsg.side_effect = [(data, [], 0, (0, 0)) for data in chunks]
        return channel

    def test_kernel_only_multipart_request_and_uid_filter(self):
        channel = self.channel(record(uid=1001) + record(state=10),
                               record(received=2**45, acked=2**47), done())
        with patch.object(socket, "socket", return_value=channel) as create:
            result = net._family(socket.AF_INET, 1000)
        self.assertEqual(result, ({888: net._Counts(902, 2**45, 2**47)}, False))
        create.assert_called_once_with(socket.AF_NETLINK, socket.SOCK_DGRAM, 4)
        raw, destination = channel.sendto.call_args.args
        self.assertEqual(destination, (0, 0))
        self.assertEqual(struct.unpack_from("=IHHII", raw), (72, 20, 0x301, 2, 0))
        self.assertEqual(struct.unpack_from("=BBBBI", raw, 16), (2, 6, 2, 0, 2))
        channel.__exit__.assert_called_once()

    def test_ipv6_short_info_bad_cookie_and_missing_inode(self):
        rows = {}
        packet = (record(family=10, inode=1, length=128) + record(family=10, cookie=0)
                  + record(family=10, inode=0) + record(family=10, length=136) + done(10))
        self.assertEqual(net._messages(packet, 10, 1000, rows), (True, True))
        self.assertEqual(rows, {888: net._Counts(902, 23, 19)})

    def test_reject_malformed_interrupted_truncated_and_non_kernel_replies(self):
        for data in (record()[:-4], message(b"", kind=2), message(b"", kind=3, flags=0x12),
                     message(struct.pack("=i", -1), kind=3), done(10), b"short", bytes(32)):
            with self.assertRaises(ValueError):
                net._messages(data, 2, 1000, {})
        for flags, sender in ((socket.MSG_TRUNC, (0, 0)), (0, (42, 0))):
            channel = self.channel()
            channel.recvmsg.side_effect = [(record() + done(), [], flags, sender)]
            with patch.object(socket, "socket", return_value=channel), self.assertRaises(ValueError):
                net._family(2, 1000)

    def test_family_failure_does_not_destroy_valid_counts(self):
        reading = {1: net._Counts(7, 123, 456)}
        with patch.object(net, "_family", side_effect=[PermissionError(), (reading, False)]):
            self.assertEqual(net._snapshot(), (reading, True))
        with patch.object(net, "_family", side_effect=PermissionError()):
            self.assertEqual(net._snapshot(), (None, True))

    def test_ambiguous_inode_is_dropped_and_output_is_bounded(self):
        channel = self.channel(record(cookie=101) + record(cookie=102) + done())
        other = self.channel(done(10))
        with (patch.object(socket, "socket", side_effect=[channel, other]),
              patch.object(os, "getuid", return_value=1000)):
            self.assertEqual(net._snapshot(), ({}, True))
        rows = {}
        with patch.object(net, "_MAX_SOCKETS", 1):
            self.assertEqual(net._messages(record() + record(inode=100) + done(), 2, 1000, rows), (True, True))
            self.assertEqual(list(rows), [888])


class AppNetworkTest(unittest.TestCase):
    def setUp(self):
        self.proc = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.enterContext(patch.object(workloads, "_PROC", self.proc))
        # Keep synthetic status checks independent of the test runner's UID.
        client_os = SimpleNamespace(**vars(os))
        client_os.getuid = lambda: 1000
        self.enterContext(patch.object(workloads, "os", client_os))
        self.snapshot = self.enterContext(patch.object(net, "_snapshot"))
        self.network = net.AppNetwork()

    def task(self, pid, *inodes, name="worker", parent=1, start=10, uid=1000, scope="/user.slice"):
        directory = self.proc / str(pid)
        descriptors = directory / "fd"
        descriptors.mkdir(parents=True, exist_ok=True)
        fields = [0] * 22
        fields[0], fields[1], fields[17], fields[19] = "S", parent, 1, start
        (directory / "stat").write_text(f"{pid} ({name}) " + " ".join(map(str, fields)))
        (directory / "status").write_text(f"Pid:\t{pid}\nUid:" + f"\t{uid}" * 4 + "\n")
        (directory / "cgroup").write_text("0::" + scope + "\n")
        for fd, inode in enumerate(inodes, 3):
            link = descriptors / str(fd)
            link.unlink(missing_ok=True)
            link.symlink_to(f"socket:[{inode}]")
        return descriptors

    def tick(self, now, readings, windows=None, partial=False):
        self.snapshot.return_value = ({i: net._Counts(*counts) for i, counts in readings.items()}, partial)
        return self.network.sample(now, windows)

    def test_partial_baseline_marks_only_the_dependent_interval(self):
        complete = {3: net._Counts(77, 100, 200)}
        self.snapshot.side_effect = [({}, True), (complete, False), (complete, False)]
        self.assertTrue(self.network.sample(1)["warming"])
        self.assertTrue(self.network.sample(2)["partial"])
        self.assertFalse(self.network.sample(3)["partial"])
        self.network.clear()
        self.assertFalse(self.network._partial)

    def test_warmup_idle_new_flows_reset_and_unavailable_do_not_scan(self):
        with patch.object(net, "_find") as scan:
            initial = {1: (6, 80, 30)}
            self.assertTrue(self.tick(0, initial)["warming"])
            idle = self.tick(2, initial)
            self.assertEqual(idle, dict(available=True, partial=False, rows=[], total=0,
                                        flows=1, warming=False))
            reset = self.tick(4, {1: (6, 79, 200)})
            self.assertTrue(reset["partial"])
            self.assertEqual(reset["flows"], 0)
            self.assertEqual(self.tick(6, {1: (7, 500, 600), 2: (8, 40, 30)})["flows"], 0)
            self.assertEqual(self.tick(7, {})["rows"], [])
            self.assertTrue(self.tick(7, initial)["warming"])
            self.snapshot.return_value = None, True
            self.assertFalse(self.network.sample(9)["available"])
            self.assertTrue(self.tick(10, initial)["warming"])
            self.network.clear()
            self.assertTrue(self.tick(11, initial)["warming"])
            scan.assert_not_called()

    def test_parent_scope_grouping_and_private_output(self):
        scope = "/user.slice/app-example-browser-1234.scope"
        self.task(20, 105, 105, scope=scope)
        self.task(21, 106, parent=20)
        self.task(22, 107, scope=scope)
        self.task(23, 108, name="sync-agent")
        windows = [dict(pid=20, app="org.example.Browser", title="private-title")]
        self.tick(1, {i: (i, 300, 5) for i in range(105, 109)})
        result = self.tick(3, {105: (105, 500, 5), 106: (106, 500, 205), 107: (107, 300, 25),
                               108: (108, 320, 25)}, windows)
        self.assertEqual(result, dict(available=True, warming=False, partial=False, flows=4, total=2, rows=[
            dict(name="Browser", download=200, upload=110), dict(name="Sync Agent", download=10, upload=10)]))
        self.assertNotIn("private", json.dumps(result))

    def test_shared_unreadable_or_wrong_user_is_never_charged(self):
        self.task(25, 1)
        self.task(26, 1)
        self.task(27, 2, uid=1001)
        self.task(28, 4, name="player")
        self.tick(1, {i: (i, 0, 0) for i in range(1, 5)})
        report = self.tick(2, {i: (i, 80, 20) for i in range(1, 5)})
        self.assertTrue(report["partial"])
        self.assertEqual(report["rows"], [dict(name="player", download=80, upload=20)])

    def test_recheck_hint_before_charging_reused_pid_or_descriptor(self):
        for change in ("pid", "descriptor", "executable"):
            with self.subTest(change=change), patch.object(net, "_find", wraps=net._find) as scan:
                self.network.clear()
                self.task(31, 10)
                self.tick(1, {10: (4, 100, 100)})
                self.assertEqual(self.tick(2, {10: (4, 110, 110)})["total"], 1)
                self.assertEqual(self.tick(3, {10: (4, 110, 140)})["total"], 1)
                if change == "pid":
                    self.task(31, 10, start=44)
                elif change == "descriptor":
                    self.task(31, 12)
                else:
                    self.task(31, 10, name="new")
                report = self.tick(4, {10: (4, 4000, 2000)})
                self.assertEqual(report["rows"], [])
                self.assertTrue(report["partial"])
                self.assertEqual(scan.call_count, 1)

    def test_pid_change_during_descriptor_verification_is_skipped(self):
        read = workloads._read_process
        self.task(32, 12)
        self.tick(1, {12: (8, 10, 20)})

        def replace(pid, **options):
            if not options.get("scope"):
                self.task(pid, 12, start=52)
            return read(pid, **options)

        with patch.object(workloads, "_read_process", side_effect=replace):
            report = self.tick(2, {12: (8, 30, 40)})
        self.assertEqual(report["rows"], [])
        self.assertTrue(report["partial"])

    def test_owner_cache_expires_to_discover_new_sharing(self):
        self.task(32, 12)
        self.tick(1, {12: (8, 10, 20)})
        self.assertEqual(self.tick(2, {12: (8, 20, 30)})["total"], 1)
        self.task(33, 12)
        report = self.tick(12, {12: (8, 30, 40)})
        self.assertTrue(report["partial"])
        self.assertEqual(report["rows"], [])

    def test_limits_and_sorting(self):
        for pid in range(40, 52):
            self.task(pid, pid, name=f"viewer{pid}")
        baseline = {i: (i, 0, 0) for i in range(40, 52)}
        self.tick(1, baseline)
        readings = {i: (i, 2, i) for i in baseline}
        report = self.tick(2, readings)
        self.assertEqual((len(report["rows"]), report["total"]), (8, 12))
        self.assertEqual(report["rows"][0]["name"], "viewer51")
        self.network.clear()
        self.tick(3, baseline)
        with patch.object(net, "_MAX_ACTIVE", 2):
            report = self.tick(4, readings)
        self.assertEqual(report["total"], 2)
        self.assertTrue(report["partial"])
        self.assertEqual(net._find({1}, 0), ({}, True))
        with patch.object(net, "_MAX_FDS", 1):
            self.assertTrue(net._find(set(baseline), float("inf"))[1])
