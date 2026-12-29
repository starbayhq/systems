"""One private request stream for one visible monitor panel."""
import json
from pathlib import Path
import sys
import time

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.network import Network
from engine.traffic import Traffic
from engine.history import History
from engine.trends import RANGES, Trends


def _clocks():
    # CLOCK_BOOTTIME ages charts across suspend. Checkpoints use monotonic
    # time so observations from different helpers remain comparable.
    return time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)


def _interrupted(start, end):
    if start is None:
        return False
    awake = end[0] - start[0]
    # Four missed readings at the slowest refresh also invalidate rates if
    # the entire session was frozen without a kernel suspend.
    return awake > 20 or end[1] - start[1] - awake > .25


def checkpoint(traffic, history):
    # Use the window's accounting objects without touching any live graph,
    # device or workload baseline.
    network = Network()
    totals = network.counters()
    session = traffic.sample(totals, network.sampled_at, wall=network.wall, checkpoint=True,
                             read_start=network.read_start)
    if history is not None:
        history.sample(totals, network.sampled_at, network.wall, session, checkpoint=True,
                       read_start=network.read_start)


def resource_checkpoint(trends=None):
    """One opt-in reading for a closed bar or a hidden desktop window."""
    if trends is None:
        trends = Trends()
    try:
        if trends.enabled():
            from engine.instruments import Instruments
            devices = Instruments()
            try:
                start = _clocks()
                wall = time.time()
                meters = devices.history_sample()
                end = _clocks()
                if not _interrupted(start, end):
                    trends.sample(meters, end[0], wall)
            finally:
                devices.close()
    finally:
        trends.close()


class Panel:
    def __init__(self, persist=False):
        # The closed bar also runs this module for short-lived checkpoints.
        # Keep the live panel and task collectors off that path.
        from engine.instruments import Instruments
        from engine.health import Health
        self.devices = Instruments()
        self.traffic = Traffic(persist=persist, follow=True)
        self.history = History(follow=True) if persist else None
        self.trends = Trends() if persist else None
        self.profile = None
        self.next_profile = 0
        self.work = None
        self.health = Health()
        self.app_network = None
        self.network_cycle = None
        self.listing = False
        self.frozen = False
        self.inspecting = False
        self.tracking = False
        self.selected = None
        self._last_poll = None

    def present(self, jobs):
        # Only a target shown in the inspector can be confirmed by the next request.
        detail = jobs.get("detail")
        self.selected = detail["key"] if not self.frozen and detail and detail["canEnd"] and detail["visible"] else None
        return jobs

    def reset_live(self):
        """Discard stale rates and action targets without losing saved counters."""
        self.app_network = None
        self.selected = None
        self.devices.reset()
        if self.work is not None:
            self.work.clear()
        self.health.clear()
        self.listing = self.inspecting = self.tracking = False

    def _still_current(self):
        return not _interrupted(self._last_poll, _clocks())

    def resources(self, message, result, visible, now, wall, gap):
        key, span = message.get("detail"), message.get("trendSpan")
        requested = (visible and isinstance(key, str) and type(span) is int and span in RANGES
                     and (key in ("cpu", "memory") or key.startswith("gpu:")))
        interrupted = not self._still_current()
        meters = [] if interrupted else result["meters"]
        if not requested or not any(m.get("key") == key and m["kind"] in ("cpu", "memory", "gpu")
                                    for m in meters):
            key, span = "", 0
        recording, clear, revision = None, False, None
        expected = message.get("trendRevision")
        if requested and message.get("op") == "tick" and isinstance(expected, str):
            if "clearTrends" not in message and type(message.get("recordTrends")) is bool:
                recording, revision = message["recordTrends"], expected
            elif message.get("clearTrends") is True and "recordTrends" not in message:
                clear, revision = True, expected
            # Stop is global and revision checked, even if a GPU disappeared.
            # Enabling or erasing requires a current, visible resource.
            if (clear or recording) and (gap or not span):
                recording, clear = None, False
                result["effect"] = "trends.failed"
        data = self.trends.sample(meters, now, wall, key=key, span=span, recording=recording, clear=clear,
                                  expected_revision=revision, still_current=self._still_current)
        if data["history"] is not None:
            data["history"]["sampledAt"] = wall
        result["trends"] = data
        if data.get("conflict"):
            result["effect"] = "trends.changed"
        elif (clear and not data["cleared"]) or (recording is not None and data["recording"] is not recording):
            result["effect"] = "trends.failed"

    def reply(self, message):
        seq = message["seq"]
        query = message.get("query")
        inspect = message.get("insights") is True
        operation = message.get("op", "tick")
        if type(seq) is not int or (query is not None and not isinstance(query, dict)):
            raise ValueError("incorrect request")
        if inspect and query is not None:
            raise ValueError("unexpected query")
        if operation in ("checkpoint", "background", "suspend"):
            if len(message) != 2:
                raise ValueError("unexpected idle options")
            if operation != "suspend":
                checkpoint(self.traffic, self.history)
            # The visible view can see resets and date changes between our
            # five-minute checks. Leave both counters in its hands.
            self.traffic.yield_writer()
            if self.history:
                self.history.yield_writer()
            if operation == "suspend":
                # Release process handles as soon as the window stops drawing.
                # Switching workspaces must not advance the recording schedule.
                self.reset_live()
                return {"seq": seq, "suspended": True}
            self.app_network = None
            if operation == "checkpoint":
                # Paused navigation can still inspect this sample. Retire
                # its live action target until a new poll supplies one.
                self.frozen = True
                self.selected = None
                self.devices.release_handles()
                if self.work is not None:
                    self.work.release_readers()
            # A manual pause keeps the snapshot for browsing. A hidden
            # window will request fresh rows before accepting task actions.
            if operation == "background":
                self.reset_live()
                if self.trends is not None:
                    resource_checkpoint(self.trends)
            return {"seq": seq, "checkpoint": True}
        if operation == "view":
            if self.listing and query is not None:
                if self.frozen:
                    query = dict(query, frozen=True)
                return {"seq": seq, "jobs": self.present(self.work.view(query))}
            raise ValueError("no workload snapshot")
        start = _clocks()
        gap = _interrupted(self._last_poll, start)
        effect = None
        if operation == "signal":
            key, force = message.get("key"), message.get("force")
            if not self.listing or query is None or not isinstance(key, str) or type(force) is not bool:
                raise ValueError("incorrect selection")
            # Never replay a signal if sleep interrupts the following scan.
            effect = (self.work.signal(key, force)
                      if not gap and not query.get("frozen") and key == self.selected == query.get("selected")
                      else "denied")
        elif operation not in ("tick", "restart"):
            raise ValueError("unknown operation")

        for _ in range(2):
            self._last_poll = start
            if operation == "restart" or gap:
                self.reset_live()
            self.selected = None
            now, uptime = start
            wall = time.time()
            result = self._collect(message, query, inspect, now)
            self._record(message, result, not inspect and query is None, now, wall, gap)
            end = _clocks()
            if not _interrupted(start, end):
                result.update(seq=seq, at=uptime, uptime=int(uptime))
                if gap:
                    result["afterGap"] = True
                if effect is not None:
                    result["effect"] = effect
                return result
            # Refresh the mixed snapshot without repeating an action or
            # assuming the UI received calendar rows from this attempt.
            effect = result.get("effect", effect)
            message = message | {"op": "restart", "historyDay": None}
            start, gap = end, True
        self.reset_live()
        raise ValueError("interrupted readings")

    def _collect(self, message, query, inspect, now):
        result = {}
        detail = message.get("detail")
        track = (message.get("trackApps") is True and detail in ("cpu", "memory", "disk")
                 and query is None and not inspect)
        gpu = isinstance(detail, str) and detail.startswith("gpu:") and query is None and not inspect
        page = detail if isinstance(detail, str) else ""
        if inspect or query is not None:
            page = "insights" if inspect else "tasks"
        result["meters"] = self.devices.read(now, detail=page,
                                             gpu_fan=gpu and message.get("gpuFan") is True,
                                             refresh_storage=message.get("refreshStorage") is True)
        if gpu and message.get("gpuApps") is True:
            clients = self.devices.gpu_apps(detail, now)
            report = None
            if clients is not None:
                from engine.workloads import gpu_groups
                report = gpu_groups(clients.readings, message.get("windows", []))
                if clients.query_failed:
                    report["queryFailed"] = True
            result["gpuReport"] = dict(key=detail, data=report)
        if (message.get("networkApps") is True and detail == "network" and not inspect and query is None
                and type(message.get("networkCycle")) is int):
            # A rapid off/on can arrive as a single request. Discard the
            # previous baseline even when no disabled tick was sent.
            if self.app_network is None or self.network_cycle != message["networkCycle"]:
                from engine.app_network import AppNetwork
                self.app_network = AppNetwork()
                self.network_cycle = message["networkCycle"]
            result["networkApps"] = self.app_network.sample(time.monotonic(), message.get("windows", []))
        else:
            self.app_network = None
        if self.work is None and (inspect or query is not None or track):
            from engine.workloads import Workloads
            self.work = Workloads(host_ticks=self.devices.host_ticks)
        # A driver query can delay a scan. Measure process I/O between
        # scans while keeping the shared clock for the graph and gap checks.
        if inspect:
            result["insights"] = self.work.inspect(time.monotonic())
            if not self.inspecting or now >= self.next_profile:
                from engine.profile import profile
                self.profile = profile()
                self.next_profile = now + 30
            result["insights"]["profile"] = self.profile
        elif query is not None:
            jobs = self.work.poll(time.monotonic(), query)
            self.frozen = bool(query.get("frozen"))
            result["jobs"] = self.present(jobs)
        elif track:
            result["apps"] = self.work.app_leaders(time.monotonic(), message.get("windows", []))
        elif self.listing or self.inspecting or self.tracking:
            self.work.clear()
        result["health"] = self.health.sample(now, result["meters"], result.get("insights"))
        self.tracking = track
        self.inspecting = inspect
        self.listing = query is not None
        return result

    def _record(self, message, result, visible, now, wall, gap):
        # Preserve independently timestamped adapter observations even
        # when a later process scan spans sleep. The next read might reset.
        recording = message.get("recordHistory")
        revision = message.get("recordingRevision")
        if not (visible and message.get("op", "tick") == "tick" and message.get("detail") == "network"
                and type(recording) is bool):
            recording = None
        if recording and (gap or not self._still_current()):
            recording = None
            result["effect"] = "traffic.settingFailed"
        for meter in result["meters"]:
            if meter["kind"] == "network":
                network = self.devices.network
                meter["session"] = self.traffic.sample(network.totals, network.sampled_at, wall=network.wall,
                                                       read_start=network.read_start)
                if self.history:
                    meter["history"] = self.history.sample(
                        network.totals, network.sampled_at, network.wall, meter["session"], recording=recording,
                        expected_revision=revision if isinstance(revision, str) else "",
                        still_current=self._still_current,
                        read_start=network.read_start,
                        known_day=message.get("historyDay") if recording is None else None)
                    meter["recording"] = self.history.recording
                    meter["recordingRevision"] = self.history.revision
                    meter["historyReadOnly"] = self.history.read_only
                    if recording is not None and self.history.recording is not recording:
                        result["effect"] = "traffic.settingFailed"
        if self.trends:
            self.resources(message, result, visible, now, wall, gap)

    def close(self):
        self.app_network = None
        if self.work is not None:
            self.work.release_readers()
        if self.trends:
            self.trends.close()
        if self.history:
            self.history.close()
        self.traffic.close()
        self.devices.close()


def serve(source, destination, persist=False):
    panel = Panel(persist=persist)
    try:
        while line := source.readline(262145):
            if len(line) > 262144:
                return
            try:
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError
                response = json.dumps(panel.reply(message), ensure_ascii=True, allow_nan=False,
                                      separators=(",", ":"))
            except (TypeError, KeyError, ValueError, OSError, OverflowError, RecursionError):
                # Keep local data and exception strings out of shell logs.
                response = '{"error":true}'
            print(response, file=destination, flush=True)
    finally:
        panel.close()


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--drive":
            from engine.drive import run
            print(run(sys.argv[2], sys.argv[3]), flush=True)
        elif sys.argv[1:] == ["--baseline"]:
            counts = Traffic(persist=True)
            history = History()
            try:
                checkpoint(counts, history)
            finally:
                history.close()
                counts.close()
            resource_checkpoint()
        else:
            serve(sys.stdin.buffer, sys.stdout, persist=sys.argv[1:] == ["--bar"])
    except BrokenPipeError:
        pass
