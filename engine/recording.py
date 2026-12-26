"""Network history preference. Call only under the history directory lock."""

import os
import re
import stat


_MARKER = "network-recording"


def read_setting(directory):
    """Only an absent marker means the original, enabled-by-default policy."""
    try:
        fd = os.open(_MARKER, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        return True, None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 64):
            raise PermissionError("Expected a private recording preference")
        value = os.read(fd, 64)
    finally:
        os.close(fd)
    if value == b"off\n":
        return False, None
    match = re.fullmatch(rb"on ([0-9a-f]{24})\n", value)
    if not match:
        raise ValueError("Unknown recording preference")
    return True, match[1].decode("ascii")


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


def write_setting(directory, enabled):
    # Each explicit restart gets a fresh generation. Until the checkpoint
    # matches it, even a crash or a missing adapter cannot bridge the gap.
    generation = os.urandom(12).hex() if enabled else None
    value = f"on {generation}\n".encode("ascii") if enabled else b"off\n"
    replace_private(directory, _MARKER, value, durable=True)
    return enabled, generation
