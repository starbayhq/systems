"""One confirmed data-volume request, independent of the monitoring stream."""

import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from .volumes import Volumes


_SERVICE = "org.freedesktop.UDisks2"
_FILESYSTEM = _SERVICE + ".Filesystem"
_METHOD = {"mount": "Mount", "unmount": "Unmount"}


def _selected(op, token):
    # The UI supplies no executable, device path, mount point or options.
    probe = Volumes()
    rows = probe.sample(time.monotonic(), viewing=True)
    matches = [a for device in probe.devices for a in device.get("actions", ())
               if a["op"] == op and a["token"] == token]
    if len(matches) != 1:
        return None
    action, = matches
    path = rows[action["volume"]]["path"] if op == "unmount" else None
    return action, path


def _query(*args):
    result = subprocess.run(["/usr/bin/busctl", "--system", "--json=short", "--timeout=4s", *args],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True)
    return json.loads(result.stdout)["data"]


def _preflight(action, mounted):
    """Check UDisks' view as well as our mount namespace before requesting a change."""
    name = action["name"]
    if not re.fullmatch("[a-z][a-z0-9]+", name):
        return None
    obj = "/org/freedesktop/UDisks2/block_devices/" + name
    path = "/dev/" + name
    node = os.stat(path, follow_symlinks=False)
    block, = _query("call", _SERVICE, obj, "org.freedesktop.DBus.Properties", "GetAll", "s", _SERVICE + ".Block")
    # An fstab rule can send a mount to a configured system path.
    if (not stat.S_ISBLK(node.st_mode) or block["DeviceNumber"]["data"] != node.st_rdev
            or bytes(block["Device"]["data"]) != os.fsencode(path) + b"\0"
            or block["Size"]["data"] != action["size"] or block["IdType"]["data"] != action["fs"]
            or block["IdUsage"]["data"] != "filesystem" or block["HintIgnore"]["data"] is not False
            or block["Configuration"]["data"] != []):
        return None
    points = _query("get-property", _SERVICE, obj, _FILESYSTEM, "MountPoints")
    expected = [] if mounted is None else [list(os.fsencode(mounted) + b"\0")]
    return obj if points == expected else None


def _request(obj, op):
    # GDBus reports named errors even when the message is translated. Empty
    # options leave authorization to the desktop and never request force.
    try:
        reply = subprocess.run(["/usr/bin/gdbus", "call", "--system", "--interactive", "--timeout", "120",
                                "--dest", _SERVICE, "--object-path", obj,
                                "--method", _FILESYSTEM + "." + _METHOD[op], "{}"],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=125)
    except subprocess.TimeoutExpired:
        return "storage.unknown"
    if reply.returncode == 0:
        return "storage.mounted" if op == "mount" else "storage.unmountedDone"
    error = re.search(rb"GDBus\.Error:org\.freedesktop\.UDisks2\.Error\.([A-Za-z]+):", reply.stderr)
    code = error[1] if error else b""
    if code in (b"Cancelled", b"NotAuthorizedDismissed"):
        return "storage.cancelled"
    if code.startswith(b"NotAuthorized"):
        return "storage.denied"
    if code == b"DeviceBusy":
        return "storage.busy"
    if code in (b"AlreadyMounted", b"NotMounted"):
        return "storage.changed"
    return "storage.unknown" if not error else "storage.failed"


def run(op, token):
    if op not in _METHOD or not re.fullmatch("[0-9a-f]{64}", token):
        return "storage.changed"
    try:
        # One request per user across all panels and desktop instances.
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        info = runtime.lstat()
        if not runtime.is_absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return "storage.failed"
        lock = os.open(runtime / "starbay-systems-drive.lock",
                       os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):
                return "storage.failed"
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "storage.inProgress"
            target = _selected(op, token)
            if target is None:
                return "storage.changed"
            obj = _preflight(*target)
            if obj is None:
                return "storage.protected"
            if _selected(op, token) != target:
                return "storage.changed"
            return _request(obj, op)
        finally:
            os.close(lock)
    except (KeyError, ValueError, OSError, TypeError, subprocess.SubprocessError):
        return "storage.serviceUnavailable"
