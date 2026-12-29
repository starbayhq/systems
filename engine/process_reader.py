"""Optional Linux pidfd support for repeated, read-only process scans."""

import fcntl
import os
import resource
import struct


# Linux UAPI pidfd.h, PIDFD_GET_INFO with the original 64-byte layout.
# Request only the always-returned fields. Older kernels reject this ioctl.
_GET_INFO = 0xC040FF0B
_REQUEST = bytes(64)
_PID, _CREDS, _CGROUP = 1, 2, 4
_unpack = struct.Struct("=QQII4xI4xI4xI4xI").unpack_from
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")


class Stat:
    """Parsed /proc/PID/stat fields. No identity or rate decisions are cached."""

    __slots__ = ("comm", "start", "parent", "state", "threads", "memory", "ticks", "user_ticks", "kernel")

    def __init__(self, data):
        # comm itself can contain spaces and parentheses. RSS is the last
        # field we consume, so leave the rest of the record unsplit.
        end = data.rindex(b")")
        self.comm = data[data.index(b"(", 0, end) + 1:end]
        fields = data[end + 1:].split(None, 22)
        self.state = fields[0].decode()
        self.parent = int(fields[1])
        self.kernel = int(fields[6]) & 0x200000  # PF_KTHREAD
        self.user_ticks = int(fields[11])
        system = int(fields[12])
        self.ticks = self.user_ticks + system if self.user_ticks >= 0 and system >= 0 else None
        self.threads = int(fields[17])
        self.start = int(fields[19])
        pages = int(fields[21])
        self.memory = pages * PAGE_SIZE if pages >= 0 else None


def owned(uid, same, user, kernel):
    return same and uid == user != 0 and not kernel


def _identity(info, pid):
    # Skip the parent PID and the four GIDs. Never use a field without
    # checking its presence in the returned mask.
    mask, group, tid, tgid, real, effective, saved, fs = _unpack(info)
    if mask & (_PID | _CREDS) != (_PID | _CREDS) or tid != pid or tgid != pid:
        raise ValueError("Incomplete process identity")
    return real, real == effective == saved == fs, group if mask & _CGROUP else None


def local_pids(proc="/proc"):
    """Only a local proc mount uses the same PID numbering as pidfd_open."""
    try:
        with open(os.path.join(proc, "self/status"), "rb", buffering=4096) as status:
            for line in status:
                if line.startswith(b"NSpid:"):
                    # On an ancestor mount even identical numbers are ambiguous.
                    return line.split() == [b"NSpid:", str(os.getpid()).encode()]
    except OSError:
        pass
    return False


def capacity() -> int | None:
    """Number of pairs to retain. Zero allows temporary pairs, None means plain procfs."""
    if not hasattr(os, "pidfd_open") or os.access not in os.supports_effective_ids or not local_pids():
        return None
    try:
        pid = os.getpid()
        if not os.access("/proc/self/io", os.R_OK, effective_ids=True):
            return None
        fd = os.pidfd_open(pid)
        try:
            if _identity(fcntl.ioctl(fd, _GET_INFO, _REQUEST), pid)[0] != os.getuid():
                return None
        finally:
            os.close(fd)
        limit = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        if limit == resource.RLIM_INFINITY:
            return 1024
        free = limit - len(os.listdir("/proc/self/fd"))
        # A temporary reader needs just the pidfd, directory and one file.
        # Keep the full reserve for other collectors between scans.
        if free < 3:
            return None
        return min(1024, max(0, free - 128) // 2)
    except (OSError, ValueError, NotImplementedError):
        return None


class ProcessFiles:
    """Pin one process and its proc directory, never an open counter file."""

    __slots__ = ("pidfd", "directory", "_data", "_kernel", "previous",
                 "_info", "_user", "_group", "io_data")

    def __init__(self, pid, path):
        # Pin before opening procfs. The subsequent identity call must still
        # find this PID alive after reading stat, including on the first scan.
        self.pidfd = self.directory = None
        self.io_data = self._data = self.previous = None
        self.pidfd = os.pidfd_open(pid)
        try:
            self.directory = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
        except OSError:
            # The process may have exited, or the caller may be retrying
            # under descriptor pressure while the traceback still exists.
            self.close()
            raise

    def close(self):
        descriptors = self.directory, self.pidfd
        self.directory = self.pidfd = None
        self._info = self.io_data = self._data = self.previous = None
        for fd in descriptors:
            if fd is not None:
                os.close(fd)

    # Also release partially opened sets and handles left at panel exit.
    __del__ = close

    def sample(self, pid, user, data):
        raw = fcntl.ioctl(self.pidfd, _GET_INFO, _REQUEST)
        last = self.previous
        # Even unchanged counters must pass a fresh PIDFD_GET_INFO.
        # Compare the complete response, including both PIDs, all UIDs and
        # the returned field mask. Only reuse an already validated record.
        if (last is not None and data == self._data and raw == self._info
                and last.pid == pid and self._user == user):
            return last, last.uid, last.owned, self._group
        uid, same, group = _identity(raw, pid)
        if last is None or data != self._data:
            stat = Stat(data)
            self._data = data
            self._kernel = stat.kernel
        else:
            stat = last
        self.previous = None
        self._info, self._user, self._group = raw, user, group
        return stat, uid, owned(uid, same, user, self._kernel), group
