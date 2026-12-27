"""Count traffic observed since the first sample in this login."""

from collections import namedtuple
import fcntl
import json
import os
import re
import stat
import time
from pathlib import Path


_LIMIT = 65536
_Point = namedtuple("_Point", "stamp links day read_start confirmed")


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


def _credits(state, counts):
    # Checkpoints written before reset reconciliation carry no corrections.
    pair = state.get("recovered")
    return tuple(pair) if _valid(pair) and all(a <= b for a, b in zip(pair, counts)) else (0, 0)


def _changes(previous, current, *, resets=None):
    """Count only comparable counters, flagging gaps in either direction."""
    delta = [0, 0]
    gap = previous.keys() != current.keys()
    for name in previous.keys() & current.keys():
        for i, value in enumerate(current[name]):
            change = value - previous[name][i]
            if change < 0:
                gap = True
                if resets is not None:
                    resets[i] = True
            else:
                delta[i] += change
    return delta, gap


class Observations:
    """Unpublished readings from a second view, never written by a reader."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._source = self._baseline = None
        self._published = None
        self.recovery = {}
        self._points = []
        self._first = False

    def recovered_bytes(self):
        return [sum(pair[i] for pair in self.recovery.values()) for i in (0, 1)]

    def _combine(self, deductions=(0, 0)):
        # A different reader can publish a correction without identifying
        # its dates. Keep any remainder, but don't guess which day it fits.
        days = [day for dates in self.recovery for day in dates]
        total = self.recovered_bytes()
        left = [max(0, count - used) for count, used in zip(total, deductions)]
        self.recovery.clear()
        if any(left) or not any(total):
            self.recovery[min(days), max(days)] = left

    def _reconcile(self, state, counts, day, credits):
        # Two samples on opposite sides of a reset can look like ordinary
        # growth to a slower writer. Compare both paths over *the same*
        # interval before dropping the reader's intermediate observations.
        previous, initial, start, credited = self._published
        stamp, links = state["last"], state["links"]
        continuous, read_start = state.get("continuousSince"), state.get("readStart")
        direct, gap = _changes(previous, links)
        written = [counts[i] - initial[i] for i in (0, 1)]
        # Another reader may have published the same correction. Ordinary
        # traffic, including bytes before a later reset, cannot retire it.
        if self.recovery and credits != credited:
            self._combine([max(0, new - old) for new, old in zip(credits, credited)])
        # Only a continuous writer interval can be subdivided this way.
        # A break could put a different adapter under the same name. The
        # final reads can also finish in the opposite order to their starts.
        if (gap or written != direct or not _time(continuous) or continuous > self._baseline
                or not _time(read_start) or not self._baseline <= read_start <= stamp):
            return
        covered = []
        for point in self._points:
            if point.stamp > read_start:
                break
            # Only failures during this interval can invalidate its evidence.
            if not point.confirmed:
                return
            covered.append(point.links)
        if not covered:
            return
        measured = [0, 0]
        reset = [False, False]
        for point in (*covered, links):
            delta, _ = _changes(previous, point, resets=reset)
            measured[0] += delta[0]
            measured[1] += delta[1]
            previous = point
        if any(reset):
            # Separate known corrections from a transfer spanning midnight.
            # The login counter has no calendar, so it uses a single bucket.
            extra = self.recovery.setdefault((start, day), [0, 0])
            for i in (0, 1):
                if reset[i]:
                    extra[i] += max(0, measured[i] - written[i])
            if len(self.recovery) > 16:
                self._combine()

    def matches(self, counts):
        return not self._published or self._published[1] == tuple(counts)

    def after(self, source, state, counts, day=""):
        # Discard all unpublished evidence on a different login, boot or
        # recording generation. Only replay non-overlapping later readings.
        stamp = state["last"]
        credits = _credits(state, counts)
        if self._baseline is not None and (self._source != source or stamp < self._baseline):
            self.reset()
        if self._published and (stamp > self._baseline or not self.matches(counts)):
            self._reconcile(state, counts, day, credits)
        self._source, self._baseline = source, stamp
        self._published = state["links"], tuple(counts), day, credits
        self._points = [point for point in self._points if point.stamp > stamp and point.read_start >= stamp]
        if len(self._points) == 1:
            self._first = True
        return self._points

    def remember(self, stamp, links, gap, read_start, day="", *, confirmed=True):
        # If the file could not be read, the next writer checkpoint may
        # predate this observation. Keep it for the tail but never use it
        # to revise a newer, confirmed checkpoint.
        # Within a continuous run the endpoints give the exact same delta.
        # Keep both sides of date changes, counter resets and read failures.
        points = self._points
        first = not points or gap or points[-1].day != day or points[-1].confirmed != confirmed
        if not first and not self._first:
            points.pop()
        points.append(_Point(stamp, links, day, read_start, confirmed))
        self._first = first
        if len(points) > 16:
            # Bound memory under extreme adapter churn. An empty baseline
            # marks the missing interval instead of counting across it.
            points.pop(0)
            points[0] = points[0]._replace(links={}, confirmed=False)


class Traffic:
    def __init__(self, persist=False, path=None, *, follow=False):
        self._started = self._last = self._saved = None
        self._continuous = self._read_start = None
        self._credited = (0, 0)
        self._bytes = [0, 0]
        self._previous = {}
        self._observed = Observations()
        self._path = path
        self._follow = follow
        self._retry_reader = False
        try:
            self._file = _state_file(path, follow) if persist else None
        except OSError:
            self._file = None
            self._retry_reader = follow

    def _following(self):
        return self._retry_reader or (self._file is not None and not self._file.writable())

    def _restore(self, now, handoff):
        try:
            state = json.loads(self._file.read(_LIMIT))
            started, last, counts, previous = (state[k] for k in ("started", "last", "bytes", "links"))
            # A closing window may have flushed a newer sample after this
            # window read the adapters. Never replace it with older counters.
            # A clock correction can put the start date in the future. The
            # file is scoped to this login and "last" uses monotonic time.
            if (_time(started) and started > 0
                    and _time(last) and (last <= now or handoff)
                    and _valid(counts) and isinstance(previous, dict)
                    and all(_valid(pair) for pair in previous.values())):
                # Reuse the projection if no new checkpoint arrived.
                if last == self._saved and started == self._started and self._observed.matches(counts):
                    if self._file.writable() and self._observed.recovery:
                        self._saved = None
                    return True
                self._started, self._last, self._saved = started, last, last
                self._bytes, self._previous = counts, previous
                since = state.get("continuousSince")
                self._continuous = since if _time(since) and since <= last else last
                self._read_start = state.get("readStart")
                self._credited = _credits(state, counts)
                tail = self._observed.after(started, state, counts)
                if self._observed.recovery:
                    extra = self._observed.recovered_bytes()
                    self._bytes = [n + add for n, add in zip(counts, extra)]
                    self._credited = tuple(n + add for n, add in zip(self._credited, extra))
                    self._continuous = last
                    if any(extra) and self._file.writable():
                        self._saved = None
                for point in tail:
                    self._advance(point.links, point.stamp, point.read_start)
                return True
        except OSError:
            # Do not overwrite an unread checkpoint with a projection.
            self._file.close()
            self._file = None
            self._retry_reader = self._follow
        except (ValueError, KeyError, TypeError, RecursionError):
            pass
        return False

    def _advance(self, current, now, read_start):
        delta, gap = _changes(self._previous, current)
        if gap or self._continuous is None:
            self._continuous = now
        self._bytes[0] += delta[0]
        self._bytes[1] += delta[1]
        self._last, self._previous, self._read_start = now, current, read_start
        return gap

    def _checkpoint(self):
        state = dict(started=self._started, last=self._last, bytes=self._bytes, links=self._previous,
                     continuousSince=self._continuous, readStart=self._read_start)
        if any(self._credited):
            state["recovered"] = self._credited
        return state

    def _flush(self):
        if self._file is None or not self._file.writable() or self._started is None or self._last == self._saved:
            return
        data = json.dumps(self._checkpoint(), separators=(",", ":")).encode()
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

    def sample(self, totals, now, *, checkpoint=False, wall=None, read_start=None):
        if read_start is None:
            read_start = now
        # Reject duplicates before reloading a reader's older checkpoint.
        valid = _time(now) and _time(read_start) and read_start <= now
        accepted = False
        if valid and (self._last is None or now > self._last):
            if wall is None:
                wall = time.time()
            # A second visible window can display the login total while its
            # peer owns the checkpoint. Retry for ownership on every sample
            # and always reload the writer's final reading before taking over.
            following = self._following()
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
                self._restore(now, following)
            if self._last is None or (now > self._last and read_start >= self._last):
                accepted = True
                current = {name: tuple(pair) for name, pair in totals.items() if _valid(pair)}
                if current and self._started is None:
                    self._started = wall
                gap = self._advance(current, now, read_start)
                # A temporary open or read error does not invalidate the
                # adapter counters. Keep them for the next successful read.
                if self._following():
                    self._observed.remember(now, current, gap, read_start, confirmed=self._file is not None)
                elif following and self._file is not None:
                    self._observed.reset()
                # A restart cannot reconstruct a reset from the older baseline.
                # A new reader must see any disconnects we just adopted
                # before it tries to compare its counters with this file.
                if following or checkpoint or gap or self._saved is None or now - self._saved >= 30:
                    self._flush()
        result = dict(download=self._bytes[0], upload=self._bytes[1], started=self._started,
                      persisted=self._file is not None and self._saved is not None)
        if result["persisted"] and valid and not accepted and self._saved > read_start:
            result["newerCheckpoint"] = True
        return result

    def yield_writer(self):
        """Let an active window keep observing counters during this one's pause."""
        if self._follow and self._file is not None and self._file.writable():
            self._flush()
            if self._started is not None and self._saved is None:
                return  # Keep the only copy until the next save attempt.
            self._observed.reset()
            if self._saved is not None:
                self._observed.after(self._started, self._checkpoint(), self._bytes)
            self._file.close()
            self._file = None
            self._retry_reader = True

    def close(self):
        try:
            if self._following() and (self._last != self._saved or self._observed.recovery):
                # A view going to sleep can be the last one left. Preserve
                # its observations only if the writer has already exited.
                if self._file is not None:
                    self._file.close()
                    self._file = None
                self._file = _state_file(self._path, False)
                if self._file is None or not self._restore(self._last, True):
                    return
            self._flush()
        except OSError:
            pass
        finally:
            self._retry_reader = False
            if self._file is not None:
                self._file.close()
                self._file = None
