"""Network history preference. Call only under the history directory lock."""

import os
import re
import stat


_MARKER = "network-recording"
_LIMIT = 128


def read_setting(directory):
    """Only an absent marker means the original, enabled-by-default policy."""
    try:
        fd = os.open(_MARKER, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        return True, None, None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > _LIMIT):
            raise PermissionError("Expected a private recording preference")
        value = os.read(fd, _LIMIT)
    finally:
        os.close(fd)
    stopped = re.fullmatch(rb"off(?: ([0-9a-f]{24}))?\n", value)
    if stopped:
        # Pre-revision installations stored just "off". Every subsequent
        # change gets a new revision, even when returning to off.
        return False, stopped[1].decode("ascii") if stopped[1] else "off", None
    match = re.fullmatch(rb"on ([0-9a-f]{24})(?: ([A-Za-z0-9_-]{1,64}) ([0-9eE+.-]{1,28}))?\n", value)
    if not match:
        raise ValueError("Unknown recording preference")
    start = None
    if match[2]:
        when = float(match[3])
        if not 0 <= when < 2**53:
            raise ValueError("Invalid recording start")
        start = match[2].decode("ascii"), when
    return True, match[1].decode("ascii"), start


def replace_private(directory, name, data, *, durable=False):
    """Publish in the locked directory, even if its path has been renamed."""
    temp = ".network-" + os.urandom(12).hex()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            if durable:
                out.flush()
                os.fsync(out.fileno())
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        if durable:
            os.fsync(directory)
    except BaseException:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass
        raise


def write_setting(directory, enabled, boot, now):
    # Before the first baseline is durable, a delayed measurement made
    # while recording was off must not become the new starting point.
    generation = os.urandom(12).hex()
    if enabled and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", boot):
        raise ValueError("Invalid boot ID")
    value = f"on {generation} {boot} {now}\n" if enabled else f"off {generation}\n"
    replace_private(directory, _MARKER, value.encode("ascii"), durable=True)
    return enabled, generation, (boot, now) if enabled else None


def finish_resume(directory, generation):
    # The checkpoint now carries the boot and monotonic time. Return to
    # the original preference format, compatible with earlier versions.
    replace_private(directory, _MARKER, f"on {generation}\n".encode("ascii"), durable=True)
