"""Synthetic Linux procfs and cgroup files, with all signalling mocked."""

import errno
import os
from pathlib import Path
import resource
import signal
import struct
import sys
import tempfile
import unittest
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import workloads as jobs


class WorkloadTests(unittest.TestCase):
    def test_standalone_window_label(self):
        self.assertEqual(jobs._app_label("starbay.systems"), "Systems")
        self.assertEqual(jobs._app_label("starbay.systems.desktop"), "Systems")

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.proc = root / "proc"
        self.cg = root / "cgroup"
        self.proc.mkdir()
        self.self_status = self.proc / "self/status"
        self.self_status.parent.mkdir()
        self.self_status.write_text("NSpid:\t999\n")
        self.enterContext(patch.multiple(jobs, _PROC=self.proc, _CGROUP=self.cg, _HAS_PIDFD=True,
                                         _user=lambda uid: f"user{uid}"))
        self.enterContext(patch.object(os, "getuid", return_value=1000))
        self.enterContext(patch.object(os, "getpid", return_value=999))
        self.open_pid = self.enterContext(patch.object(os, "pidfd_open", return_value=123456))
        self.send = self.enterContext(patch.object(signal, "pidfd_send_signal"))
        self.host(1000)
        self.jobs = jobs.Workloads()

    def host(self, ticks):
        (self.proc / "stat").write_text(f"cpu  {ticks} 0 0 0 0 0 0 0 {ticks} 0\n")
        (self.proc / "uptime").write_text("200.00 500.00\n")

    def task(self, pid, name="worker", uid=1000, parent=1, start=None, ticks=100,
             disk=10, group="/user.slice", pages=4, flags=0):
        folder = self.proc / str(pid)
        folder.mkdir(exist_ok=True)
        fields = [0] * 50  # Include the fields after RSS, as on Linux.
        fields[0:2] = ["S", parent]
        fields[6] = flags
        fields[11:13] = [ticks, 5]
        fields[17], fields[19], fields[21] = 3, start or jobs._HZ, pages
        (folder / "stat").write_text(f"{pid} ({name}) " + " ".join(map(str, fields)) + "\n")
        (folder / "status").write_text(f"Pid:\t{pid}\nUid:" + f"\t{uid}" * 4 + "\n")
        (folder / "cgroup").write_text(f"0::{group}\n")
        if disk is not None:
            (folder / "io").write_text(f"read_bytes: {disk}\nwrite_bytes: {disk}\n")
        return folder

    def enable_reader(self, *, limit=8):
        # Stand in for a pidfd with an ordinary disposable descriptor. Never
        # open a real pidfd or send a signal in these tests.
        self.open_pid.side_effect = lambda pid: os.open(self.proc / str(pid), os.O_DIRECTORY)
        self.jobs._capacity = limit
        self.addCleanup(self.jobs.clear)
        return self.enterContext(patch.object(jobs.process_reader.fcntl, "ioctl"))

    @staticmethod
    def info(pid, *, mask=7, group=0, uids=(1000,) * 4, tgid=None):
        # The UAPI interleaves user and group IDs. Make every GID distinct.
        real, effective, saved, fs = uids
        return struct.pack("=QQ11Ii", mask, group, pid, pid if tgid is None else tgid, 1,
                           real, 10, effective, 11, saved, 12, fs, 13, 0)

    def test_reader_rechecks_credentials_io_and_stat_when_task_is_idle(self):
        folder = self.task(20, "a ) task", start=10)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        with patch.object(jobs.process_reader, "Stat", wraps=jobs.process_reader.Stat) as parse:
            first, = self.jobs.poll(1, {})["rows"]
            self.assertTrue(first["canEnd"])
            self.assertEqual(first["name"], "a ) task")
            # The stat bytes stay identical across a credential and disk change.
            ioctl.return_value = self.info(20, uids=(1000, 1000, 1000, 0))
            (folder / "io").write_text("read_bytes: 30\nwrite_bytes: 40\n")
            self.host(1200)
            second, = self.jobs.poll(3, {})["rows"]
            self.assertEqual((second["io"], second["cpu"]), (25, 0))
            self.assertFalse(second["canEnd"])
            self.assertEqual(self.jobs.view(dict(mine=True))["count"], 0)
            self.assertEqual((parse.call_count, ioctl.call_count, self.open_pid.call_count), (1, 2, 1))
            ioctl.return_value = self.info(20, mask=3)
            self.task(20, "renamed", start=10, ticks=150, flags=0x200000)
            self.host(1400)
            changed, = self.jobs.poll(5, {})["rows"]
            self.assertEqual((changed["name"], changed["cpu"], changed["canEnd"]), ("renamed", 25, False))
            # The cached fields must still exclude an idle kernel thread.
            self.assertFalse(self.jobs.poll(7, {})["rows"][0]["canEnd"])
            self.assertEqual(parse.call_count, 2)

    def test_unchanged_records_recalculate_rates_and_ownership(self):
        self.task(20, start=1)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        self.jobs.poll(1, {})
        self.task(20, start=1, ticks=150, disk=30)
        self.host(1200)
        busy, = self.jobs.poll(3, {})["rows"]
        record = self.jobs._processes[20]
        self.host(1400)
        idle, = self.jobs.poll(5, {})["rows"]
        self.assertIs(self.jobs._processes[20], record)
        self.assertEqual((busy["cpu"], busy["io"]), (25, 20))
        self.assertEqual((idle["cpu"], idle["io"]), (0, 0))
        repeated, = self.jobs.poll(5, {})["rows"]
        self.assertEqual((repeated["cpu"], repeated["io"]), (None, None))
        self.host(1600)
        self.assertEqual(self.jobs.poll(7, {})["rows"][0]["cpu"], 0)
        (self.proc / "stat").unlink()
        missing, = self.jobs.poll(9, {})["rows"]
        self.assertEqual((missing["cpu"], missing["io"]), (None, 0))

        # Only the saved UID changes. All proc files still match exactly.
        ioctl.return_value = self.info(20, uids=(1000, 1000, 0, 1000))
        self.assertFalse(self.jobs.poll(11, {})["rows"][0]["canEnd"])
        self.assertEqual(self.jobs.signal("20:1", False), "denied")
        ioctl.return_value = self.info(20)
        self.assertTrue(self.jobs.poll(13, {})["rows"][0]["canEnd"])
        self.send.assert_not_called()

    def test_unchanged_task_can_enter_and_leave_the_protected_ancestry(self):
        self.task(20, start=1)
        ioctl = self.enable_reader()

        def info(fd, *_):
            pid = next(pid for pid, reader in self.jobs._readers.items() if reader.pidfd == fd)
            return self.info(pid)

        ioctl.side_effect = info
        for now, parent in enumerate((1, 20, 1)):
            self.task(999, "monitor", parent=parent)
            result = self.jobs.poll(now, dict(selected="20:1"))
            self.assertEqual(result["detail"]["canEnd"], parent != 20)
            if parent == 20:
                self.assertEqual(self.jobs.signal("20:1", False), "denied")
        self.send.assert_not_called()

    def test_reader_unchanged_io_needs_fresh_read_and_valid_baseline(self):
        folder = self.task(20, uid=1234, disk=30)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20, uids=(1234,) * 4)
        with (patch.object(os, "access", side_effect=(True, True, False, True, True, True, True)),
              patch.object(jobs, "_io_bytes", wraps=jobs._io_bytes) as parse):
            self.jobs.poll(1, {})
            self.assertEqual(self.jobs.poll(2, {})["rows"][0]["io"], 0)
            self.assertEqual(parse.call_count, 1)
            self.assertIsNone(self.jobs.poll(3, {})["rows"][0]["io"])
            self.assertIsNone(self.jobs.poll(4, {})["rows"][0]["io"])
            self.assertEqual(self.jobs._processes[20].disk, 60)
            (folder / "io").write_text("read_bytes: 0\ncancelled_write_bytes: 20\n")
            self.assertIsNone(self.jobs.poll(5, {})["rows"][0]["io"])
            self.task(20, uid=1234, disk=30)
            self.assertIsNone(self.jobs.poll(6, {})["rows"][0]["io"])
            self.task(20, uid=1234, disk=40)
            self.assertEqual(self.jobs.poll(8, {})["rows"][0]["io"], 10)
            self.assertEqual(ioctl.call_count, 7)
            self.assertEqual(parse.call_count, 5)

    def test_reader_rechecks_caller_and_validated_identity_on_exact_stat_match(self):
        self.task(20, uid=1001)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        self.assertTrue(self.jobs.poll(1, {})["rows"][0]["canEnd"])
        with patch.object(os, "getuid", return_value=1001):
            self.assertFalse(self.jobs.poll(2, {})["rows"][0]["canEnd"])
        self.assertTrue(self.jobs.poll(3, {})["rows"][0]["canEnd"])
        ioctl.return_value = self.info(20, tgid=21)
        row, = self.jobs.poll(4, {})["rows"]
        self.assertEqual((row["uid"], row["canEnd"]), (1001, False))
        self.assertFalse(self.jobs._readers)
        self.assertEqual(ioctl.call_count, 4)
        self.send.assert_not_called()

    def test_reader_validates_group_only_on_first_reuse(self):
        directory = self.cg / "shared"
        directory.mkdir(parents=True)
        ident = directory.stat().st_ino
        self.task(20, group="/shared")
        ioctl = self.enable_reader()

        def info(fd, *_):
            pid = next(pid for pid, reader in self.jobs._readers.items() if reader.pidfd == fd)
            return self.info(pid, group=ident)

        ioctl.side_effect = info
        with patch.object(os, "stat", wraps=os.stat) as lookup:
            self.jobs._sample(1)
            lookup.assert_not_called()
            for pid in (21, 22):
                self.task(pid, group="/shared")
            lookup.reset_mock()
            self.jobs._sample(2)
            lookup.assert_called_once_with(str(directory), follow_symlinks=False)
            self.assertEqual([p.cgroup for p in self.jobs._processes.values()], ["/shared"] * 3)

        # The path can change after the first lookup, before another
        # process with the same group ID needs it.
        original = jobs._cgroup

        def rename_after_read(fd, **options):
            path = original(fd, **options)
            if path == "/shared":
                directory.rename(self.cg / "moved")
                for pid in (20, 21, 22):
                    self.task(pid, group="/moved")
            return path

        with patch.object(jobs, "_cgroup", side_effect=rename_after_read) as read:
            self.jobs._sample(3)
            self.assertEqual(read.call_count, 2)
            self.assertEqual([p.cgroup for p in self.jobs._processes.values()], ["/shared", "/moved", "/moved"])
        self.jobs._sample(4)
        self.assertEqual([p.cgroup for p in self.jobs._processes.values()], ["/moved"] * 3)

    def test_reader_never_authorizes_a_signal_from_cached_credentials(self):
        folder = self.task(20)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        row, = self.jobs.poll(1, {})["rows"]
        self.assertTrue(row["canEnd"])
        (folder / "status").write_text("Pid: 20\nUid: 1000 1000 0 1000\n")
        self.assertEqual(self.jobs.signal(row["key"], False), "denied")
        self.assertEqual(self.open_pid.call_count, 2)
        ioctl.assert_called_once()
        self.send.assert_not_called()

    def test_reader_retries_recycled_pid_and_releases_departed_handles(self):
        folder = self.task(20, start=1)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        row, = self.jobs.poll(1, {})["rows"]
        old = self.jobs._readers[20]
        folder.rename(self.proc / "departed")
        folder = self.task(20, "new", start=2, ticks=400)
        self.host(1500)
        ioctl.side_effect = ProcessLookupError
        report = self.jobs.poll(3, {"selected": row["key"]})
        self.assertNotIn("detail", report)
        new, = report["rows"]
        self.assertEqual((new["key"], new["name"], new["cpu"], new["io"]), ("20:2", "new", None, None))
        self.assertEqual((old.directory, old.pidfd), (None, None))
        self.assertEqual(self.jobs.signal(row["key"], False), "missing")
        ioctl.side_effect = None
        self.jobs.poll(4, {})
        pinned = self.jobs._readers[20]
        folder.rename(self.proc / "gone")
        self.assertEqual(self.jobs.poll(5, {})["count"], 0)
        self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
        self.send.assert_not_called()

    def test_reader_falls_back_for_incomplete_or_wrong_identity(self):
        self.task(20, uid=1001)
        ioctl = self.enable_reader()
        for data in (self.info(20, mask=1), self.info(20, mask=2), self.info(21), self.info(20, tgid=21)):
            ioctl.return_value = data
            row, = self.jobs.poll(1, {})["rows"]
            self.assertEqual((row["uid"], row["canEnd"]), (1001, False))
            self.assertFalse(self.jobs._readers)
        self.send.assert_not_called()

    def test_reader_only_reuses_verified_group_paths_for_one_sample(self):
        group = self.cg / "same"
        group.mkdir(parents=True)
        for pid in (20, 21):
            self.task(pid, group="/same")
        ioctl = self.enable_reader()
        # Supply the matching identity for each file descriptor.
        ident = group.stat().st_ino

        def info(fd, *_):
            pid = next(pid for pid, reader in self.jobs._readers.items() if reader.pidfd == fd)
            return self.info(pid, group=ident)

        ioctl.side_effect = info
        with patch.object(jobs, "_file", wraps=jobs._file) as read:
            self.jobs.inspect(1)
            self.assertEqual([call.args[1] for call in read.call_args_list].count("cgroup"), 1)
            self.assertEqual([p.cgroup for p in self.jobs._processes.values()], ["/same", "/same"])
            # The underlying cgroup can be renamed while its kernel ID is stable.
            group.rename(self.cg / "renamed")
            for pid in (20, 21):
                self.task(pid, group="/renamed")
            self.jobs.inspect(3)
            self.assertEqual([p.cgroup for p in self.jobs._processes.values()], ["/renamed", "/renamed"])
            read.reset_mock()
            # A move between reads must not seed a path for the wrong ID.
            ident += 99999
            self.jobs.inspect(5)
            self.assertEqual([call.args[1] for call in read.call_args_list].count("cgroup"), 2)

    def test_reader_rechecks_foreign_io_and_drops_every_handle_on_clear(self):
        self.task(20, uid=1234, disk=30)
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20, uids=(1234,) * 4)
        with patch.object(os, "access", side_effect=(False, True, True)) as access:
            self.assertEqual(self.jobs.inspect(1)["count"], 1)
            pinned = self.jobs._readers[20]
            self.assertIsNone(self.jobs._processes[20].disk)
            self.assertEqual(self.jobs.inspect(3)["busiest"]["io"], [])
            self.assertEqual(self.jobs._processes[20].disk, 60)
            self.task(20, uid=1234, disk=40)
            self.assertEqual(self.jobs.inspect(5)["leaders"]["io"]["value"], 10)
            access.assert_called_with("io", os.R_OK, dir_fd=pinned.directory, effective_ids=True)
        self.jobs.clear()
        self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
        self.assertFalse(self.jobs._readers)

    def test_release_readers_keeps_frozen_rows_selection_and_rates(self):
        self.task(20, "writer", start=10)
        self.task(21, "helper", parent=20, start=11)
        ioctl = self.enable_reader()

        def info(fd, *_):
            pid = next(pid for pid, reader in self.jobs._readers.items() if reader.pidfd == fd)
            return self.info(pid)

        ioctl.side_effect = info
        query = dict(mode="processes", selected="21:11", frozen=True)
        self.jobs.poll(1, query)
        self.task(21, "helper", parent=20, start=11, ticks=160, disk=30)
        self.host(1200)
        frozen = self.jobs.poll(3, query)
        self.assertEqual((frozen["detail"]["cpu"], frozen["detail"]["io"]), (30, 20))
        handles = list(self.jobs._readers.values())
        self.jobs.release_readers()
        self.jobs.release_readers()
        self.assertTrue(all(item.pidfd is item.directory is None for item in handles))
        self.assertFalse(self.jobs._readers)
        self.task(21, "replacement", parent=20, start=12)
        with (patch.object(jobs, "_file", side_effect=AssertionError),
              patch.object(jobs, "_snapshot", side_effect=AssertionError)):
            self.assertEqual(self.jobs.view(query), frozen)
            filtered = self.jobs.view(dict(query, search="helper"))
            self.assertEqual(filtered["count"], 1)
            self.assertEqual(filtered["detail"]["key"], "21:11")
        self.assertNotIn("detail", self.jobs.poll(5, query))
        self.send.assert_not_called()

    def test_reader_budget_and_exhaustion_do_not_limit_coverage(self):
        for pid in (20, 21, 22):
            self.task(pid)
        ioctl = self.enable_reader(limit=1)
        ioctl.side_effect = lambda fd, *_: self.info(next(iter(self.jobs._readers)))
        self.assertEqual(self.jobs.poll(1, {})["count"], 3)
        self.assertEqual(len(self.jobs._readers), 1)
        pinned, = self.jobs._readers.values()
        self.jobs._capacity = 3
        self.open_pid.side_effect = OSError(errno.EMFILE, "limit")
        self.assertEqual(self.jobs.inspect(3)["count"], 3)
        self.assertFalse(self.jobs._readers)
        self.assertIsNone(self.jobs._capacity)
        self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
        self.assertEqual(self.jobs.signal("20:100", False), "missing")

    def test_temporary_reader_shares_one_verified_group_and_rechecks_permissions(self):
        group = self.cg / "shared"
        group.mkdir(parents=True)
        ident = group.stat().st_ino
        self.task(20, group="/shared")
        ioctl = self.enable_reader(limit=1)
        ioctl.return_value = self.info(20, group=ident)
        self.jobs._sample(1)
        pinned = self.jobs._readers[20]
        self.task(21, group="/shared")
        other = self.info(21, group=ident)
        ioctl.side_effect = lambda fd, *_: ioctl.return_value if fd == pinned.pidfd else other
        with (patch.object(jobs, "_file", wraps=jobs._file) as read,
              patch.object(jobs, "_read_pinned", wraps=jobs._read_pinned) as sample):
            self.jobs._sample(2)
            files = [call.args[1] for call in read.call_args_list]
            self.assertEqual((files.count("status"), files.count("cgroup")), (0, 1))
            self.assertEqual(self.jobs._processes[21].cgroup, "/shared")
            other = self.info(21, group=ident, uids=(1234,) * 4)
            with patch.object(os, "access", return_value=False):
                self.jobs._sample(3, group_uid=1000)
            task = self.jobs._processes[21]
            self.assertEqual((task.uid, task.owned, task.disk, task.cgroup), (1234, False, None, ""))
            temporary = [call.args[1] for call in sample.call_args_list if call.args[0] == 21]
            self.assertEqual(len(temporary), 2)
            self.assertTrue(all(item.directory is item.pidfd is None for item in temporary))
        self.assertEqual(self.jobs._readers, {20: pinned})

    def test_temporary_reader_reopens_proc_on_denied_identity(self):
        self.task(20)
        ioctl = self.enable_reader(limit=1)
        ioctl.return_value = self.info(20)
        self.jobs._sample(1)
        pinned = self.jobs._readers[20]
        old = self.task(21, start=1)

        def denied(fd, *_):
            if fd == pinned.pidfd:
                return self.info(20)
            old.rename(self.proc / "gone")
            self.task(21, start=2, uid=1234)
            raise PermissionError

        ioctl.side_effect = denied
        with patch.object(jobs, "_read_pinned", wraps=jobs._read_pinned) as sample:
            self.jobs._sample(2)
            reader, = [call.args[1] for call in sample.call_args_list if call.args[0] == 21]
            self.assertEqual((reader.directory, reader.pidfd), (None, None))
        task = self.jobs._processes[21]
        self.assertEqual((task.start, task.uid, task.owned), (2, 1234, False))
        self.assertEqual(self.jobs._readers, {20: pinned})

    def test_temporary_reader_retries_even_optional_files_on_exhaustion(self):
        self.task(20)
        self.task(21)
        ioctl = self.enable_reader(limit=1)
        read = jobs._file

        def exhausted(directory, name):
            if name == target and self.jobs._readers and directory != self.jobs._readers[20].directory:
                raise OSError(errno.EMFILE, "limit")
            return read(directory, name)

        with (patch.object(os, "listdir", return_value=[b"20", b"21"]),
              patch.object(jobs, "_file", side_effect=exhausted)):
            for target in (b"io", "cgroup"):
                with self.subTest(target=target):
                    self.jobs._capacity = 1
                    ioctl.side_effect = [self.info(20), self.info(21)]
                    self.jobs._sample(1)
                    self.assertIsNone(self.jobs._capacity)
                    self.assertFalse(self.jobs._readers)
                    task = self.jobs._processes[21]
                    self.assertEqual((task.disk, task.cgroup), (20, "/user.slice"))

    def test_uncached_read_at_real_fd_limit_releases_readers_and_retries(self):
        self.task(20)
        ioctl = self.enable_reader(limit=1)
        ioctl.return_value = self.info(20)
        self.jobs.inspect(1)
        pinned = self.jobs._readers[20]
        self.task(21)
        self.host(1200)
        self.task(20, ticks=150, disk=30)

        # The temporary PID descriptor fits, but its directory does not.
        # Releasing the pinned pair must leave room for a plain procfs scan.
        with (self.proc / "stat").open() as counter:
            limit = counter.fileno() + 1
        with (patch.object(jobs, "_LINUX_PROC", self.proc),
              patch.object(jobs.process_reader, "capacity", return_value=0) as capacity):
            original = resource.getrlimit(resource.RLIMIT_NOFILE)
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (limit, original[1]))
                report = self.jobs.poll(3, dict(sort="pid"))
                again = self.jobs.inspect(5)
            finally:
                resource.setrlimit(resource.RLIMIT_NOFILE, original)
            capacity.assert_called_once_with()
        self.assertEqual([row["pid"] for row in report["rows"]], [20, 21])
        self.assertEqual((report["rows"][0]["cpu"], report["rows"][0]["io"]), (25, 20))
        self.assertEqual(again["count"], 2)
        self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
        self.assertFalse(self.jobs._readers)
        self.assertEqual([call.args[0] for call in self.open_pid.call_args_list], [20, 21])

    def test_unverified_proc_pid_numbering_keeps_tasks_read_only(self):
        self.task(20, start=1)
        query = dict(mine=True, windows=[dict(pid=20, app="Editor")])
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        self.assertTrue(self.jobs.poll(0, query)["rows"][0]["canEnd"])
        pinned = self.jobs._readers[20]
        self.open_pid.reset_mock()
        for status in ("NSpid:\t999\t999\n", "NSpid:\t123\n", "Pid:\t999\n", None):
            with self.subTest(status=status):
                if status is None:
                    self.self_status.unlink()
                else:
                    self.self_status.write_text(status)
                result = self.jobs.poll(1, dict(query, selected="20:1"))
                row, = result["rows"]
                self.assertFalse(row["canEnd"])
                self.assertFalse(result["detail"]["canEnd"])
                self.assertEqual(self.jobs.signal("20:1", True), "denied")
                app = self.jobs.view(dict(query, mode="apps", selected="app:1000:editor"))
                self.assertEqual(app["detail"]["windowOwners"], [])
        self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_signal_rechecks_local_pid_numbering_on_the_uncached_reader(self):
        self.task(20)
        self.open_pid.side_effect = lambda pid: os.open(self.proc / str(pid), os.O_DIRECTORY)
        # A kernel with pidfd signalling but no GET_INFO can still end a task.
        with (patch.object(jobs, "_LINUX_PROC", self.proc),
              patch.object(jobs.process_reader, "capacity", return_value=0)):
            row, = self.jobs.poll(1, {})["rows"]
            self.assertTrue(row["canEnd"])
            self.self_status.write_text("NSpid:\t123\t999\n")
            self.assertEqual(self.jobs.signal(row["key"], False), "denied")
            self.open_pid.assert_not_called()
            self.send.assert_not_called()

    def test_reader_capacity_requires_local_pid_namespace_support_and_room(self):
        reader = jobs.process_reader
        access = self.enterContext(patch.object(os, "access", return_value=True))
        self.enterContext(patch.object(os, "supports_effective_ids", {access}))
        with patch("builtins.open", mock_open(read_data=b"NSpid:\t999\t1\n")):
            self.assertEqual(reader.capacity(), 0)
        self.open_pid.assert_not_called()
        self.open_pid.side_effect = lambda pid: os.open(self.proc, os.O_DIRECTORY)
        with (patch("builtins.open", mock_open(read_data=b"NSpid:\t999\n")),
              patch.object(reader.fcntl, "ioctl", side_effect=OSError) as info,
              patch.object(reader.resource, "getrlimit", return_value=(120, 512)) as limit,
              patch.object(os, "listdir", return_value=["0", "1", "2"])):
            self.assertEqual(reader.capacity(), 0)
            info.side_effect = None
            info.return_value = self.info(999)
            self.assertEqual(reader.capacity(), 0)
            limit.return_value = (151, 512)
            self.assertEqual(reader.capacity(), 10)
            access.return_value = False
            self.assertEqual(reader.capacity(), 0)

    def test_service_search_before_ranking_and_related_jump(self):
        for n in range(35):
            self.task(50 + n, pages=140, group=f"/system.slice/worker-{n}.service")
        self.task(20, group="/system.slice/pipewire.service", start=1)
        self.task(21, parent=20, pages=7, group="/system.slice/pipewire.service", start=2)
        first = self.jobs.poll(1, dict(mode="services"))
        self.assertEqual(len(first["services"]["rows"]), 32)
        self.assertEqual(first["services"]["total"], 36)
        self.assertEqual(first["rows"], [])
        match, = self.jobs.view(dict(mode="services", search="pipewire"))["services"]["rows"]
        self.assertEqual((match["key"], match["members"]), ("21:2", 2))
        self.assertFalse(self.jobs._visible)
        child = self.jobs.view(dict(mode="processes", selected=match["key"]))["detail"]
        self.assertEqual(child["relations"]["parent"]["key"], "20:1")
        parent = self.jobs.view(dict(mode="processes", selected="20:1"))["detail"]
        self.assertEqual(parent["relations"]["children"][0]["key"], "21:2")
        self.assertFalse(self.jobs.view(dict(mode="services", selected="20:1")).get("detail"))
        self.assertFalse(self.jobs._visible)

    def test_hidden_parent_has_no_pid_or_jump(self):
        self.task(20, uid=2)
        self.task(21, parent=20, start=1000)
        child = self.jobs.poll(1, dict(selected="21:1000", mine=True))["detail"]
        self.assertIsNone(child["relations"]["parent"])
        self.assertNotIn("Parent PID", [row[0] for row in child["facts"]])

    def test_scope_limits_window_ancestry_and_app_aliases_before_search(self):
        self.task(20, "outside", start=1, group="/other/app-editor-20.scope")
        self.task(21, "worker", start=2, parent=20, group="/chosen/app-editor-21.scope")
        self.task(22, "helper", start=3, group="/chosen/app-editor-22.scope")
        windows = [dict(pid=20, app="HiddenApp", title="Private draft", workspace="7")]
        query = dict(mode="processes", scope="/chosen", windows=windows, selected="21:2")
        report = self.jobs.poll(1, query)
        self.assertEqual({row["pid"] for row in report["rows"]}, {21, 22})
        self.assertIsNone(report["detail"]["relations"]["parent"])
        for row in report["rows"]:
            self.assertEqual((row["windowPid"], row["title"], row["workspace"]), (None, "", ""))
        self.assertEqual(self.jobs.view(dict(query, search="Private draft"))["count"], 0)
        group, = self.jobs.view(dict(query, mode="apps"))["rows"]
        self.assertEqual((group["key"], group["members"], group["windowPid"]), ("app:1000:editor", 2, None))
        # Dropping the scope restores ordinary window attribution in the same snapshot.
        full = self.jobs.view(dict(query, scope=""))["detail"]
        self.assertEqual((full["windowPid"], full["title"], full["workspace"]), (20, "Private draft", "7"))

    def test_mine_and_scoped_views_keep_protected_tasks_and_exclude_mixed_uids(self):
        path = "/user.slice/monitor.service"
        self.task(24, "launcher", start=1, group=path)
        self.task(999, "monitor", start=2, parent=24, group=path + "/worker")
        mixed = self.task(25, "mixed", start=3, parent=24, group=path)
        (mixed / "status").write_text("Pid: 25\nUid: 1000 0 0 0\n")
        self.task(26, "foreign", uid=1001, start=4, parent=24, group=path)
        self.assertEqual(self.jobs.poll(1, dict(mode="processes"))["count"], 4)
        windows = [dict(pid=24, app="Launcher")]
        for options in (dict(mine=True), dict(scope=path)):
            with self.subTest(options=options):
                report = self.jobs.view(dict(options, mode="processes", selected="24:1"))
                self.assertEqual({row["pid"] for row in report["rows"]}, {24, 999})
                self.assertEqual([r["pid"] for r in report["detail"]["relations"]["children"]], [999])
                for row in report["rows"]:
                    self.assertFalse(row["canEnd"])
                    self.assertEqual(self.jobs.signal(row["key"], False), "denied")
                service, = self.jobs.view(dict(options, mode="services"))["services"]["rows"]
                self.assertEqual(service["members"], 2)
                apps = dict(options, mode="apps", windows=windows)
                app, = self.jobs.view(apps)["rows"]
                self.assertEqual(app["members"], 2)
                self.assertEqual(self.jobs.view(dict(apps, selected=app["key"]))["detail"]["windowOwners"], [])
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_startup_avoids_process_scan_and_drops_previous_action(self):
        self.task(20, start=1)
        self.jobs.poll(1, dict(mode="processes", selected="20:1"))
        self.assertIn("20:1", self.jobs._visible)
        report = dict(entries=[dict(name="Atlas", source="xdg")], partial=False)
        with patch("engine.startup.Startup.sample", return_value=report) as lookup, patch.object(jobs, "_snapshot") as scan:
            result = self.jobs.poll(2, dict(mode="startup", selected="20:1"))
            self.assertNotIn("detail", result)
            self.assertIs(result["startup"], report)
            self.assertFalse(self.jobs._visible)
            self.assertFalse(self.jobs._processes)
            self.assertEqual(self.jobs.view(dict(mode="startup", search="a"))["startup"], report)
            scan.assert_not_called()
            lookup.assert_called_once_with(2)
        resumed = self.jobs.poll(3, dict(mode="processes"))
        self.assertEqual(resumed["rows"][0]["key"], "20:1")
        self.assertIsNone(resumed["rows"][0]["cpu"])

    def test_startup_after_insights_or_app_tracking_discards_handles_and_rates(self):
        ioctl = self.enable_reader()
        ioctl.return_value = self.info(20)
        startup = dict(mode="startup")
        with patch("engine.startup.Startup"):
            for mode in ("insights", "tracking"):
                with self.subTest(mode=mode):
                    self.jobs.clear()
                    self.jobs.poll(1, startup)
                    self.host(1000)
                    self.task(20)
                    self.jobs._capacity = 1
                    if mode == "insights":
                        self.jobs.inspect(2)
                    else:
                        self.jobs.app_leaders(2, [])
                    pinned = self.jobs._readers[20]
                    self.jobs.poll(3, startup)
                    self.assertEqual((pinned.directory, pinned.pidfd), (None, None))
                    self.assertFalse(self.jobs._processes)
                    self.host(1200)
                    self.task(20, ticks=150, disk=30)
                    row, = self.jobs.poll(102, {})["rows"]
                    self.assertEqual((row["cpu"], row["io"]), (None, None))

    def test_io_counters_use_exact_keys_and_require_both_directions(self):
        folder = self.task(20)
        io = folder / "io"
        io.write_text("rchar: 500\ncancelled_write_bytes: 4096\nread_bytes: 12\nwrite_bytes: 13\n")
        self.assertEqual(jobs._read_process(20).disk, 25)
        io.write_text("read_bytes: 7\ncancelled_write_bytes: 9\n")
        self.assertIsNone(jobs._read_process(20).disk)
        io.write_text("write_bytes: 45\nread_bytes: 20")
        self.assertEqual(jobs._read_process(20).disk, 65)

    def test_incomplete_uid_cannot_grant_task_control(self):
        directory = self.task(20)
        (directory / "status").write_text("Pid: 20\nUid: 1000 1000 1000 1000")
        self.assertNotIn(20, jobs._snapshot())
        (directory / "status").write_text("Pid: 20\nUid: 1000 1000 1000 1000\nGroups: 1 2 3\n")
        self.assertTrue(jobs._snapshot()[20].owned)
        (directory / "status").write_text("Pid: 20\nUid: 1000 1000 1000 0\n")
        self.assertFalse(jobs._snapshot()[20].owned)

    def test_insights_rank_all_users_but_only_read_own_groups(self):
        self.task(20, uid=1001, pages=80, group="/elsewhere")
        self.task(21, uid=1000, pages=20, group="/my.slice")
        with patch.object(jobs, "_file", wraps=jobs._file) as read:
            result = self.jobs.inspect(1)
            self.assertEqual([c.args[1] for c in read.call_args_list].count("cgroup"), 1)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["leaders"]["memory"]["pid"], 20)
        self.assertEqual(self.jobs._processes[21].cgroup, "/my.slice")
        self.jobs.poll(2, {})
        self.assertEqual(self.jobs._processes[20].cgroup, "/elsewhere")

    def test_measured_parent_limit_opens_only_my_current_group(self):
        self.task(20, "linker", group="/build.slice/job", ticks=100)
        self.task(21, "other", group="/build.slice-other")
        self.task(22, "private", group="/build.slice/job", uid=1001)
        scope = self.cg / "build.slice"
        scope.mkdir(parents=True)
        (scope / "memory.events.local").write_text("high 14\n")
        (scope / "memory.max").write_text(str(4 << 30))
        (scope / "memory.current").write_text(str(35 * (1 << 30) // 10))
        self.assertEqual(self.jobs.inspect(2)["constraints"], [])
        (scope / "memory.events.local").write_text("high 17\n")
        self.host(1200)
        self.task(20, "linker", group="/build.slice/job", ticks=150)
        current = self.jobs.inspect(4)
        self.assertEqual(current["leaders"]["cpu"]["pid"], 20)
        self.assertEqual(current["leaders"]["cpu"]["key"], f"20:{jobs._HZ}")
        incident, = current["constraints"]
        self.assertEqual((incident["path"], incident["events"]["high"], incident["limit"]),
                         ("/build.slice", 3, 4 << 30))
        self.assertEqual(self.jobs.signal("20:100", False), "missing")
        rows = self.jobs.poll(5, {"scope": incident["path"]})["rows"]
        self.assertEqual([item["pid"] for item in rows], [20])
        self.assertFalse(self.jobs.inspect(6)["constraints"])

    def test_insights_limits_each_ranking_to_three_positive_measured_processes(self):
        for pid in (24, 23, 21, 20, 22):
            self.task(pid, pages=pid - 20, disk=None if pid == 24 else 10)
        first = self.jobs.inspect(2)
        self.assertEqual(first["busiest"]["cpu"], [])
        self.assertEqual(first["busiest"]["io"], [])
        self.assertEqual([p["pid"] for p in first["busiest"]["memory"]], [24, 23, 22])
        self.host(1200)
        self.task(24, pages=4, ticks=180, disk=None)
        self.task(23, pages=3, ticks=125)
        self.task(22, pages=2, ticks=125, disk=30)
        self.task(21, pages=1, ticks=105, disk=70)
        self.task(20, pages=0)
        report = self.jobs.inspect(4)
        self.assertEqual(report["count"], 5)
        self.assertEqual([p["pid"] for p in report["busiest"]["cpu"]], [24, 22, 23])
        self.assertEqual([p["pid"] for p in report["busiest"]["io"]], [21, 22])
        for field, entries in report["busiest"].items():
            self.assertEqual(entries[0], report["leaders"][field])
            for row in entries:
                self.assertEqual(set(row), {"key", "name", "pid", "value"})
                self.assertEqual(row["key"], f"{row['pid']}:{jobs._HZ}")
                self.assertGreater(row["value"], 0)
        self.assertEqual(self.jobs.inspect(6)["busiest"]["io"], [])

    def test_insights_keep_lowest_three_pids_when_all_readings_tie(self):
        pids = (24, 22, 23, 21, 20)
        with patch.object(os, "listdir", return_value=[str(pid).encode() for pid in pids]):
            for now in (1, 3):
                self.host(1000 + now * 100)
                for pid in pids:
                    self.task(pid, ticks=now, disk=now, uid=1000 + pid % 2)
                report = self.jobs.inspect(now)
        for ranking in report["busiest"].values():
            self.assertEqual([row["pid"] for row in ranking], [20, 21, 22])

    def test_paused_task_never_reads_fresh_limits(self):
        self.task(31)
        key = self.jobs.poll(1, {})["rows"][0]["key"]
        fact = ["Cgroup memory", 500, "B"]
        with patch.object(jobs, "_cgroup_facts", return_value=[fact]) as reader:
            first = self.jobs.view({"selected": key, "frozen": True})
            self.assertNotIn(fact, first["detail"]["facts"])
            reader.assert_not_called()
            self.jobs.view({"selected": key})
            frozen = self.jobs.view({"selected": key, "frozen": True})
            self.assertIn(fact, frozen["detail"]["facts"])
            reader.assert_called_once()

    def test_opt_in_pss_is_separate_from_rss_and_bound_to_snapshot_members(self):
        first = self.task(20, pages=8)
        second = self.task(21, parent=20, pages=16)
        (first / "smaps_rollup").write_text("Rss: 32 kB\nPss_Anon: 2 kB\nPss:     18 kB\nSwapPss: 3 kB\n")
        (second / "smaps_rollup").write_text("Pss:\t10 kB\n")
        query = dict(mode="apps", windows=[dict(pid=20, app="Reader")])
        with patch.object(jobs, "_process_pss", wraps=jobs._process_pss) as read:
            app, = self.jobs.poll(1, query)["rows"]
            query.update(selected=app["key"])
            self.assertTrue(self.jobs.view(query)["detail"]["canMeasureMemory"])
            self.assertNotIn("pss", self.jobs.view(dict(query, pss=True))["detail"])
            query["pss"] = app["key"]
            self.assertNotIn("pss", self.jobs.view(dict(query, frozen=True))["detail"])
            read.assert_not_called()
            expected = dict(bytes=28 * 1024, measured=2, total=2)
            detail = self.jobs.view(query)["detail"]
            self.assertEqual(detail["memory"], 24 * jobs._PAGE)
            self.assertEqual(detail["pss"], expected)
            (first / "smaps_rollup").write_text("Pss: 12 kB\n")
            for options in [dict(frozen=True), dict(sort="memory"), dict(expanded=app["key"])]:
                self.assertEqual(self.jobs.view(dict(query, **options))["detail"]["pss"], expected)
            self.assertEqual(read.call_count, 2)
            # A new window changes membership, even though the selected app key is unchanged.
            split = dict(query, windows=query["windows"] + [dict(pid=21, app="Other")])
            self.assertNotIn("pss", self.jobs.view(dict(split, frozen=True))["detail"])
            self.assertEqual(self.jobs.view(split)["detail"]["pss"], dict(bytes=12 * 1024, measured=1, total=1))
            self.assertEqual(self.jobs.poll(2, query)["detail"]["pss"], dict(bytes=22 * 1024, measured=2, total=2))
            self.assertEqual(read.call_count, 5)

    def test_pss_missing_partial_and_zero_are_distinct(self):
        folder = self.task(20)
        self.task(21, parent=20)  # No smaps_rollup.
        query = dict(mode="apps", windows=[dict(pid=20, app="Reader")])
        app, = self.jobs.poll(1, query)["rows"]
        query.update(selected=app["key"], pss=app["key"])
        for text in ("Pss_Anon: 1 kB", "Pss: -1 kB", "Pss: 9 MB", "Pss: unknown kB"):
            (folder / "smaps_rollup").write_text(text)
            result = self.jobs.poll(2, query)["detail"]["pss"]
            self.assertEqual(result, dict(bytes=None, measured=0, total=2))
        for value in (0, 13):
            (folder / "smaps_rollup").write_text(f"Pss: {value} kB\n")
            result = self.jobs.poll(3, query)["detail"]["pss"]
            self.assertEqual(result, dict(bytes=value * 1024, measured=1, total=2))

    def test_pss_checks_process_before_and_after_page_walk(self):
        folder = self.task(20)
        (folder / "smaps_rollup").write_text("Pss: 123 kB\n")
        process = jobs._read_process(20)
        read = jobs._file
        for change in [dict(start=2 * jobs._HZ), dict(name="replacement"), dict(uid=1001)]:
            self.task(20, **change)
            with patch.object(jobs, "_file", wraps=read) as files:
                self.assertIsNone(jobs._process_pss(process))
                self.assertNotIn("smaps_rollup", [call.args[1] for call in files.call_args_list])
            self.task(20)

            def replaced(directory, name):
                data = read(directory, name)
                if name == "smaps_rollup":
                    self.task(20, **change)
                return data

            with patch.object(jobs, "_file", side_effect=replaced):
                self.assertIsNone(jobs._process_pss(process))

    def test_pss_skips_foreign_background_hidden_and_individual_tasks(self):
        self.task(20)
        self.task(21, uid=1001)
        self.task(22)
        windows = [dict(pid=20, app="Reader"), dict(pid=21, app="Other")]
        query = dict(mode="apps", windows=windows)
        rows = self.jobs.poll(1, query)["rows"]
        mine = next(r["key"] for r in rows if r["uid"] == 1000)
        with patch.object(jobs, "_process_pss", side_effect=AssertionError):
            for row in rows:
                key = row["key"]
                search = "missing" if key == mine else ""
                detail = self.jobs.view(dict(query, selected=key, pss=key, search=search))["detail"]
                self.assertFalse(detail["canMeasureMemory"])
                self.assertNotIn("pss", detail)
                self.assertEqual(detail["windowOwners"], [])
            key = self.jobs.view({})["rows"][0]["key"]
            detail = self.jobs.view(dict(selected=key, pss=key))["detail"]
            self.assertFalse(detail["canMeasureMemory"])
            self.assertNotIn("pss", detail)

    def test_pss_caps_page_walks_and_prioritizes_large_processes(self):
        for pid in (20, 21, 22):
            self.task(pid, pages=pid)
        processes = list(jobs._snapshot().values())
        with patch.object(jobs, "_process_pss", return_value=512) as read, patch.object(jobs, "time") as clock:
            clock.monotonic.return_value = 0
            with patch.object(jobs, "_PSS_LIMIT", 2):
                self.assertEqual(jobs._app_pss(processes), dict(bytes=1024, measured=2, total=3))
            self.assertEqual([item.args[0].pid for item in read.call_args_list], [22, 21])
            read.reset_mock()
            clock.monotonic.side_effect = [0, 0, jobs._PSS_SECONDS]
            self.assertEqual(jobs._app_pss(processes), dict(bytes=512, measured=1, total=3))
            read.assert_called_once()

    def test_close_owners_are_exact_visible_and_unambiguous(self):
        self.task(20)
        self.task(21, parent=20)
        self.task(22)
        windows = [dict(pid=pid, app="Editor") for pid in (22, 20, 22)]
        query = dict(mode="apps", windows=windows)
        app, = self.jobs.poll(1, query)["rows"]
        query.update(selected=app["key"])
        self.assertEqual(self.jobs.view(query)["detail"]["windowOwners"],
                         [dict(pid=pid, key=f"{pid}:{jobs._HZ}", app="Editor") for pid in (20, 22)])
        for changes in (dict(frozen=True), dict(scope="/user.slice"), dict(search="missing"),
                        dict(windows=windows + [dict(pid=20, app="Other")]),
                        dict(windows=[dict(pid=20, app="Editor"), dict(pid=22, app="editor")])):
            self.assertEqual(self.jobs.view(dict(query, **changes))["detail"]["windowOwners"], [])
        self.task(22, "Hyprland")
        self.assertEqual(self.jobs.poll(2, query)["detail"]["windowOwners"], [])
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_group_window_is_stable_across_process_scan_order(self):
        self.task(20, "editor")
        self.task(21, "helper", parent=22)
        self.task(22, "editor")
        query = dict(mode="apps", windows=[
            dict(pid=22, app="Editor", title="Notes", workspace="2"),
            dict(pid=20, app="Editor", title="Draft", workspace="1")])
        for now, order in enumerate(((20, 21, 22), (22, 21, 20)), 1):
            snapshot = {pid: jobs._read_process(pid) for pid in order}
            with patch.object(jobs, "_snapshot", return_value=snapshot):
                row, = self.jobs.poll(now, query)["rows"]
            query.setdefault("selected", row["key"])
            detail = self.jobs.view(query)["detail"]
            for item in (row, detail):
                self.assertEqual((item["windowPid"], item["title"], item["workspace"]), (20, "Draft", "1"))
                self.assertEqual(item["members"], 3)

    def test_nested_windows_walk_each_parent_once_within_snapshot(self):
        class Processes(dict):
            lookups = 0

            def get(self, pid):
                self.lookups += 1
                return super().get(pid)

        self.task(20, start=1)
        for pid in range(21, 26):
            self.task(pid, parent=pid - 1, start=10)
        self.task(26, parent=25, start=5)  # Parent PID was reused.
        self.task(27, parent=26, start=12)
        self.task(28, parent=25, uid=1001, start=12)
        self.task(29, parent=30)
        self.task(30, parent=29)
        processes = Processes(jobs._snapshot())
        windows = {20: dict(app="Editor"), 24: dict(app="Reader")}
        scopes = jobs._scope_apps(processes, windows)
        owners = {pid: jobs._app_context(processes[pid], processes, windows, scopes)[0]
                  for pid in sorted(processes, reverse=True)}
        self.assertEqual(owners, {20: 20, 21: 20, 22: 20, 23: 20, 24: 24, 25: 24,
                                  26: None, 27: None, 28: None, 29: None, 30: None})
        self.assertLessEqual(processes.lookups, len(processes))
        del windows[24]
        scopes = jobs._scope_apps(processes, windows)
        self.assertEqual(jobs._app_context(processes[25], processes, windows, scopes)[0], 20)

    def test_gpu_clients_follow_window_ancestry_and_aliases_without_polling_tasks(self):
        scope = "/user.slice/app.slice/app-viewer-20.scope"
        self.task(20, group=scope)
        self.task(21, parent=20)
        self.task(22, parent=21)
        self.task(23, group=scope)
        self.task(24, "game")
        self.task(25, "unrelated")
        windows = [dict(pid=20, app="org.example.Reader", title="Private window")]
        readings = {21: dict(memory=100, activity=60), 22: dict(memory=90, activity=50),
                    23: dict(memory=20), 24: dict(memory=60, activity=0)}
        self.jobs.poll(1, {})
        previous = self.jobs._visible
        with (patch.object(jobs, "_snapshot", side_effect=AssertionError),
              patch.object(jobs, "_read_process", wraps=jobs._read_process) as read):
            result = jobs.gpu_groups(readings, windows)
            self.assertEqual({call.args[0] for call in read.call_args_list}, {20, 21, 22, 23, 24})
            self.assertTrue(all(not call.kwargs["counters"] for call in read.call_args_list))
        self.assertEqual(result, dict(rows=[
            dict(name="Reader", memory=210, activity=60, members=3, partial=False),
            dict(name="game", memory=60, activity=0, members=1, partial=False)], partial=False))
        self.assertIs(previous, self.jobs._visible)
        self.send.assert_not_called()

    def test_gpu_clients_keep_unknown_memory_distinct_from_zero(self):
        self.task(20, group="/app-org.example.Viewer-20.scope")
        self.task(21, group="/app-org.example.Viewer-21.scope")
        self.task(22, "Editor")
        self.task(23, "Player")
        result = jobs.gpu_groups({20: dict(memory=100), 21: dict(activity=10),
                                  22: dict(memory=0), 23: dict(activity=80)}, [])
        self.assertEqual(result, dict(rows=[
            dict(name="Viewer", memory=100, activity=10, members=2, partial=True),
            dict(name="Editor", memory=0, activity=None, members=1, partial=False),
            dict(name="Player", memory=None, activity=80, members=1, partial=True)], partial=True))
        self.assertEqual(jobs.gpu_groups({}, []), dict(rows=[], partial=False))
        self.assertEqual(jobs.gpu_groups(None, []), dict(rows=[], partial=True))

    def test_gpu_excludes_unverifiable_and_reused_clients(self):
        self.task(20, uid=1001)
        self.task(21, flags=0x200000)
        self.task(22, "first")
        self.task(23, "")
        self.task(24, "unknown")
        readings = {pid: dict(memory=100) for pid in range(20, 26)}
        readings[24] = dict(memory=2**64 - 1, activity=101)
        read = jobs._read_process

        def replaced(pid, **options):
            result = read(pid, **options)
            if pid == 22:
                self.task(pid, "replacement", start=2 * jobs._HZ)
            return result

        with patch.object(jobs, "_read_process", side_effect=replaced):
            result = jobs.gpu_groups(readings, [dict(pid=20, app="Private"), dict(pid=22, app="Old app")])
            self.assertEqual(result, dict(rows=[], partial=True, otherUsers=True))

    def test_hidden_accounts_do_not_expose_client_details_or_signal_failed_readings(self):
        self.task(20, "hidden", uid=1001)
        self.task(21, "mine", parent=20)
        windows = [dict(pid=20, app="Private name")]
        result = jobs.gpu_groups({20: dict(memory=333, activity=90)}, windows)
        self.assertEqual(result, dict(rows=[], partial=False, otherUsers=True))
        # An ancestor alone does not establish that another account uses the GPU.
        mine = jobs.gpu_groups({21: dict(memory=111)}, windows)
        self.assertEqual(mine, dict(rows=[dict(name="mine", memory=111, members=1,
                                               activity=None, partial=False)], partial=False))
        with patch.object(jobs, "_file", wraps=jobs._file) as read:
            together = jobs.gpu_groups({20: dict(memory=333), 21: dict(memory=111)}, windows)
            self.assertEqual([c.args[1] for c in read.call_args_list].count("cgroup"), 1)
        self.assertEqual(together, dict(mine, otherUsers=True))

    def test_gpu_groups_bound_queries_and_sort_largest_allocations_first(self):
        for pid in range(20, 31):
            self.task(pid, "worker", parent=pid + 1)
        readings = {pid: dict(memory=pid) for pid in range(20, 31)}
        result = jobs.gpu_groups(readings, [])
        # Matching names alone do not imply a common app.
        self.assertFalse(result["partial"])
        self.assertEqual(result["total"], 11)
        self.assertEqual([row["memory"] for row in result["rows"]], list(range(30, 22, -1)))
        with (patch.object(jobs, "_GPU_CLIENTS", 2), patch.object(jobs, "_GPU_ANCESTORS", 1),
              patch.object(jobs, "_read_process", wraps=jobs._read_process) as read):
            result = jobs.gpu_groups(readings, [dict(pid=99, app="Other")])
            self.assertTrue(result["partial"])
            self.assertEqual([row["memory"] for row in result["rows"]], [30, 29])
            self.assertEqual({call.args[0] for call in read.call_args_list}, {29, 30, 31})
            self.assertLessEqual(read.call_count, 5)

    def test_app_leaders_use_group_totals_and_only_share_friendly_names_and_values(self):
        windows = [dict(pid=20, app="org.example.audio_tools.desktop", title="Private document"),
                   dict(pid=23, app="Other user")]
        scope = "/user.slice/app.slice/app-archive-maker-22.scope"
        self.task(20, pages=10)
        self.task(21, parent=20, pages=11)
        self.task(22, group=scope, pages=18)
        self.task(23, uid=1001, pages=500)
        self.task(24, "daemon", pages=800)
        memory = dict(name="Audio Tools", value=21 * jobs._PAGE)
        with (patch.object(jobs, "_snapshot", wraps=jobs._snapshot) as snapshot,
              patch.object(self.jobs.constraints, "sample", side_effect=AssertionError),
              patch.object(self.jobs, "_build_listing", side_effect=AssertionError),
              patch.object(jobs._Process, "actionable", side_effect=AssertionError)):
            self.assertEqual(self.jobs.app_leaders(1, windows), dict(memory=memory))
            snapshot.assert_called_once_with(os.getuid())
            self.host(1400)
            self.task(20, pages=10, ticks=128, disk=20)
            self.task(21, parent=20, pages=11, ticks=132, disk=20)
            self.task(22, group=scope, pages=18, ticks=150, disk=100)
            self.task(23, uid=1001, pages=500, ticks=300, disk=900)
            self.task(24, "daemon", pages=800, ticks=300, disk=900)
            self.assertEqual(self.jobs.app_leaders(3, windows), dict(
                cpu=dict(name="Audio Tools", value=15), memory=memory,
                io=dict(name="Archive Maker", value=90)))
            self.host(1800)
            self.assertEqual(self.jobs.app_leaders(5, windows), dict(memory=memory))
            self.assertEqual(snapshot.call_count, 3)

    def test_app_leaders_skip_other_users_groups_but_keep_rates_for_tasks(self):
        self.task(20, start=1, group="/app-Editor.scope")
        self.task(21, start=2, group="/app-Editor.scope")
        self.task(22, start=3, uid=1001, group="/app-Browser.scope", pages=100)
        self.task(23, start=4, uid=0, group="/system.slice/logger.service")
        with patch.object(jobs, "_file", wraps=jobs._file) as read:
            self.assertEqual(self.jobs.app_leaders(1, []), dict(memory=dict(name="Editor", value=8 * jobs._PAGE)))
            self.assertEqual([c.args[1] for c in read.call_args_list].count("cgroup"), 2)
            read.reset_mock()
            self.host(1200)
            self.task(20, start=1, group="/app-Editor.scope", ticks=120, disk=30)
            self.task(22, start=3, uid=1001, group="/app-Browser.scope", ticks=150, disk=70)
            rows = self.jobs.poll(3, dict(mode="processes", sort="pid"))["rows"]
            self.assertEqual([c.args[1] for c in read.call_args_list].count("cgroup"), 4)
        self.assertEqual([(r["key"], r["app"], r["cpu"], r["io"]) for r in rows], [
            ("20:1", "Editor", 10, 20), ("21:2", "Editor", 0, 0),
            ("22:3", "Browser", 25, 60), ("23:4", "", 0, 0)])
        self.assertEqual(self.jobs._processes[23].cgroup, "/system.slice/logger.service")

    def test_app_leaders_clear_visible_tasks_and_ignore_reused_pids(self):
        self.task(20)
        row, = self.jobs.poll(1, {})["rows"]
        self.assertTrue(row["canEnd"])
        self.assertEqual(self.jobs.app_leaders(2, []), {})
        self.assertEqual(self.jobs.signal(row["key"], False), "missing")
        self.task(20, "")
        self.assertEqual(self.jobs.app_leaders(2.5, [dict(pid=20, title="Private")]), {})
        self.task(20, "replacement", start=2 * jobs._HZ, ticks=500, disk=100, pages=0)
        self.host(1600)
        self.assertEqual(self.jobs.app_leaders(3, [dict(pid=20, app="Reader")]), {})
        current = self.jobs.poll(4, dict(selected=row["key"]))
        self.assertNotIn("detail", current)
        self.assertNotEqual(current["rows"][0]["key"], row["key"])
        self.assertEqual(self.jobs.signal(row["key"], True), "missing")
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_views_keep_interval_baseline_and_pid_reuse_resets_it(self):
        self.task(20, "a ) task")
        first = self.jobs.poll(1, {})["rows"][0]
        self.assertIsNone(first["cpu"])
        self.assertIsNone(first["io"])
        self.assertEqual(first["memory"], 4 * jobs._PAGE)
        self.assertEqual(first["age"], 199)
        self.assertEqual(first["name"], "a ) task")
        self.host(1200)
        self.task(20, "a ) task", ticks=150, disk=60)
        with patch.object(jobs, "_snapshot", side_effect=AssertionError):
            self.assertEqual(self.jobs.view({"search": "A )", "sort": "pid"})["rows"], [first])
            self.assertEqual(self.jobs.view({"search": "missing"})["count"], 0)
        second = self.jobs.poll(3, {})["rows"][0]
        self.assertEqual(second["cpu"], 25)
        self.assertEqual(second["io"], 50)
        self.task(20, start=1, ticks=160, disk=90)
        self.host(1300)
        third = self.jobs.poll(4, {})["rows"][0]
        self.assertNotEqual(first["key"], third["key"])
        self.assertIsNone(third["cpu"])
        self.assertIsNone(third["io"])
        self.jobs.clear()
        self.assertEqual(self.jobs.view({})["count"], 0)
        self.assertEqual(self.jobs.signal(third["key"], False), "missing")
        self.assertIsNone(self.jobs.poll(5, {})["rows"][0]["io"])

    def test_user_scope_sort_paging_and_unavailable_counters(self):
        self.task(10, "one", pages=30, disk=None)
        self.task(11, "two", pages=12)
        self.task(12, "three", pages=1, uid=1001)
        (self.proc / "13").mkdir()  # departed mid-scan
        first = self.jobs.poll(1, {"mine": True, "limit": 1, "sort": "memory"})
        self.assertEqual(first["count"], 2)
        self.assertEqual(first["rows"][0]["pid"], 10)
        self.assertEqual(self.jobs.view({"search": "USER1001"})["count"], 1)
        view = self.jobs.view({"offset": 999, "sort": "memory", "asc": True, "limit": 2})
        self.assertEqual(view["offset"], 2)
        self.assertEqual(view["rows"][0]["pid"], 10)
        self.task(11, "two", disk=15)
        self.task(12, "three", disk=17, uid=1001)
        view = self.jobs.poll(2, {"sort": "io", "asc": True})
        self.assertEqual([row["pid"] for row in view["rows"]], [11, 12, 10])
        self.assertIsNone(view["rows"][-1]["io"])

    def test_apps_expand_search_and_preserve_background_processes(self):
        self.task(20, "writer")
        self.task(21, "spell checker", parent=20)
        self.task(22, "other user", parent=20, uid=1001)
        self.task(23, "daemon")
        self.task(24, "reader", parent=20)
        self.task(25, "renderer", parent=24)
        query = {"mode": "apps", "windows": [
            {"pid": 20, "title": "Book", "app": "Write", "workspace": "3"},
            {"pid": 24, "title": "Page", "app": "Read", "workspace": "2"}]}
        view = self.jobs.poll(1, query)
        self.assertEqual(view["count"], 3)
        background = view["rows"][-1]
        self.assertTrue(background["background"])
        self.assertEqual(background["members"], 2)
        expanded = self.jobs.view(dict(query, expanded=background["key"]))
        self.assertEqual({r["pid"] for r in expanded["rows"] if r["child"]}, {22, 23})
        group, = self.jobs.view(dict(query, search="SPELL"))["rows"]
        self.assertEqual((group["name"], group["members"], group["windowPid"]), ("Write", 2, 20))
        self.assertIsNone(group["pid"])
        self.assertFalse(group["canEnd"])
        self.assertEqual(group["memory"], 8 * jobs._PAGE)
        self.assertEqual(self.jobs.signal(group["key"], True), "denied")
        view = self.jobs.view(dict(query, search="book", expanded=group["key"], limit=1, offset=1))
        self.assertEqual(view["count"], 3)
        self.assertTrue(view["rows"][0]["child"])
        self.assertEqual(view["rows"][0]["workspace"], "3")
        self.send.assert_not_called()

    def test_shared_browser_pid_does_not_take_the_first_web_apps_name(self):
        scope = "/app.slice/app-Hyprland-browser-6f4d8c83.scope"
        self.task(20, "browser", group=scope)
        self.task(21, "renderer", parent=20, group=scope)
        self.task(22, "helper", group=scope)
        browser = dict(pid=20, app="browser", title="Browser window")
        web = dict(pid=20, app="chrome-web.example.org__-Default", title="Web app")
        other = dict(pid=20, app="chrome-chat.example.org__-Default")
        query = dict(mode="apps", windows=[browser])
        group, = self.jobs.poll(1, query)["rows"]
        query["selected"] = group["key"]
        for windows in ([web, browser], [browser, web], [web, other, web]):
            view = self.jobs.view(dict(query, windows=windows))
            row, = view["rows"]
            self.assertEqual((row["key"], row["name"], row["members"]), (group["key"], "browser", 3))
            self.assertEqual(row["title"], windows[0]["title"])
            self.assertFalse(view["detail"]["windowOwners"])
            self.assertEqual(self.jobs.app_leaders(2, windows)["memory"]["name"], "browser")
            gpu, = jobs.gpu_groups({21: dict(memory=8), 22: dict(memory=12)}, windows)["rows"]
            self.assertEqual((gpu["name"], gpu["memory"]), ("browser", 20))
        self.assertEqual(self.jobs.view(query)["detail"]["windowOwners"],
                         [dict(pid=20, app="browser", key=f"20:{jobs._HZ}")])
        self.assertEqual(web["app"], "chrome-web.example.org__-Default")

    def test_close_excludes_another_apps_windows_with_the_same_id(self):
        self.task(20, "browser", group="/app-browser-20.scope")
        self.task(21, "chat", group="/app-chat-21.scope")
        windows = [dict(pid=20, app="browser"), dict(pid=20, app="Chat"), dict(pid=21, app="Chat")]
        query = dict(mode="apps", windows=windows)
        roots = self.jobs.poll(1, query)["rows"]
        self.assertEqual({item["name"] for item in roots}, {"Chat", "browser"})
        for row in roots:
            self.assertEqual(self.jobs.view(dict(query, selected=row["key"]))["detail"]["windowOwners"], [])
        self.send.assert_not_called()

    def test_menu_browser_selection_survives_an_installed_web_app_opening_and_closing(self):
        unit = r"/app.slice/app-Hyprland-gtk\x2dlaunch-ea888e99.scope"
        self.task(20, "browser", group=unit)
        self.task(21, "helper", group=unit)
        desktop = dict(pid=20, app="org.example.Browser")
        web = dict(pid=20, app="chrome-" + "abcdefghijklmnop" * 2 + "-Default")
        query = dict(mode="apps", windows=[desktop])
        app, = self.jobs.poll(1, query)["rows"]
        query["selected"] = app["key"]
        for windows in ([web, desktop], [desktop, web], [desktop]):
            detail = self.jobs.view(dict(query, windows=windows))["detail"]
            self.assertEqual((detail["displayName"], detail["members"]), ("Browser", 2))
            self.assertEqual(bool(detail["windowOwners"]), len(windows) == 1)

    def test_uwsm_scopes_and_services_strip_the_desktop_and_instance(self):
        self.task(20, "worker", group="/app.slice/app-Hyprland-spotify-1f4c9ab2.scope")
        self.task(21, "worker", group=r"/app.slice/app-Hyprland-photo\x2dtools-12345678.scope")
        self.task(22, "worker", group="/app.slice/app-uwsm-org.example.Editor@16AD89BC.service")
        self.task(23, "worker", group="/app.slice/app-archive-maker-23.scope")
        rows = self.jobs.poll(1, dict(mode="apps"))["rows"]
        self.assertEqual({item["displayName"] for item in rows}, {"spotify", "Photo Tools", "Editor", "Archive Maker"})

    def test_menu_launch_labels_are_per_unit_and_never_group_by_process_name(self):
        first = r"/app.slice/app-Hyprland-gtk\x2dlaunch-1234afae.scope"
        second = "/app.slice/app-Hyprland-gtk-launch-1122abff.scope"
        self.task(20, "renderer", group=first, parent=21, start=3)
        self.task(21, "Music", group=first, parent=22, start=2)
        self.task(22, "gtk-launch", group=first, start=1)
        self.task(23, "Photos", group=second)
        self.task(24, "Music", group="/app.slice/app-Hyprland-gtk-launch-e125ae14.scope")
        self.task(25, "Foreign", uid=1001, group=first, start=1)
        query = dict(mode="apps", mine=True)
        roots = self.jobs.poll(1, query)["rows"]
        self.assertEqual(sorted((row["name"], row["members"]) for row in roots),
                         [("Music", 1), ("Music", 3), ("Photos", 1)])
        self.assertEqual(self.jobs.app_leaders(2, [])["memory"]["name"], "Music")
        with patch.object(jobs, "_snapshot", side_effect=AssertionError):
            gpu = jobs.gpu_groups({20: dict(memory=8), 23: dict(memory=5)}, [])
            self.assertEqual([row["name"] for row in gpu["rows"]], ["Music", "Photos"])
        query["windows"] = [dict(pid=21, app="org.example.MusicPlayer")]
        roots = self.jobs.view(query)["rows"]
        self.assertEqual(sorted((row["displayName"], row["members"]) for row in roots),
                         [("Music", 1), ("MusicPlayer", 3), ("Photos", 1)])

    def test_appimage_launcher_and_app_have_one_explicit_id(self):
        base = "/user.slice/app.slice/"
        launcher = base + "wispr-flow-appimage-20.scope"
        app = base + r"app-wispr\x2dflow-21.scope"
        self.task(20, "AppRun", group=launcher)
        self.task(21, "Wispr Flow", parent=20, group=app)
        self.task(22, "renderer", parent=21, group=launcher)
        self.task(23, "helper", parent=21, group=app)
        self.task(24, "crashpad", group=launcher)
        self.task(25, "mount", group=base + "wispr-flow-appimage-25.scope")
        self.task(26, "Wispr Flow")  # A matching process name is not evidence.
        self.task(27, "AppRun")
        query = dict(mode="apps")
        group, other = self.jobs.poll(1, query)["rows"]
        self.assertEqual((group["name"], group["members"], group["windowPid"]), ("Wispr Flow", 6, None))
        self.assertEqual(other["members"], 2)
        query["windows"] = [dict(pid=21, app="Wispr Flow")]
        group, other = self.jobs.view(query)["rows"]
        self.assertEqual((group["name"], group["members"], group["windowPid"]), ("Wispr Flow", 6, 21))
        rows = self.jobs.view(dict(query, expanded=group["key"]))["rows"]
        children = {row["pid"]: row["windowPid"] for row in rows if row["child"]}
        self.assertEqual(children, {20: None, 21: 21, 22: 21, 23: 21, 24: None, 25: None})

    def test_ambiguous_window_scope_does_not_claim_unowned_helpers(self):
        scope = "/user.slice/app.slice/app-tool-40.scope"
        self.task(40, "tool", group=scope)
        self.task(41, "worker", group=scope)
        self.task(42, "worker", group=scope)
        self.task(43, "other", uid=1001, group=scope)
        query = dict(mode="apps", windows=[dict(pid=41, app="Editor"), dict(pid=42, app="Reader")])
        rows = self.jobs.poll(1, query)["rows"]
        self.assertEqual({(row["name"], row["uid"], row["windowPid"]) for row in rows},
                         {("tool", 1000, None), ("tool", 1001, None),
                          ("Editor", 1000, 41), ("Reader", 1000, 42)})

    def test_friendly_app_names_sort_and_search_without_merging_ids(self):
        ids = ["org.example.audio_tools.desktop", "audio-tools", "T3Code", "little-arms"]
        windows = []
        for pid, app in enumerate(ids, 20):
            self.task(pid, "worker")
            windows.append(dict(pid=pid, app=app))
        query = dict(mode="apps", sort="name", windows=windows)
        rows = self.jobs.poll(1, query)["rows"]
        self.assertEqual([r["displayName"] for r in rows], ["Audio Tools", "Audio Tools", "Little Arms", "T3Code"])
        self.assertEqual({r["name"] for r in rows}, set(ids))
        matches = self.jobs.view(dict(query, search="AUDIO TOOLS"))["rows"]
        self.assertEqual(matches, rows[:2])
        self.assertNotEqual(matches[0]["key"], matches[1]["key"])
        group, = self.jobs.view(dict(query, search="org.example"))["rows"]
        detail = self.jobs.view(dict(query, selected=group["key"]))["detail"]
        self.assertEqual(detail["name"], ids[0])
        flat = self.jobs.view(dict(query, mode="processes"))["rows"]
        self.assertTrue(all(row["name"] == "worker" and "displayName" not in row for row in flat))

    def test_background_group_search_paging_and_safe_selection(self):
        self.task(10, "writer")
        self.task(11, "kworker", uid=0, flags=0x200000)
        self.task(12, "daemon", pages=30)
        self.task(13, "helper", uid=1001)
        query = dict(mode="apps", windows=[dict(pid=10, app="Writer")])
        self.jobs.poll(1, query)
        for sort in ("name", "pid", "memory", "cpu", "io"):
            for asc in (True, False):
                app, group = self.jobs.view(dict(query, sort=sort, asc=asc))["rows"]
                self.assertEqual(app["name"], "Writer")
                self.assertTrue(group["group"] and group["background"])
                self.assertFalse(group["child"] or group["canEnd"])
                self.assertIsNone(group["windowPid"])
                self.assertIsNone(group["uid"])
                self.assertEqual(group["members"], 3)
        key = group["key"]
        self.assertEqual(self.jobs.signal(key, False), "denied")
        self.assertEqual(self.jobs.view(dict(query, selected=key))["detail"]["facts"], [["Threads", 9, ""]])
        expanded = dict(query, expanded=key, sort="pid")
        page = self.jobs.view(dict(expanded, limit=2, offset=2))
        self.assertEqual(page["parent"], group)
        worker, daemon = page["rows"]
        self.assertEqual((worker["pid"], daemon["pid"]), (11, 12))
        self.assertFalse(worker["canEnd"])
        self.assertTrue(daemon["child"] and daemon["background"])
        target = daemon["key"]
        detail = self.jobs.view(dict(expanded, selected=target))["detail"]
        self.assertTrue(detail["background"] and detail["canEnd"])
        for search in ("", "kworker"):
            result = self.jobs.view(dict(query, selected=target, search=search))
            self.assertEqual(result.get("selectedParent"), None if search else key)
            self.assertFalse(result["detail"]["canEnd"])
            self.assertEqual(self.jobs.signal(target, True), "missing")
        result = self.jobs.view(dict(query, search="DAEM"))
        match, = result["rows"]
        self.assertEqual(match["pid"], 12)
        self.assertTrue(match["background"])
        self.assertFalse(match["group"] or match["child"])
        self.assertNotIn("parent", result)
        self.assertEqual(self.jobs.view(dict(query, search="helper", mine=True))["count"], 0)
        self.assertEqual(self.jobs.view(dict(query, mine=True))["rows"][-1]["members"], 1)
        flat = self.jobs.view(dict(query, mode="processes"))["rows"]
        self.assertEqual(len(flat), 4)
        self.assertFalse(any(r["child"] or r["group"] or r["background"] for r in flat))
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_memory_sorted_app_across_three_pages(self):
        # The second app uses more than any one child, but less than the group.
        # With 99 members, reversing the sort moves the last child onto page 3.
        self.task(100, "editor", pages=1)
        for pid in range(101, 199):
            self.task(pid, "renderer", parent=100, pages=pid - 99)
        self.task(200, "reader", pages=1000)
        self.task(201, "daemon", pages=10000)
        query = dict(mode="apps", sort="memory", limit=50,
                     windows=[dict(pid=100, app="Editor"), dict(pid=200, app="Reader")])
        editor, reader, background = self.jobs.poll(1, query)["rows"]
        self.assertEqual((editor["name"], editor["members"]), ("Editor", 99))
        self.assertEqual(editor["memory"], sum(range(1, 100)) * jobs._PAGE)
        self.assertEqual(reader["name"], "Reader")
        self.assertTrue(background["background"])
        query["expanded"] = editor["key"]
        heaviest = self.jobs.view(query)["rows"][1]
        self.assertEqual(heaviest["pid"], 198)
        query["selected"] = heaviest["key"]

        for asc in (False, True):
            with self.subTest(asc=asc):
                pages = [self.jobs.view(dict(query, asc=asc, offset=n)) for n in (0, 50, 100)]
                self.assertEqual([len(p["rows"]) for p in pages], [50, 50, 2])
                self.assertTrue(all(p["count"] == 102 for p in pages))
                self.assertNotIn("parent", pages[0])
                self.assertEqual(pages[1]["parent"], editor)
                if asc:
                    self.assertEqual(pages[2]["parent"], editor)
                else:
                    self.assertNotIn("parent", pages[2])

                rows = [row for page in pages for row in page["rows"]]
                self.assertEqual(len({row["key"] for row in rows}), 102)
                self.assertEqual(rows[-1], background)
                self.assertEqual(rows[0 if asc else -2], reader)
                start = 2 if asc else 1
                self.assertEqual(rows[start - 1], editor)
                children = rows[start:start + 99]
                self.assertTrue(all(r["child"] and r["windowPid"] == 100 for r in children))
                self.assertEqual([r["pid"] for r in children], sorted(range(100, 199), reverse=not asc))
                for index, page in enumerate(pages):
                    detail = page["detail"]
                    visible = index == (2 if asc else 0)
                    self.assertEqual((detail["key"], detail["pid"]), (heaviest["key"], 198))
                    self.assertEqual((detail["visible"], detail["canEnd"]), (visible, visible))
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_same_names_and_memory_keep_distinct_groups_and_selection(self):
        # A window can share its display name with another user or the system group.
        self.task(20, "worker", pages=4)
        self.task(21, "worker", uid=1001, pages=4)
        self.task(22, "worker", pages=4)
        query = dict(mode="apps", sort="memory", windows=[
            dict(pid=20, app="Background tasks"), dict(pid=21, app="Background tasks")])
        roots = self.jobs.poll(1, query)["rows"]
        self.assertEqual(len({row["key"] for row in roots}), 3)
        self.assertEqual([row["background"] for row in roots], [False, False, True])
        mine = next(row for row in roots if row["uid"] == 1000)
        query.update(expanded=mine["key"], limit=1, offset=roots.index(mine) + 1)
        page = self.jobs.view(query)
        self.assertEqual(page["parent"], mine)
        child, = page["rows"]
        self.assertEqual(child["pid"], 20)
        query.update(expanded=roots[-1]["key"], selected=child["key"], offset=3)
        page = self.jobs.view(query)
        self.assertEqual(page["parent"], roots[-1])
        self.assertEqual(page["selectedParent"], mine["key"])
        self.assertEqual(page["rows"][0]["pid"], 22)
        self.assertEqual(page["detail"]["pid"], 20)
        self.assertFalse(page["detail"]["visible"] or page["detail"]["canEnd"])

    def test_cached_navigation_rechecks_visibility_and_identity(self):
        self.task(20, "editor")
        self.task(21, "helper", parent=20)
        query = dict(mode="apps", sort="pid", windows=[dict(pid=20, app="Editor")])
        group, = self.jobs.poll(1, query)["rows"]
        query["expanded"] = group["key"]
        _, first, second = self.jobs.view(query)["rows"]
        query["selected"] = first["key"]
        with patch.object(self.jobs, "_build_listing", side_effect=AssertionError):
            self.assertTrue(self.jobs.view(query)["detail"]["canEnd"])
            page = self.jobs.view(dict(query, limit=1, offset=2))
            self.assertEqual(page["rows"], [second])
            self.assertFalse(page["detail"]["visible"])
            self.assertFalse(page["detail"]["canEnd"])
            self.assertEqual(self.jobs.signal(first["key"], False), "missing")
            query["selected"] = second["key"]
            self.assertTrue(self.jobs.view(query)["detail"]["canEnd"])
        self.task(21, "replacement", parent=20, start=2 * jobs._HZ)
        self.assertNotIn("detail", self.jobs.poll(2, query))
        self.assertEqual(self.jobs.signal(second["key"], False), "missing")
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_only_displayed_processes_and_selections_need_action_checks(self):
        self.task(20, "editor")
        self.task(21, "helper", parent=20)
        self.task(22, "daemon", uid=1001)
        query = dict(mode="apps", windows=[dict(pid=20, app="Editor", title=" File   one ", workspace="4")])
        with patch.object(jobs._Process, "actionable", autospec=True, side_effect=jobs._Process.actionable) as check:
            group, background = self.jobs.poll(1, query)["rows"]
            self.assertEqual((group["members"], background["members"]), (2, 1))
            check.assert_not_called()
            key = f"21:{jobs._HZ}"
            detail = self.jobs.view(dict(query, selected=key))["detail"]
            self.assertEqual((detail["name"], detail["user"], detail["state"], detail["age"]),
                             ("helper", "user1000", "S", 199))
            self.assertEqual((detail["title"], detail["workspace"]), ("File one", "4"))
            self.assertFalse(detail["visible"] or detail["canEnd"])
            self.assertEqual(self.jobs.signal(key, False), "missing")
            check.assert_called_once_with(self.jobs._processes[21])
            check.reset_mock()
            flat = dict(mode="processes", limit=1, sort="pid")
            row, = self.jobs.view(flat)["rows"]
            self.assertEqual(row["pid"], 20)
            row["name"] = "caller edit"
            self.assertEqual(self.jobs.view(flat)["rows"][0]["name"], "editor")
            check.assert_called_once_with(self.jobs._processes[20])

    def test_collapsed_children_need_no_display_rows_until_selected_or_searched(self):
        self.task(20, "writer")
        self.task(21, "helper", parent=20)
        self.task(22, "other", uid=1001)
        query = dict(mode="apps", mine=True, windows=[dict(pid=20, app="Editor")])
        with patch.object(jobs._Member, "row", autospec=True, side_effect=jobs._Member.row) as render:
            group, = self.jobs.poll(1, query)["rows"]
            self.assertEqual(group["members"], 2)
            self.assertNotIn("detail", self.jobs.view(dict(query, selected=f"22:{jobs._HZ}")))
            render.assert_not_called()
            result = self.jobs.view(dict(query, selected=f"21:{jobs._HZ}"))
            self.assertEqual(result["selectedParent"], group["key"])
            self.assertFalse(result["detail"]["canEnd"])
            self.assertNotIn("member", result["detail"])
            self.assertEqual(render.call_count, 1)
            self.assertEqual(self.jobs.view(dict(query, search="helper"))["rows"], [group])
            self.assertEqual(render.call_count, 3)

    def test_group_and_selection_pages_track_live_order(self):
        self.task(20, "editor", pages=2)
        self.task(21, "renderer", parent=20, pages=1)
        self.task(22, "reader", pages=5)
        self.task(23, "writer", pages=4)
        query = dict(mode="apps", sort="memory", limit=2, offset=2,
                     windows=[dict(pid=20, app="Editor"), dict(pid=22, app="Reader"), dict(pid=23, app="Writer")])
        editor, = self.jobs.poll(1, query)["rows"]
        query["expanded"] = editor["key"]
        _, child = self.jobs.view(query)["rows"]
        query.update(offset=4, selected=child["key"])
        page = self.jobs.view(query)
        self.assertEqual((page["parentOffset"], page["selectedOffset"]), (2, 2))
        self.assertFalse(page["detail"]["canEnd"])
        self.task(20, "editor", pages=10)
        page = self.jobs.poll(2, query)
        self.assertNotIn("parent", page)
        self.assertEqual(page["selectedOffset"], 0)
        self.assertFalse(page["detail"]["canEnd"])
        self.assertEqual(self.jobs.signal(child["key"], False), "missing")
        page = self.jobs.view(dict(query, offset=2))
        self.assertEqual((page["parent"]["key"], page["parentOffset"]), (editor["key"], 0))
        page = self.jobs.view(dict(query, offset=page["selectedOffset"]))
        self.assertEqual(page["detail"]["key"], child["key"])
        self.assertTrue(page["detail"]["canEnd"])
        self.assertNotIn("selectedOffset", page)
        self.open_pid.assert_not_called()

    def test_selected_child_moves_to_another_app_then_its_pid_is_reused(self):
        self.task(20, "editor")
        self.task(21, "helper", parent=20)
        query = dict(mode="apps", sort="name", windows=[dict(pid=20, app="Editor")])
        editor, = self.jobs.poll(1, query)["rows"]
        query.update(expanded=editor["key"], selected=f"21:{jobs._HZ}")
        self.assertTrue(self.jobs.view(query)["detail"]["canEnd"])

        query["windows"].append(dict(pid=21, app="Viewer"))
        moved = self.jobs.poll(2, query)
        viewer = next(row["key"] for row in moved["rows"] if row["name"] == "Viewer")
        self.assertEqual(moved["selectedParent"], viewer)
        self.assertNotIn("selectedOffset", moved)
        self.assertFalse(moved["detail"]["visible"] or moved["detail"]["canEnd"])
        self.assertEqual(self.jobs.signal(query["selected"], False), "missing")
        filtered = self.jobs.view(dict(query, search="Editor"))
        self.assertNotIn("selectedParent", filtered)
        self.assertNotIn("selectedOffset", filtered)

        query.update(expanded=viewer, limit=1)
        first = self.jobs.view(query)
        self.assertNotIn("selectedParent", first)
        self.assertFalse(first["detail"]["visible"] or first["detail"]["canEnd"])
        found = self.jobs.view(dict(query, offset=first["selectedOffset"]))
        self.assertNotIn("selectedParent", found)
        self.assertTrue(found["detail"]["visible"] and found["detail"]["canEnd"])

        self.task(21, "replacement", parent=20, start=2 * jobs._HZ)
        gone = self.jobs.poll(3, dict(query, expanded=editor["key"]))
        self.assertNotIn("detail", gone)
        self.assertNotIn("selectedParent", gone)
        self.assertNotIn("selectedOffset", gone)
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_cached_collapsed_app_cannot_signal_a_previously_visible_child(self):
        self.task(20, "editor")
        self.task(21, "helper", parent=20)
        query = dict(mode="apps", windows=[dict(pid=20, app="Editor")])
        group, = self.jobs.poll(1, query)["rows"]
        expanded = dict(query, expanded=group["key"])
        child = next(row["key"] for row in self.jobs.view(expanded)["rows"] if row["pid"] == 21)
        self.assertTrue(self.jobs.view(dict(expanded, selected=child))["detail"]["canEnd"])
        self.jobs.view(query)
        with patch.object(self.jobs, "_build_listing", side_effect=AssertionError):
            page = self.jobs.view(dict(query, selected=child))
            self.assertNotIn("selectedOffset", page)
            detail = page["detail"]
            self.assertFalse(detail["visible"])
            self.assertFalse(detail["canEnd"])
            for force in (False, True):
                self.assertEqual(self.jobs.signal(child, force), "missing")
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_listing_invalidates_on_window_filter_and_order_changes(self):
        self.task(20, "writer", pages=5, group="/job")
        self.task(21, "helper", parent=20)
        self.task(22, "other", uid=1001)
        query = dict(mode="apps", windows=[dict(pid=20, app="Editor")], sort="name")
        group, _ = self.jobs.poll(1, query)["rows"]
        self.assertEqual(group["members"], 2)
        query["windows"][0]["title"] = "Document"
        self.assertEqual(self.jobs.view(query)["rows"][0]["title"], "Document")
        query["mode"] = "processes"
        self.assertEqual(self.jobs.view(query)["count"], 3)
        query["mine"] = True
        self.assertEqual(self.jobs.view(query)["count"], 2)
        query["asc"] = False
        self.assertEqual(self.jobs.view(query)["rows"][0]["pid"], 20)
        query["sort"] = "pid"
        self.assertEqual(self.jobs.view(query)["rows"][0]["pid"], 21)
        query["scope"] = "/job"
        self.assertEqual(self.jobs.view(query)["count"], 1)
        query["search"] = "absent"
        self.assertEqual(self.jobs.view(query)["count"], 0)

    def test_cgroup_app_limits_and_optional_psi(self):
        group = "/user.slice/app-org.example.Reader-123.scope"
        self.task(42, group=group)
        self.task(43, group=group)
        directory = self.cg / group[1:]
        directory.mkdir(parents=True)
        (directory / "memory.current").write_text("800")
        (directory / "memory.max").write_text("max")
        (directory.parent / "memory.max").write_text("1200")
        (directory / "memory.pressure").write_text("some avg10=1.25 avg60=0.00 total=111\n")
        row, = self.jobs.poll(1, {"mode": "apps"})["rows"]
        self.assertEqual(row["name"], "org.example.Reader")
        detail = self.jobs.view({"mode": "apps", "selected": row["key"]})["detail"]
        self.assertIn(["Cgroup memory", 800, "B"], detail["facts"])
        self.assertIn(["Memory limit", 1200, "B"], detail["facts"])
        self.assertIn(["Memory pressure (10 s)", 1.25, "%"], detail["facts"])

    def test_uid_transition_or_no_pidfds_disables_end(self):
        folder = self.task(20)
        (folder / "status").write_text("Pid:\t20\nUid:\t1000\t0\t0\t0\n")
        row, = self.jobs.poll(1, {})["rows"]
        self.assertFalse(row["canEnd"])
        self.assertEqual(self.jobs.signal(row["key"], True), "denied")
        self.task(20)
        with patch.object(jobs, "_HAS_PIDFD", False):
            row, = self.jobs.poll(2, {})["rows"]
            self.assertFalse(row["canEnd"])
            self.assertEqual(self.jobs.signal(row["key"], True), "denied")
        self.open_pid.assert_not_called()
        self.send.assert_not_called()

    def test_signal_requires_visible_eligible_verified_identity(self):
        self.task(20)
        self.task(21, "systemd")
        self.task(22, "Hyprland")
        self.task(23, uid=1001)
        self.task(24, "launcher")
        self.task(999, parent=24)
        rows = self.jobs.poll(1, {"sort": "pid", "asc": True})["rows"]
        target = rows[0]["key"]
        for row in rows[1:]:
            self.assertFalse(row["canEnd"])
            self.assertEqual(self.jobs.signal(row["key"], False), "denied")
        detail = self.jobs.view({"search": "Hyprland", "selected": target})["detail"]
        self.assertFalse(detail["canEnd"])
        self.assertFalse(detail["visible"])
        self.assertEqual(self.jobs.signal(target, True), "missing")
        self.open_pid.assert_not_called()
        self.jobs.view({})
        original_close = os.close
        with patch.object(os, "close", side_effect=lambda fd: None if fd == 123456 else original_close(fd)):
            for change in [{"start": 2}, {"name": "renamed"}, {"uid": 1001}]:
                self.task(20, **change)
                self.assertEqual(self.jobs.signal(target, False), "missing")
            self.send.assert_not_called()
            self.task(20)
            self.assertEqual(self.jobs.signal(target, False), "sent")
            self.send.assert_called_once_with(123456, signal.SIGTERM)
            self.assertEqual(self.jobs.signal(target, True), "sent")
            self.send.assert_called_with(123456, signal.SIGKILL)
            self.open_pid.side_effect = ProcessLookupError
            self.assertEqual(self.jobs.signal(target, True), "missing")
            self.open_pid.side_effect = PermissionError
            self.assertEqual(self.jobs.signal(target, False), "denied")
