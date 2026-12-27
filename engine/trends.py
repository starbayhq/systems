"""Opt-in, local resource readings. Live graphs and network accounting are independent."""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import stat

from .traffic import _time


# Unix seconds. Each range includes the current, still incomplete bucket.
RANGES = {3600: 60, 86400: 900, 604800: 3600, 2592000: 21600}
_RETENTION = max(RANGES)
_RESOURCE = re.compile(r"(?:cpu|memory|gpu:[a-zA-Z0-9_.:-]{1,64})")
_ERRORS = (OSError, ImportError, ValueError, OverflowError, TypeError)


def _private(path, *, directory=False):
    info = path.lstat()
    valid = (stat.S_ISDIR(info.st_mode) if directory else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)
    if not valid or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Expected private resource history")
    return info.st_dev, info.st_ino


def _prepare(path):
    import sqlite3
    from tempfile import TemporaryDirectory

    # Initialize out of sight. A crash or two simultaneous first launches
    # must not leave a half-created database at the permanent path.
    with TemporaryDirectory(dir=path.parent) as stage:
        empty = Path(stage) / "new"
        empty.touch(mode=0o600)
        with closing(sqlite3.connect(empty)) as db, db:
            db.execute("PRAGMA auto_vacuum=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE settings (version INTEGER, enabled INTEGER, revision TEXT, since REAL)")
            db.execute("INSERT INTO settings VALUES (1, 0, '', 0)")
            db.execute("""CREATE TABLE readings (
                at INTEGER, meter TEXT, thermal INTEGER, mask INTEGER, n INTEGER, total REAL, peak REAL,
                PRIMARY KEY (at, meter, thermal)
            ) WITHOUT ROWID""")
        try:
            os.link(empty, path)
        except FileExistsError:
            pass


def _setting(db):
    rows = db.execute("SELECT version, enabled, revision, since FROM settings LIMIT 2").fetchall()
    if (len(rows) != 1 or rows[0][0] != 1 or rows[0][1] not in (0, 1)
            or not isinstance(rows[0][2], str)
            or not (re.fullmatch("[0-9a-f]{24}", rows[0][2]) or rows[0][1:] == (0, "", 0))
            or not _time(rows[0][3])):
        raise ValueError("Unknown resource history format")
    return bool(rows[0][1]), rows[0][2], rows[0][3]


def _values(meters):
    for meter in meters:
        if not isinstance(meter, dict) or meter.get("sleeping"):
            continue
        key = meter.get("key")
        if (not isinstance(key, str) or not _RESOURCE.fullmatch(key)
                or meter.get("kind") != key.partition(":")[0]):
            continue
        value = meter.get("value")
        if type(value) in (int, float) and 0 <= value <= 100:
            yield key, 0, value
        if key == "memory":
            continue
        for fact in meter.get("facts") or ():
            if (isinstance(fact, (list, tuple)) and len(fact) == 3
                    and fact[0] == "Temperature" and fact[2] == "°C"
                    and type(fact[1]) in (int, float) and -50 <= fact[1] <= 150):
                yield key, 1, fact[1]
                break


def _unseen(db, identity, readings):
    # Each bit represents a measured second in this UTC minute. A panel, a
    # second window and a baseline can publish in any order without counting
    # that second twice. A missing temperature doesn't consume a load slot.
    row = db.execute("SELECT mask, n FROM readings WHERE at=? AND meter=? AND thermal=?", identity).fetchone()
    mask = row[0] if row else 0
    if row and (type(mask) is not int or not 0 < mask < 1 << 60 or mask.bit_count() != row[1]):
        raise ValueError("Invalid resource sample mask")
    values = []
    for second, value in readings.items():
        if not mask & (1 << second):
            mask |= 1 << second
            values.append(value)
    if values:
        return mask, len(values), sum(values), max(values)


def _publish(db, pending, minute):
    # A dormant window may close long after another writer expired its rows.
    latest = db.execute("SELECT max(at) FROM readings").fetchone()[0]
    cutoff = max(minute, latest or minute) - _RETENTION + 60
    db.execute("DELETE FROM readings WHERE at < ?", (cutoff,))
    for identity, observations in pending.items():
        if identity[0] < cutoff:
            continue
        delta = _unseen(db, identity, observations)
        if delta:
            db.execute("""INSERT INTO readings VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (at, meter, thermal) DO UPDATE SET
                    mask=excluded.mask, n=n+excluded.n, total=total+excluded.total,
                    peak=max(peak, excluded.peak)""", identity + delta)


def _bucket(db, key, start, end):
    # The primary key starts with time. Aggregate one interval directly from
    # that range, avoiding a sort of up to 30 days of readings in memory.
    row = db.execute("""
        SELECT sum(n) FILTER (WHERE thermal=0), sum(total) FILTER (WHERE thermal=0),
               max(peak) FILTER (WHERE thermal=0),
               sum(n) FILTER (WHERE thermal=1), sum(total) FILTER (WHERE thermal=1),
               max(peak) FILTER (WHERE thermal=1),
               count(*) FILTER (WHERE thermal NOT IN (0,1) OR n IS NULL)
        FROM readings WHERE at BETWEEN ? AND ? AND meter=?""", (start, end, key)).fetchone()
    if row[-1]:
        raise ValueError("Invalid resource history channel")
    for thermal, (low, high) in enumerate(((0, 100), (-50, 150))):
        count, total, peak = row[3 * thermal:3 * thermal + 3]
        if count is None:
            continue
        if (type(count) is not int or not 0 < count <= end - start + 60
                or not low * count <= total <= high * count or not low <= peak <= high):
            raise ValueError("Invalid resource history readings")
        yield thermal, count, total, peak


def _history(db, pending, key, span, minute, cache):
    if (type(span) is not int or span not in RANGES or not isinstance(key, str)
            or not _RESOURCE.fullmatch(key)):
        cache.clear()
        return None
    step = RANGES[span]
    start = minute // step * step - span + step
    totals = {}
    if db is not None:
        # Read the version inside the same transaction as the settings and
        # buckets. data_version sees other writers, total_changes sees ours.
        # Keep just one chart, and never cache the pending overlay below.
        version = db.execute("PRAGMA data_version").fetchone()[0]
        snapshot = key, span, minute, version, db.total_changes
        if snapshot in cache:
            totals = cache[snapshot].copy()
        else:
            for at in range(start, start + span, step):
                end = min(at + step - 60, minute)
                for thermal, count, total, peak in _bucket(db, key, at, end):
                    totals[at, thermal] = count, total, peak
            cache.clear()
            cache[snapshot] = totals.copy()

        # Include this window's unpublished readings without writing just
        # because someone opened history or switched ranges.
        for identity, observations in pending.items():
            at, meter, thermal = identity
            if meter != key or not start <= at <= minute:
                continue
            delta = _unseen(db, identity, observations)
            if delta:
                _, n, value, high = delta
                bucket = at // step * step, thermal
                count, total, peak = totals.get(bucket, (0, 0, high))
                totals[bucket] = count + n, total + value, max(peak, high)

    rows = []
    for at in range(start, start + span, step):
        n, total, peak = totals.get((at, 0), (0, 0, None))
        tn, temp, temperature = totals.get((at, 1), (0, 0, None))
        rows.append(dict(at=at, count=n, average=total / n if n else None, peak=peak,
                         tempCount=tn, tempAverage=temp / tn if tn else None, tempPeak=temperature))
    return dict(key=key, span=span, start=start, step=step, buckets=len(rows), rows=rows)


class Trends:
    """Batch observations by minute and coordinate short commits across helpers."""

    def __init__(self, path=None):
        root = os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
        self.path = Path(path) if path else Path(root) / "systems/trends/history.sqlite3"
        self._default = path is None
        self._db = self._identity = self._revision = self._published = None
        self._pending = {}
        self._chart = {}

    def _reset(self):
        if self._db is not None:
            self._db.close()
        self._db = self._identity = self._revision = self._published = None
        self._pending.clear()
        self._chart.clear()

    def _file(self, create):
        if not self.path.is_absolute():
            raise ValueError("Expected absolute history path")
        parent = self.path.parent
        # Create systems/ itself with the same private mode the network
        # checkpoint requires, even when that checkpoint doesn't yet exist.
        for directory in ((parent.parent, parent) if self._default else (parent,)):
            if create:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            _private(directory, directory=True)
        try:
            identity = _private(self.path)
        except FileNotFoundError:
            if not create:
                raise
            identity = None
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                _private(self.path.with_name(self.path.name + suffix))
            except FileNotFoundError:
                pass
        return identity

    @contextmanager
    def _store(self, create=False):
        try:
            identity = self._file(create)
        except FileNotFoundError:
            self._reset()
            if create:
                raise
            yield None
            return
        if identity != self._identity:
            self._reset()

        # An untouched installation doesn't need SQLite or a state directory.
        import sqlite3

        try:
            if identity is None:
                _prepare(self.path)
                identity = _private(self.path)
            if self._db is None:
                self._db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True,
                                           timeout=0.04, isolation_level=None)
                self._identity = identity
                self._db.execute("PRAGMA trusted_schema=OFF")
                self._db.execute("PRAGMA temp_store=MEMORY")
                self._db.execute("PRAGMA secure_delete=ON")
            yield self._db
        except sqlite3.Error as error:
            raise OSError("Resource history unavailable") from error

    def enabled(self):
        """Cheap gate for the occasional bar sample. Rechecked at commit."""
        try:
            with self._store() as db:
                return db is not None and _setting(db)[0]
        except _ERRORS:
            return False

    def _observe(self, pending, meters, minute, second):
        # Keep even a succession of failed commits to two minutes of pending
        # readings. A sleep between two measurements must not drop the first.
        if minute != self._published and pending:
            minutes = {k[0] for k in pending}
            if minute not in minutes and len(minutes) > 1:
                newest = max(minutes)
                for key in list(pending):
                    if key[0] != newest:
                        del pending[key]
        for meter, thermal, value in _values(meters):
            readings = pending.setdefault((minute, meter, thermal), {})
            readings.setdefault(second, value)

    def sample(self, meters, now, wall, *, key="", span=0, recording=None, clear=False,
               expected_revision=None, still_current=None):
        """Only an explicit True starts recording. Clearing always switches it off."""
        clear = clear is True
        if type(recording) is not bool:
            recording = None
        changing = clear or recording is not None
        initial = expected_revision in (None, "")
        try:
            if not _time(now) or not _time(wall):
                raise ValueError("Invalid clock")
            minute = int(wall) // 60 * 60
            with self._store(recording is True and not clear and initial) as db:
                if db is None:
                    return dict(available=True, recording=False, revision="", cleared=clear and initial,
                                conflict=changing and not initial,
                                history=_history(None, {}, key, span, minute, self._chart))
                due = self._published is None or minute != self._published
                with db:
                    writing = changing or (due and (meters or self._pending))
                    db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
                    enabled, revision, since = _setting(db)
                    if revision != self._revision:
                        self._pending.clear()
                        self._revision = revision
                        self._published = None
                        due = True
                    # Compare inside the same transaction that would change
                    # consent. A stale Clear cannot erase a newer recording.
                    if changing and expected_revision not in (None, revision):
                        return dict(available=True, recording=enabled, revision=revision,
                                    cleared=False, conflict=True,
                                    history=_history(db, self._pending, key, span, minute, self._chart))
                    pending = self._pending
                    # The system could have slept while we waited for the
                    # transaction. A request to stop remains valid on wake.
                    if (clear or recording) and still_current is not None and not still_current():
                        raise ValueError("Expired resource history request")
                    if clear or (recording is not None and recording != enabled):
                        if clear:
                            db.execute("DELETE FROM readings")
                        elif enabled:
                            _publish(db, self._pending, minute)
                        enabled = not clear and recording is True
                        since = wall if enabled else 0
                        revision = os.urandom(12).hex()
                        db.execute("UPDATE settings SET enabled=?, revision=?, since=?", (enabled, revision, since))
                        # Stage this revision on its own until COMMIT succeeds.
                        # A rollback keeps previous readings and must discard
                        # any first sample whose opt-in did not take effect.
                        pending = {}
                        due = True
                    if enabled and wall >= since:
                        self._observe(pending, meters, minute, int(wall) % 60)
                    if enabled and due and pending:
                        _publish(db, pending, minute)
                    history = _history(db, pending, key, span, minute, self._chart)
                if due:
                    self._published = minute if pending or not enabled else None
                    self._pending.clear()
                self._revision = revision
                return dict(available=True, recording=enabled, revision=revision,
                            cleared=clear, conflict=False, history=history)
        except _ERRORS:
            # A failed COMMIT can roll back rows just read by this window.
            self._chart.clear()
            return dict(available=False, recording=None, revision="", cleared=False, conflict=False, history=None)

    def close(self):
        try:
            if self._pending:
                with self._store() as db:
                    if db is not None and self._pending:
                        with db:
                            db.execute("BEGIN IMMEDIATE")
                            enabled, revision, _ = _setting(db)
                            if enabled and revision == self._revision:
                                _publish(db, self._pending, max(k[0] for k in self._pending))
        except _ERRORS:
            pass
        finally:
            self._reset()
