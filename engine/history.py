"""Local network accounting. Preserve measured bytes even across a date boundary."""

from datetime import date
import fcntl
import json
import os
from pathlib import Path
import stat

from .recording import finish_resume, read_setting, replace_private, write_setting
from .traffic import Observations, _changes, _credits, _time, _valid

_LIMIT = 131072
_DAYS, _MONTHS = 90, 24
_ERRORS = (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError)


def _day(wall):
    if not _time(wall):
        raise ValueError("Invalid clock")
    return date.fromtimestamp(wall).isoformat()


def _verify(data):
    # Never replace damaged or newer state with a fresh zero baseline.
    if (not isinstance(data, dict) or data["version"] != 1 or not _time(data["last"])
            or not isinstance(data["boot"], str) or not data["boot"]
            or not _valid(data["total"]) or type(data["partial"]) is not bool):
        raise ValueError("Unknown network history format")
    _day(data["started"])
    date.fromisoformat(data["day"])
    if data["day"] not in data["days"] or data["day"][:7] not in data["months"]:
        raise ValueError("Missing current calendar period")
    for field, limit in (("days", _DAYS), ("months", _MONTHS), ("links", 512)):
        rows = data[field]
        if not isinstance(rows, dict) or len(rows) > limit:
            raise ValueError("Invalid history table")
        for name, pair in rows.items():
            if not _valid(pair):
                raise ValueError("Invalid transfer counts")
            if field != "links":
                date.fromisoformat(name + ("-01" if field == "months" else ""))
    gaps = data.get("gaps", {})
    if (not isinstance(gaps, dict) or any(
            value is not True or (key != "total" and key not in data["days"] and key not in data["months"])
            for key, value in gaps.items())):
        raise ValueError("Invalid history gaps")


def _legacy_details(data):
    # An old partial flag alone says nothing about the cause. Recover just
    # one identifiable boundary, with every day still present and all counts
    # reconciling in both directions. Never split the bytes between dates.
    days, gaps = data["days"], data["gaps"]
    # A restart before the very first checkpoint can mark a day and month
    # without affecting the running total, which only starts at that point.
    if not data["partial"] or "total" in gaps or data.get("generation") is not None:
        return {}
    marked = [day for day in days if day in gaps]
    if len(marked) != 2:
        return {}
    left, right = min(marked), max(marked)
    first, last = min(days), max(days)
    if (first != _day(data["started"]) or last != data["day"]
            or (date.fromisoformat(last) - date.fromisoformat(first)).days + 1 != len(days)
            or (date.fromisoformat(right) - date.fromisoformat(left)).days != 1):
        return {}
    same_month = left[:7] == right[:7]
    expected = {left, right} if same_month else {left, right, left[:7], right[:7]}
    if gaps.keys() != expected:
        return {}
    remainder = data["total"][:]
    months = {}
    for day, counts in days.items():
        _add(months.setdefault(day[:7], [0, 0]), counts)
        remainder[0] -= counts[0]
        remainder[1] -= counts[1]
    if not _valid(remainder) or not any(remainder):
        return {}
    if same_month:
        _add(months[left[:7]], remainder)
    if months != data["months"]:
        return {}
    return {key: {"unassigned": remainder[:]} for key in gaps}


def _details(data):
    # Older v1 writers retain unknown fields, even after a gap or eviction.
    # Trust these explanations only for the checkpoint that published them.
    if "details" not in data:
        return _legacy_details(data)
    stamp = data["detailsAt"]
    if (not isinstance(stamp, list) or len(stamp) != 2 or not isinstance(stamp[0], str)
            or not stamp[0] or not _time(stamp[1])):
        raise ValueError("Invalid history detail timestamp")
    if stamp != [data["boot"], data["last"]]:
        return _legacy_details(data)
    details = data["details"]
    if not isinstance(details, dict):
        raise ValueError("Invalid history details")
    for key, note in details.items():
        if (key not in data["gaps"] or not isinstance(note, dict) or not note
                or note.keys() - {"gap", "unassigned"} or note.get("gap", True) is not True):
            raise ValueError("Invalid history detail")
        if "unassigned" in note:
            pair = note["unassigned"]
            counts = data["days"].get(key) or data["months"].get(key)
            if (not counts or not _valid(pair) or not any(pair)
                    or any(a + b > total for a, b, total in zip(pair, counts, data["total"]))):
                raise ValueError("Invalid unassigned counts")
    return details


def _lock(path, follow):
    # A directory lock survives atomic file replacement. Never wait on another bar.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Expected a private directory")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not follow:
                raise
            return fd, True
        return fd, False
    except OSError:
        os.close(fd)
        raise


def _load(path, directory, *, retry_replaced=False):
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if retry_replaced and info.st_nlink == 0:
            # A writer replaced the file between open and fstat. Reopen
            # once and apply the usual privacy checks to the new file.
            return _load(path, directory)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > _LIMIT):
            raise PermissionError("Expected a private checkpoint")
        data = json.loads(os.read(fd, _LIMIT))
        _verify(data)
        # Old checkpoints noted missing readings without saying when. Keep
        # that caveat on the cumulative figure without guessing dates.
        gaps = data.setdefault("gaps", {})
        if data["partial"] and not gaps:
            gaps["total"] = True
        data["details"] = _details(data)
        return data
    finally:
        os.close(fd)


def _save(path, directory, data, *, durable=False):
    data["detailsAt"] = [data["boot"], data["last"]]
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    if len(payload) > _LIMIT:
        raise ValueError("Checkpoint too large")
    replace_private(directory, path.name, payload, durable=durable)


def _add(pair, delta):
    pair[0] += delta[0]
    pair[1] += delta[1]


def _mark(data, period, gap, unassigned=None):
    # Keep the v1 marks for older readers. A new boundary cannot explain
    # away an earlier unknown caveat on the same period.
    if period in data["gaps"] and period not in data["details"] and not gap:
        return
    data["gaps"][period] = True
    note = data["details"].setdefault(period, {})
    if gap:
        note["gap"] = True
    if unassigned:
        _add(note.setdefault("unassigned", [0, 0]), unassigned)


def _recover(data, first, last, extra):
    """Preserve a reader's evidence of a reset missed between two saves."""
    if any(extra):
        data["recovered"] = [n + add for n, add in zip(_credits(data, data["total"]), extra)]
    _add(data["total"], extra)
    _mark(data, "total", True)
    data["partial"] = True
    data["continuousSince"] = data["last"]
    for field, length in (("days", 10), ("months", 7)):
        start, end = first[:length], last[:length]
        rows = data[field]
        if start == end and start in rows:
            _add(rows[start], extra)
        # Never guess which side of midnight the additional bytes belong to.
        uncertain = extra if start != end and any(extra) else None
        for key in {start, end} & rows.keys():
            _mark(data, key, True, uncertain)


def _advance(data, links, boot, now, wall, day, session, generation, read_start):
    month = day[:7]
    delta = [0, 0]
    existing = data is not None
    gap = generation is not None and (data is None or data.get("generation") != generation)
    if data is None:
        start = wall
        if not gap and session and session.get("persisted") and _time(session.get("started")):
            seed = [session.get("download"), session.get("upload")]
            if 0 < session["started"] <= wall and _valid(seed) and _day(session["started"]) == day:
                start, delta = session["started"], seed
        data = dict(version=1, started=start, total=[0, 0], days={}, months={}, day=day,
                    partial=False, gaps={}, details={})
    elif boot == data["boot"] and now <= data["last"]:
        # Even a new recording generation must not adopt a late reading
        # from before the stop as its baseline.
        return data, False
    elif gap or boot != data["boot"]:
        gap = True
    else:
        delta, gap = _changes(data["links"], links)

    if gap or not _time(data.get("continuousSince")):
        data["continuousSince"] = now
    data.update(boot=boot, last=now, links=links, readStart=read_start)
    if generation is not None:
        data["generation"] = generation
    gaps = data["gaps"]
    # With no earlier checkpoint the running total starts here.
    if gap and existing:
        _mark(data, "total", gap)

    _add(data["total"], delta)
    # There is no evidence for which side of midnight a transfer belongs to.
    # Keep a same-month delta in its month, and every delta in the overall total.
    for field, key, limit in (("days", day, _DAYS), ("months", month, _MONTHS)):
        rows = data[field]
        previous = data["day"][:len(key)]
        if links:
            # A disconnected device is not evidence of zero usage that day.
            counts = rows.setdefault(key, [0, 0])
            if previous == key:
                _add(counts, delta)
        unassigned = delta if previous != key and any(delta) else None
        if gap or unassigned:
            _mark(data, previous, gap, unassigned)
            if previous != key and key in rows:
                _mark(data, key, gap, unassigned)
        if len(rows) > limit:
            oldest = min(k for k in rows if k != key)
            del rows[oldest]
            gaps.pop(oldest, None)
            data["details"].pop(oldest, None)
    data["partial"] = bool(gaps)
    if links:
        data["day"] = day
    return data, gap


def _summary(data, day, known_day):
    def explain(target, period, suffix=""):
        note = data["details"].get(period)
        if note:
            if "gap" in note:
                target["gap" + suffix] = True
            if "unassigned" in note:
                target["unassigned" + suffix] = note["unassigned"][:]

    today = data["days"].get(day)
    month = data["months"].get(day[:7])
    gaps = data["gaps"]
    result = dict(day=day, started=data["started"], partial=data["partial"], total=data["total"][:],
                  partialToday=day in gaps, partialMonth=day[:7] in gaps, partialTotal="total" in gaps,
                  today=today and today[:], month=month and month[:])
    explain(result, day, "Today")
    explain(result, day[:7], "Month")
    explain(result, "total", "Total")
    if known_day == day:
        return result
    for key in ("days", "months"):
        result[key] = []
        for period, pair in sorted(data[key].items(), reverse=True):
            row = dict(date=period, download=pair[0], upload=pair[1])
            if period in gaps:
                row["partial"] = True
                explain(row, period)
            result[key].append(row)
    return result


class History:
    """One bounded checkpoint shared by bar instances and the panel."""

    def __init__(self, path=None, boot=None, *, follow=False):
        root = os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
        self.path = Path(path) if path else Path(root) / "systems/network-history.json"
        self.boot = boot
        self.follow = follow
        self.read_only = False
        self.recording = self.revision = None
        self._data = self._saved = self._directory = None
        self._observations = Observations()
        self._projection = None
        self._calendar = None

    def _boot_id(self):
        if not self.boot:
            self.boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if not self.boot:
            raise ValueError("Missing boot ID")
        return self.boot

    def sample(self, totals, now, wall, session=None, *, known_day=None, recording=None,
               expected_revision=None, checkpoint=False, read_start=None, still_current=None):
        """Only an explicit boolean changes the preference. Never sample while off."""
        self.recording = self.revision = None
        self.read_only = False
        if read_start is None:
            read_start = now
        # A failed counter read cannot start or advance history. An explicit
        # stop still has the owner's lock and revision to validate it.
        timed = _time(now) and _time(read_start) and read_start <= now
        if not self.path.is_absolute() or (not timed and recording is not False):
            return None
        try:
            if self._directory is None:
                # One owner across panel instances, baseline timers and toggles.
                directory, self.read_only = _lock(self.path, self.follow)
                if self.read_only:
                    try:
                        if not timed:
                            return None
                        return self._preview(directory, totals, now, wall, known_day, checkpoint, read_start)
                    finally:
                        os.close(directory)
                self._directory = directory
            enabled, generation, resume = read_setting(self._directory)
            # The control must still describe the preference seen when
            # it was clicked. A stale "start" cannot undo a newer "stop".
            current = generation or "initial"
            if type(recording) is bool and recording != enabled and expected_revision in (None, current):
                if not recording:
                    # Preserve only the last reading made before the request.
                    # A failed checkpoint must not prevent turning recording off.
                    try:
                        self._flush()
                    except _ERRORS:
                        pass
                boot = self._boot_id() if recording else None
                if not recording or still_current is None or still_current():
                    enabled, generation, resume = write_setting(self._directory, recording, boot, now)
                    known_day = None
            self.recording = enabled
            self.revision = generation or "initial"
            if not enabled:
                # Re-read the committed checkpoint in case the final flush
                # failed. Ignore live counters and release the lock promptly.
                try:
                    if checkpoint or not timed:
                        return None
                    saved = _load(self.path, self._directory)
                    return self._report(saved, _day(wall), known_day) if saved else None
                finally:
                    self.close()
            if not timed:
                return None
            day = _day(wall)
            boot = self._boot_id()
            if resume and resume[0] == boot and read_start < resume[1] and current == self.revision:
                self.close()
                return None
            links = {name: list(pair) for name, pair in totals.items() if _valid(pair)}
            if len(links) > 512:
                return None
            if self._data is None:
                self._data = _load(self.path, self._directory)
                if self._data:
                    self._data = self._replay(self._data, generation)
                self._clear_preview()
            # A login handoff can include bytes newer than these adapters.
            # Wait for a matching seed rather than counting that tail twice.
            if self._data is None and (not links or (session and session.get("newerCheckpoint"))):
                self.close()
                return None
            old_day = self._data and self._data["day"]
            # If another view committed between opening and reading the
            # file, keep its baseline and wait for an unambiguous sample.
            if self._data and self._data["boot"] == boot and read_start < self._data["last"]:
                gap = False
            else:
                self._data, gap = _advance(self._data, links, self.boot, now, wall, day, session, generation,
                                           read_start)
            if resume and generation == self._data.get("generation"):
                self._flush(durable=True)
                finish_resume(self._directory, generation)
            elif checkpoint or gap or self._saved is None or now - self._saved >= 120 or old_day != self._data["day"]:
                self._flush()
            # A checkpoint sends no calendar. Leave any refresh pending
            # for the next visible sample, even if the clock changes back.
            if checkpoint:
                if old_day != self._data["day"]:
                    self._calendar = ()
                return None
            return self._report(self._data, day, known_day)
        except _ERRORS:
            # A reader can retry a temporary lock, preference or file
            # failure without losing previously confirmed observations.
            # Never retain new counters without verifying the setting.
            if self._projection and self._data is None:
                if self._directory is not None:
                    os.close(self._directory)
                    self._directory = None
                # A missing adapter list can still invalidate the old
                # baseline. Publish the gap only if consent is unchanged.
                last = self._projection[1]
                if not totals and last["links"] and now > last["last"] and read_start >= last["last"]:
                    _advance(last, {}, self.boot, now, None, last["day"], None, last.get("generation"), read_start)
                    self._observations.remember(now, {}, True, read_start, last["day"])
            elif self._data is None or self.recording is None:
                self.close()
            return None

    def _report(self, data, day, known_day, provisional=None):
        # Compact replies only update existing rows. Reconnects can insert
        # today after midnight, and a resumed writer can mark yesterday as
        # incomplete even when no adapter has returned yet.
        calendar = (day, day in data["days"], day[:7] in data["months"], data.get("generation"), provisional)
        if self._calendar is not None and self._calendar != calendar:
            known_day = None
        self._calendar = calendar
        return _summary(data, day, known_day)

    def _clear_preview(self):
        self._projection = None
        self._observations.reset()

    def _replay(self, saved, generation):
        if saved["boot"] != self.boot or saved.get("generation") != generation:
            return saved
        source = (self.boot, saved["started"], generation)
        baseline = (source, saved["last"])
        # A paused writer can leave the same file in place indefinitely.
        # Carry the complete running totals forward. Only a newly published
        # baseline needs the bounded list of later observations.
        if (self._projection and self._projection[0] == baseline
                and self._observations.matches(saved["total"])):
            if self._observations.recovery:
                self._saved = None
            return self._projection[1]
        tail = self._observations.after(source, saved, saved["total"], saved["day"])
        if self._observations.recovery:
            for (first, last), extra in self._observations.recovery.items():
                _recover(saved, first, last, extra)
            self._saved = None
        for point in tail:
            _advance(saved, point.links, self.boot, point.stamp, None, point.day, None, generation, point.read_start)
        self._projection = baseline, saved
        return saved

    def _preview(self, directory, totals, now, wall, known_day, checkpoint, read_start):
        saved = _load(self.path, directory, retry_replaced=True)
        enabled, generation, _ = read_setting(directory)
        self.recording = enabled
        self.revision = generation or "initial"
        if not saved:
            self._clear_preview()
            return None
        day = _day(wall)
        # A newer checkpoint can change another row without changing today's
        # date, e.g. if the clock crossed midnight and was corrected back.
        stamp = (saved["boot"], saved["started"], saved["last"], saved.get("generation"))
        if enabled and generation == saved.get("generation"):
            if saved["boot"] == self._boot_id() and len(totals) <= 512:
                links = {name: list(pair) for name, pair in totals.items() if _valid(pair)}
                saved = self._replay(saved, generation)
                if now > saved["last"] and read_start >= saved["last"]:
                    _, gap = _advance(saved, links, self.boot, now, wall, day, None, generation, read_start)
                    self._observations.remember(now, links, gap, read_start, day)
        else:
            self._clear_preview()
        # Even a paused reader may have the only observation of a counter
        # reset or a new date. Keep it without consuming a calendar refresh.
        if checkpoint:
            self._calendar = ()
            return None
        return self._report(saved, day, known_day, stamp)

    def _flush(self, *, durable=False):
        if self._data and self._saved != self._data["last"]:
            # Retry on the next sample if an early checkpoint fails.
            self._saved = None
            _save(self.path, self._directory, self._data, durable=durable)
            self._saved = self._data["last"]

    def yield_writer(self):
        """Keep reader observations, but release ownership while idle."""
        if self._directory is not None:
            try:
                self._flush()
            except _ERRORS:
                return  # Preserve the in-memory readings for a retry.
            self.close()

    def close(self):
        try:
            # The other window may have closed since our last reading.
            # Adopt only the uncovered tail under the writer lock, and
            # only if recording still belongs to the same generation.
            if self._directory is None and self._projection:
                self._directory, _ = _lock(self.path, False)
                enabled, generation, _ = read_setting(self._directory)
                saved = _load(self.path, self._directory) if enabled else None
                if saved:
                    self._saved = saved["last"]
                    self._data = self._replay(saved, generation)
                    self._flush()
            elif self.recording:
                self._flush()
        except _ERRORS:
            pass
        finally:
            if self._directory is not None:
                os.close(self._directory)
            self._directory = self._data = self._saved = None
            self._clear_preview()
