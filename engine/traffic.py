"""Count traffic observed since the first sample in this login."""

import fcntl
import json
import os
import re
import stat
import time
from pathlib import Path


_LIMIT = 65536


def _state_file(path, follow):
    if path is None:
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        session = os.environ.get("XDG_SESSION_ID", "")
        if not runtime or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session):
            return None
        path = Path(runtime) / f"starbay-systems-traffic-{session}.json"
    path = Path(path)
    if not path.is_absolute():
        return None
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parent = os.fstat(directory)
        if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            return None
        flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(path.name, flags, 0o600, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            os.close(fd)
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not follow:
                raise
            return os.fdopen(fd, "rb", buffering=0)
        return os.fdopen(fd, "r+b", buffering=0)
    except OSError:
        os.close(fd)
        raise


def _counter(value):
    return type(value) is int and 0 <= value < 2**64


def _time(value):
    return type(value) in (int, float) and 0 <= value < 2**53


def _valid(pair):
    return isinstance(pair, (tuple, list)) and len(pair) == 2 and all(map(_counter, pair))


def _changes(previous, current):
    """Count only comparable counters, flagging gaps in either direction."""
    delta = [0, 0]
    gap = previous.keys() != current.keys()
    for name in previous.keys() & current.keys():
        for i, value in enumerate(current[name]):
            change = value - previous[name][i]
            if change < 0:
                gap = True
            else:
                delta[i] += change
    return delta, gap


class Traffic:
    def __init__(self, persist=False, path=None, *, follow=False):
        self._started = self._last = self._saved = None
        self._bytes = [0, 0]
        self._previous = {}
        self._path = path
        self._follow = follow
        self._retry_reader = False
        try:
            self._file = _state_file(path, follow) if persist else None
        except OSError:
            self._file = None
            self._retry_reader = follow

    def _restore(self, now, wall, handoff):
        try:
            state = json.loads(self._file.read(_LIMIT))
            started, last, counts, previous = (state[k] for k in ("started", "last", "bytes", "links"))
            # A closing window may have flushed a newer sample after this
            # window read the adapters. Never replace it with older counters.
            if (_time(started) and started > 0 and (started <= wall or started == self._started)
                    and _time(last) and (last <= now or handoff)
                    and _valid(counts) and isinstance(previous, dict)
                    and all(_valid(pair) for pair in previous.values())):
                # While the same checkpoint is on disk, keep what this
                # reader observed before a disconnect or reset. Always take
                # the writer's final baseline when acquiring the lock.
                if not self._file.writable() and last == self._saved and started == self._started:
                    return
                self._started, self._last, self._saved = started, last, last
                self._bytes, self._previous = counts, previous
        except OSError:
            # Do not overwrite an unread checkpoint with a projection.
            self._file.close()
            self._file = None
            self._retry_reader = self._follow
        except (ValueError, KeyError, TypeError, RecursionError):
            pass

    def _flush(self):
        if self._file is None or not self._file.writable() or self._started is None or self._last == self._saved:
            return
        state = dict(started=self._started, last=self._last, bytes=self._bytes, links=self._previous)
        data = json.dumps(state, separators=(",", ":")).encode()
        try:
            # Readers share the locked inode. Cover any old tail with JSON
            # whitespace in the same write so a reader between write and
            # truncate can still decode a shorter checkpoint.
            previous = min(_LIMIT, os.fstat(self._file.fileno()).st_size)
            payload = data.ljust(previous)
            self._file.seek(0)
            if self._file.write(payload) != len(payload):
                raise OSError("Incomplete traffic checkpoint")
            self._file.truncate(len(data))
            self._saved = self._last
        except OSError:
            # The previous checkpoint may predate a reset. Keep the lock
            # and retry from this baseline on the next sample.
            self._saved = None

    def sample(self, totals, now, *, checkpoint=False):
        # Reject duplicates before reloading a reader's older checkpoint.
        if _time(now) and (self._last is None or now > self._last):
            wall = time.time()
            # A second visible window can display the login total while its
            # peer owns the checkpoint. Retry for ownership on every sample
            # and always reload the writer's final reading before taking over.
            following = self._retry_reader or (self._file is not None and not self._file.writable())
            if following:
                if self._file is not None:
                    self._file.close()
                try:
                    self._file = _state_file(self._path, follow=True)
                    self._retry_reader = False
                except OSError:
                    # Keep this reading in memory and retry on the next one.
                    self._file = None
                    self._retry_reader = True
            if self._file is not None and (self._last is None or following):
                self._restore(now, wall, following)
            if self._last is None or now > self._last:
                current = {name: tuple(pair) for name, pair in totals.items() if _valid(pair)}
                if current and self._started is None:
                    self._started = wall
                delta, gap = _changes(self._previous, current)
                self._bytes[0] += delta[0]
                self._bytes[1] += delta[1]
                self._last, self._previous = now, current
                # A restart cannot reconstruct a reset from the older baseline.
                if checkpoint or gap or self._saved is None or now - self._saved >= 30:
                    self._flush()
        result = dict(download=self._bytes[0], upload=self._bytes[1], started=self._started,
                      persisted=self._file is not None and self._saved is not None)
        if result["persisted"] and _time(now) and self._saved > now:
            result["newerCheckpoint"] = True
        return result

    def close(self):
        self._flush()
        if self._file is not None:
            self._file.close()
            self._file = None
