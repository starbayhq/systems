"""Exercise the panel protocol without reading devices or signalling real processes."""
from datetime import datetime
from functools import partial
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import monitor
from engine.gpu_apps import Clients


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.devices = self.enterContext(patch("engine.instruments.Instruments")).return_value
        self.devices.read.return_value = []
        self.collector = self.enterContext(patch("engine.workloads.Workloads"))
        self.work = self.collector.return_value
        self.work.poll.return_value = {"rows": []}
        self.panel = monitor.Panel()

    def test_overview_and_search_are_lightweight(self):
        self.panel.reply({"seq": 1})
        self.collector.assert_not_called()
        self.work.poll.assert_not_called()
        self.panel.reply({"seq": 2, "query": {}})
        self.assertEqual(self.devices.read.call_args.kwargs["detail"], "tasks")
        self.work.view.return_value = {"rows": [], "count": 0}
        result = self.panel.reply({"seq": 3, "op": "view", "query": {"search": "x"}})
        self.assertNotIn("meters", result)
        self.assertEqual(self.devices.read.call_count, 2)
        self.collector.assert_called_once_with(host_ticks=self.devices.host_ticks)
        self.work.poll.assert_called_once()
        self.work.view.assert_called_once_with({"search": "x"})
        self.panel.reply({"seq": 4})
        self.assertEqual(self.devices.read.call_args.kwargs["detail"], "")
        self.work.clear.assert_called_once()
        with self.assertRaises(ValueError):
            self.panel.reply({"seq": 5, "op": "view", "query": {}})

    def test_health_uses_live_snapshot_and_resets_on_resume(self):
        self.devices.read.return_value = [dict(kind="cpu", key="cpu", facts=[["Pressure (10s)", 9, "%"]])]
        with patch.object(monitor, "_clocks", return_value=(5, 5)) as clocks:
            self.assertFalse(self.panel.reply(dict(seq=1))["health"]["issues"])
            clocks.return_value = (7, 7)
            result = self.panel.reply(dict(seq=2))
            self.assertEqual(result["health"]["issues"][0]["reason"], "waitCpu")
            clocks.return_value = (8, 8)
            self.assertFalse(self.panel.reply(dict(seq=3, op="restart"))["health"]["issues"])
        self.collector.assert_not_called()
        self.work.inspect.assert_not_called()
        self.work.poll.assert_not_called()
        self.assertEqual(self.devices.read.call_count, 3)

    def test_only_request_extra_sensors_for_the_open_device(self):
        self.panel.reply({"seq": 1})
        self.assertEqual(self.devices.read.call_args.kwargs["detail"], "")
        card = "gpu:0000:01:00.0"
        request = dict(seq=2, detail=card)
        self.panel.reply(request)
        self.assertEqual(self.devices.read.call_args.kwargs["detail"], card)
        self.assertFalse(self.devices.read.call_args.kwargs["gpu_fan"])
        for change in (dict(gpuFan=1), dict(gpuFan=True, detail="cpu"), dict(gpuFan=True, query={})):
            with self.subTest(change=change):
                self.panel.reply(request | change)
                self.assertFalse(self.devices.read.call_args.kwargs["gpu_fan"])
        self.panel.reply(request | dict(gpuFan=True))
        self.assertTrue(self.devices.read.call_args.kwargs["gpu_fan"])
        self.panel.reply({"seq": 3, "detail": None})
        self.assertEqual(self.devices.read.call_args.kwargs["detail"], "")

    def test_calendar_is_requested_until_the_view_has_a_complete_snapshot(self):
        history = self.panel.history = Mock()
        self.private_network()
        self.counters(200, 100)
        self.panel.reply({"seq": 1})
        self.assertIsNone(history.sample.call_args.kwargs["known_day"])
        self.panel.reply({"seq": 2, "historyDay": "2026-12-26"})
        self.assertEqual(history.sample.call_args.kwargs["known_day"], "2026-12-26")
        self.panel.reply({"seq": 3})
        self.assertIsNone(history.sample.call_args.kwargs["known_day"])

    def test_only_explicit_network_action_can_change_saved_history(self):
        self.private_network()
        self.panel.history = history = Mock(recording=True)
        for extra in ({"detail": "cpu", "recordHistory": False},
                      {"detail": "network", "recordHistory": 0},
                      {"detail": "network", "query": {}, "recordHistory": True}):
            self.panel.reply(dict(seq=1, **extra))
            self.assertIsNone(history.sample.call_args.kwargs["recording"])
        request = dict(seq=2, detail="network", recordHistory=False, historyDay="2026-12-26")
        refused = self.panel.reply(request)
        self.assertEqual(refused["effect"], "traffic.settingFailed")
        history.recording = False
        history.sample.return_value = None
        result = self.panel.reply(request)
        self.assertIs(history.sample.call_args.kwargs["recording"], False)
        self.assertIsNone(history.sample.call_args.kwargs["known_day"])
        self.assertIs(result["meters"][0]["recording"], False)
        self.assertNotIn("effect", result)

    def private_network(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_STATE_HOME=temp,
                                     XDG_SESSION_ID="fixture"))
        root = Path(temp)
        self.adapter = root / "net/dev"
        self.adapter.parent.mkdir()
        self.enterContext(patch.object(monitor, "Network", partial(monitor.Network, proc=root, sys=root)))
        self.devices.network = monitor.Network()
        self.devices.read.side_effect = lambda now, **kw: [dict(kind="network", **self.devices.network.sample())]
        return root

    def counters(self, rx, tx=0):
        self.adapter.write_text(f"a: {rx} 0 0 0 0 0 0 0 {tx}\n")

    def persistent_panel(self):
        panel = monitor.Panel(persist=True)
        self.addCleanup(panel.close)
        panel.history.boot = "fixture"
        return panel

    def test_app_bandwidth_is_opt_in_scoped_and_fresh_after_toggling(self):
        request = dict(seq=1, op="tick", detail="network", networkApps=True, networkCycle=1,
                       windows=[dict(pid=323, app="Atlas")])
        with patch("engine.app_network.AppNetwork") as counter:
            for extra in (dict(detail="cpu"), dict(networkApps=1), dict(query={}),
                          dict(insights=True), dict(networkCycle=False)):
                self.assertNotIn("networkApps", self.panel.reply(request | extra))
            counter.assert_not_called()
            counter.return_value.sample.return_value = dict(warming=True)
            for start in (10, 12):
                with patch.object(monitor.time, "monotonic", return_value=start + .3), \
                     patch.object(monitor, "_clocks", return_value=(start, start)):
                    result = self.panel.reply(request)
                self.assertTrue(result["networkApps"]["warming"])
                self.assertEqual(result["at"], start)
                counter.return_value.sample.assert_called_with(start + .3, request["windows"])
            self.assertEqual(counter.call_count, 1)
            self.panel.reply(request | dict(networkCycle=3))
            self.assertEqual(counter.call_count, 2)
            self.panel.reply(dict(seq=2))
            self.assertIsNone(self.panel.app_network)
            self.panel.reply(request)
            self.panel.reply(request | dict(op="restart"))
            self.assertEqual(counter.call_count, 4)
            with patch.object(monitor, "checkpoint"):
                self.panel.reply(dict(seq=3, op="checkpoint"))
            self.assertIsNone(self.panel.app_network)

    def test_window_and_bar_share_one_network_writer(self):
        self.private_network()
        owner = self.persistent_panel()
        self.counters(10, 15)
        first = owner.reply(dict(seq=1))["meters"][0]
        reader = self.persistent_panel()
        self.counters(20, 35)
        result = reader.reply(dict(seq=1, detail="network", recordHistory=False))
        self.assertEqual(result["effect"], "traffic.settingFailed")
        meter = result["meters"][0]
        self.assertIs(meter["historyReadOnly"], True)
        self.assertTrue(meter["recording"])
        self.assertEqual(meter["session"]["started"], first["session"]["started"])
        self.assertEqual(meter["session"]["download"], 10)
        self.assertEqual(meter["history"]["total"], [10, 20])
        owner.close()
        next_meter = reader.reply(dict(seq=2, detail="network"))["meters"][0]
        self.assertIs(next_meter["historyReadOnly"], False)
        self.assertEqual(next_meter["history"]["total"], [10, 20])
        self.assertEqual(next_meter["session"], meter["session"])

    def test_overlapping_polls_handoff_in_adapter_read_order(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        root = self.private_network()
        owner, reader = self.persistent_panel(), self.persistent_panel()
        reader.devices = Mock(network=monitor.Network())
        self.counters(100)
        owner.reply(dict(seq=1))
        started, captured = Event(), Event()

        def slow_owner(now, **kw):
            started.set()
            self.assertTrue(captured.wait(5))
            self.counters(120)
            return [dict(kind="network", **owner.devices.network.sample())]

        def delayed_reader(now, **kw):
            sample = reader.devices.network.sample()
            if not captured.is_set():
                captured.set()
                pending.result(timeout=5)
                owner.close()
            return [dict(kind="network", **sample)]

        # The owner starts first but reads last. Its final checkpoint is
        # already on disk by the time the reader processes its older sample.
        owner.devices.read.side_effect = slow_owner
        reader.devices.read.side_effect = delayed_reader
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(owner.reply, dict(seq=2))
            self.assertTrue(started.wait(5))
            self.counters(110)
            reader.reply(dict(seq=1))
        self.counters(130)
        reader.reply(dict(seq=2))
        reader.close()
        login = json.loads((root / "starbay-systems-traffic-fixture.json").read_bytes())
        history = json.loads(reader.history.path.read_bytes())
        self.assertEqual((login["bytes"], history["total"]), ([30, 0], [30, 0]))

    def test_overlapping_adapter_read_cannot_rewind_a_handoff_or_resume(self):
        from engine.network import _lines

        for opt_out in (False, True):
            with self.subTest(opt_out=opt_out):
                root = self.private_network()
                owner = self.persistent_panel()
                reader = self.persistent_panel()
                self.counters(100)
                meter = owner.reply(dict(seq=1))["meters"][0]
                if opt_out:
                    meter = owner.reply(dict(seq=2, detail="network", recordHistory=False,
                                             recordingRevision=meter["recordingRevision"]))["meters"][0]
                self.counters(200 if opt_out else 110)

                def overlap(path):
                    # Switch to the writer after the reader got the bytes
                    # but before it could timestamp or even split the lines.
                    lines = _lines(path)
                    if path == self.adapter:
                        self.counters(900 if opt_out else 120)
                        with patch("engine.network._lines", _lines):
                            owner.reply(dict(seq=3, detail="network", recordHistory=True,
                                             recordingRevision=meter["recordingRevision"]))
                        owner.close()
                    return lines

                with patch("engine.network._lines", overlap):
                    reader.reply(dict(seq=1))
                self.counters(920 if opt_out else 130)
                fresh = reader.reply(dict(seq=2))["meters"][0]
                self.assertEqual(fresh["history"]["total"], [20 if opt_out else 30, 0])
                self.assertEqual(fresh["session"]["download"], 820 if opt_out else 30)
                reader.close()
                login = json.loads((root / "starbay-systems-traffic-fixture.json").read_bytes())
                self.assertEqual(login["bytes"][0], fresh["session"]["download"])
                self.assertEqual(json.loads(reader.history.path.read_bytes())["total"], fresh["history"]["total"])

    def test_network_uses_both_clocks_at_the_read_across_midnight_and_sleep(self):
        from engine.network import _lines, _links

        midnight = datetime(2026, 2, 1).timestamp()
        elapsed = self.enterContext(patch.object(monitor.time, "monotonic"))
        self.enterContext(patch.object(monitor.time, "clock_gettime", return_value=10))
        wall = self.enterContext(patch.object(monitor.time, "time"))

        def read(path):
            lines = _lines(path)
            if path == self.adapter:
                elapsed.return_value, wall.return_value = 12, midnight + 1
            return lines

        def after_sleep(lines, sys):
            # Wake on a different day before processing the captured bytes.
            elapsed.return_value, wall.return_value = 13, midnight + 25 * 3600
            return _links(lines, sys)

        for op in ("tick", "background"):
            with self.subTest(op=op):
                root = self.private_network()
                panel = self.persistent_panel()
                self.counters(100)
                elapsed.return_value, wall.return_value = 10, midnight - 1
                with patch("engine.network._lines", read), patch("engine.network._links", after_sleep):
                    reply = panel.reply(dict(seq=1, op=op))
                if op == "tick":
                    self.assertEqual(reply["at"], 10)
                login = json.loads((root / "starbay-systems-traffic-fixture.json").read_bytes())
                history = json.loads(panel.history.path.read_bytes())
                for state in (login, history):
                    self.assertEqual((state["last"], state["started"]), (12, midnight + 1))
                self.assertEqual(history["day"], "2026-02-01")

    def test_trends_require_deliberate_current_history_action(self):
        root = self.private_network()
        self.devices.read.side_effect = lambda *args, **kw: [
            dict(kind="cpu", key="cpu", value=25, facts=[]),
            dict(kind="memory", key="memory", value=50, facts=[])]
        panel = self.persistent_panel()
        request = dict(seq=1, op="tick", detail="cpu", trendSpan=3600, recordTrends=True, trendRevision="")
        for change in (dict(op="restart"), dict(detail="gpu:absent"), dict(query={}),
                       dict(trendSpan=86401), dict(clearTrends=True), dict(trendRevision=None),
                       dict(recordTrends=1), dict(trendSpan=[])):
            self.assertFalse(panel.reply(request | change)["trends"]["recording"])
        self.assertFalse((root / "systems/trends").exists())
        self.assertNotIn("trends", self.panel.reply(request))
        wall = monitor.time.time()
        with patch.object(monitor.time, "time", return_value=wall):
            enabled = panel.reply(request)["trends"]
        self.assertEqual(enabled["history"]["sampledAt"], wall)
        self.assertTrue(enabled["recording"])
        self.assertEqual(enabled["history"]["rows"][-1]["average"], 25)
        self.assertIsNone(panel.reply(dict(seq=2))["trends"]["history"])
        other = self.persistent_panel()
        clear = dict(seq=3, op="tick", detail="memory", trendSpan=86400, clearTrends=True, trendRevision="")
        stale = other.reply(clear)
        self.assertEqual(stale["effect"], "trends.changed")
        self.assertEqual(stale["trends"]["history"]["rows"][-1]["average"], 50)
        cleared = other.reply(clear | dict(trendRevision=enabled["revision"]))["trends"]
        self.assertTrue(cleared["cleared"])
        self.assertFalse(cleared["recording"])
        self.assertFalse(any(row["count"] for row in cleared["history"]["rows"]))
        self.assertFalse(panel.reply(dict(seq=4))["trends"]["recording"])

    def test_closed_bar_skips_hardware_without_resource_consent(self):
        with patch.object(monitor, "Trends") as trends:
            trends.return_value.enabled.return_value = False
            monitor.resource_checkpoint()
            self.devices.history_sample.assert_not_called()
            trends.return_value.enabled.return_value = True
            monitor.resource_checkpoint()
            self.devices.history_sample.assert_called_once()
            trends.return_value.sample.assert_called_once()
            self.devices.close.assert_called_once()

    def test_interrupted_resource_checkpoint_cannot_fill_a_sleep_gap(self):
        trends = Mock()
        with patch.object(monitor, "_clocks", side_effect=[(10, 10), (11, 121)]):
            monitor.resource_checkpoint(trends)
        self.devices.history_sample.assert_called_once()
        self.devices.close.assert_called_once()
        trends.sample.assert_not_called()
        trends.close.assert_called_once()

    def test_network_checkpoint_never_loads_live_panel_collectors(self):
        # A fresh interpreter matches the five-minute bar process. In-process
        # mocks already have the collectors imported before the test begins.
        state = self.private_network()
        self.counters(12, 34)
        probe = """
import runpy, sys
from functools import partial
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from engine import network, history
network.Network = partial(network.Network, proc=Path(sys.argv[2]), sys=Path(sys.argv[2]))
history.History = partial(history.History, boot="fixture")
sys.argv = ["monitor.py", "--baseline"]
runpy.run_module("monitor", run_name="__main__")
print(" ".join(sorted(sys.modules)))
"""
        result = subprocess.run([sys.executable, "-IBS", "-c", probe, str(Path(monitor.__file__).parent), str(state)],
                                text=True, capture_output=True, check=True, timeout=5)
        self.assertTrue((state / "systems/network-history.json").is_file())
        excluded = {"engine.instruments", "engine.workloads", "engine.health", "engine.profile", "sqlite3"}
        self.assertEqual(excluded.intersection(result.stdout.split()), set())

    def test_checkpoint_keeps_readings_but_retires_actions_until_a_fresh_sample(self):
        self.work.poll.return_value = {"detail": dict(key="11:22", visible=True, canEnd=True)}
        self.panel.reply(dict(seq=1, query={"selected": "11:22"}))
        self.private_network()
        live = self.devices.network
        with patch("engine.network._links") as links, patch("engine.network._retransmits") as tcp:
            links.return_value = {"a": (100, 200, 0, 0, 0, 0)}
            tcp.return_value = 0
            with patch.object(monitor.time, "monotonic", return_value=10):
                live.sample()
            links.return_value = {"a": (120, 230, 0, 0, 0, 0)}
            self.assertEqual(self.panel.reply(dict(seq=2, op="checkpoint")), {"seq": 2, "checkpoint": True})
            self.assertEqual(live.totals, {"a": (100, 200)})
            self.assertEqual(tcp.call_count, 1)
            self.assertEqual(links.call_count, 2)
            links.return_value = {"a": (160, 280, 0, 0, 0, 0)}
            with patch.object(monitor.time, "monotonic", return_value=14):
                sample = live.sample()
        self.assertEqual(sample["seconds"], 4)
        self.assertEqual(sample["interfaces"][0]["read"], 15)
        self.devices.read.assert_called_once()
        self.work.poll.assert_called_once()
        self.work.clear.assert_not_called()
        self.work.release_readers.assert_called_once()
        self.devices.release_handles.assert_called_once()
        self.devices.reset.assert_not_called()
        self.assertIsNone(self.panel.selected)
        self.work.view.return_value = self.work.poll.return_value
        query = dict(selected="11:22")
        self.assertIn("jobs", self.panel.reply(dict(seq=3, op="view", query=query)))
        self.work.view.assert_called_once_with(dict(query, frozen=True))
        self.assertIsNone(self.panel.selected)
        result = self.panel.reply(dict(seq=4, op="signal", key="11:22", force=False, query=query))
        self.assertEqual(result["effect"], "denied")
        self.work.signal.assert_not_called()
        self.panel.reply(dict(seq=5, op="restart", query=query))
        self.assertEqual(self.panel.selected, "11:22")

    def test_idle_operations_accept_no_options(self):
        with patch.object(monitor, "Network") as network:
            for op in ("checkpoint", "background", "suspend"):
                for extra in ({"query": {}}, {"insights": True}, {"recordHistory": True}, {"detail": "disk"}):
                    with self.assertRaises(ValueError):
                        self.panel.reply(dict(seq=1, op=op, **extra))
            network.assert_not_called()
        self.devices.read.assert_not_called()
        self.work.poll.assert_not_called()

    def test_suspending_releases_task_state_without_running_a_checkpoint(self):
        self.work.poll.return_value = {"detail": dict(key="11:22", visible=True, canEnd=True)}
        self.panel.reply(dict(seq=1, query={"selected": "11:22"}))
        with patch.object(monitor, "checkpoint") as save, patch.object(monitor, "resource_checkpoint") as sample:
            self.assertEqual(self.panel.reply(dict(seq=2, op="suspend")), {"seq": 2, "suspended": True})
            save.assert_not_called()
            sample.assert_not_called()
        self.assertIsNone(self.panel.selected)
        self.work.clear.assert_called_once()
        self.work.poll.assert_called_once()
        self.devices.read.assert_called_once()
        self.assertIn("jobs", self.panel.reply(dict(seq=3, op="restart", query={})))
        self.panel.close()
        self.work.release_readers.assert_called_once()

    def test_background_discards_action_targets_and_skips_live_collectors(self):
        self.work.poll.return_value = {"detail": dict(key="11:22", visible=True, canEnd=True)}
        self.panel.reply(dict(seq=1, query={"selected": "11:22"}))
        self.assertEqual(self.panel.selected, "11:22")
        with patch.object(monitor, "checkpoint") as save, patch.object(monitor, "resource_checkpoint") as sample:
            self.assertEqual(self.panel.reply(dict(seq=2, op="background")), {"seq": 2, "checkpoint": True})
            save.assert_called_once_with(self.panel.traffic, None)
            sample.assert_not_called()
        self.devices.read.assert_called_once()
        self.work.poll.assert_called_once()
        self.work.clear.assert_called_once()
        self.assertIsNone(self.panel.selected)
        for op in ("view", "signal"):
            with self.assertRaises(ValueError):
                self.panel.reply(dict(seq=3, op=op, query={"selected": "11:22"}, key="11:22", force=False))
        self.work.signal.assert_not_called()
        self.assertIn("jobs", self.panel.reply(dict(seq=4, op="restart", query={})))

    def test_hidden_window_saves_network_and_only_opted_in_resources(self):
        self.private_network()
        panel = self.persistent_panel()
        self.enterContext(patch.object(monitor.time, "time", return_value=1_800_000_000))
        self.counters(10, 15)
        panel.reply(dict(seq=1, op="background"))
        self.devices.history_sample.assert_not_called()
        self.assertFalse(panel.trends.path.exists())
        panel.trends.sample([], 1, 1, recording=True, expected_revision="")
        self.devices.history_sample.return_value = [dict(kind="memory", key="memory", value=43)]
        self.counters(20, 35)
        self.assertEqual(panel.reply(dict(seq=2, op="background")), {"seq": 2, "checkpoint": True})
        self.devices.history_sample.assert_called_once()
        self.assertEqual(json.loads(panel.history.path.read_bytes())["total"], [10, 20])
        chart = panel.trends.sample([], 2, monitor.time.time(), key="memory", span=3600)["history"]
        self.assertEqual(chart["rows"][-1]["average"], 43)
        self.devices.read.assert_not_called()
        self.collector.assert_not_called()

    def test_paused_owner_checkpoints_across_month_with_an_active_reader(self):
        root = self.private_network()
        midnight = datetime(2026, 2, 1).timestamp()
        clock = self.enterContext(patch.object(monitor.time, "time"))
        clock.return_value = midnight - 10
        owner = self.persistent_panel()
        self.counters(100, 200)
        owner.reply(dict(seq=1))
        reader = self.persistent_panel()
        clock.return_value = midnight - 1
        self.counters(112, 240)
        owner.reply(dict(seq=2, op="checkpoint"))
        login = json.loads((root / "starbay-systems-traffic-fixture.json").read_bytes())
        self.assertEqual(login["bytes"], [12, 40])
        self.assertEqual(json.loads(owner.history.path.read_bytes())["total"], [12, 40])
        clock.return_value = midnight + 1
        owner.reply(dict(seq=3, op="checkpoint"))
        self.counters(115, 246)
        clock.return_value = midnight + 3
        meter = reader.reply(dict(seq=1))["meters"][0]
        # The paused view now gives the visible view ownership.
        self.assertFalse(meter["historyReadOnly"])
        self.assertEqual(meter["history"]["total"], [15, 46])
        self.assertEqual(meter["history"]["month"], [3, 6])
        self.assertEqual(meter["history"]["today"], [3, 6])
        self.assertEqual(meter["history"]["months"][1], dict(date="2026-01", download=12, upload=40))
        self.assertFalse(meter["history"]["partial"])
        self.assertEqual(meter["session"]["download"], 15)
        owner.close()
        adopted = reader.reply(dict(seq=2))["meters"][0]
        self.assertFalse(adopted["historyReadOnly"])
        self.assertEqual(adopted["history"], meter["history"])
        self.assertEqual(adopted["session"], meter["session"])

    def test_paused_writer_cannot_erase_a_disconnect_seen_by_an_active_window(self):
        for op in ("suspend", "checkpoint", "background"):
            with self.subTest(op=op):
                root = self.private_network()
                owner = self.persistent_panel()
                self.counters(100)
                owner.reply(dict(seq=1))
                reader = self.persistent_panel()
                self.counters(110)
                self.assertTrue(reader.reply(dict(seq=1))["meters"][0]["historyReadOnly"])
                owner.reply(dict(seq=2, op=op))
                self.counters(130)
                current = reader.reply(dict(seq=2))["meters"][0]
                self.assertFalse(current["historyReadOnly"])
                self.adapter.write_text("")
                reader.reply(dict(seq=3))
                self.counters(5000)
                reader.reply(dict(seq=4))
                self.counters(5010)
                reader.reply(dict(seq=5))
                owner.reply(dict(seq=3, op="checkpoint"))
                self.counters(5020)
                for panel in (reader, owner):
                    result = panel.reply(dict(seq=6, op="restart"))["meters"][0]
                    self.assertEqual(result["session"]["download"], 50)
                    self.assertEqual(result["history"]["total"], [50, 0])
                    self.assertTrue(result["history"]["gapTotal"])
                reader.close()
                owner.close()
                login = json.loads((root / "starbay-systems-traffic-fixture.json").read_bytes())
                self.assertEqual(login["bytes"], [50, 0])
                self.assertEqual(json.loads(reader.history.path.read_bytes())["total"], [50, 0])

    def panels_after_counter_reset(self, writer_saw_reset=False):
        self.private_network()
        owner, reader = self.persistent_panel(), self.persistent_panel()
        network = monitor.Network()
        reader.devices = Mock(network=network)
        reader.devices.read.side_effect = lambda now, **kw: [dict(kind="network", **network.sample())]
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        self.counters(100)
        owner.reply(dict(seq=1))
        self.counters(150)
        reader.reply(dict(seq=1))
        if writer_saw_reset:
            self.counters(160)
            owner.reply(dict(seq=2))

        clocks.return_value = (12, 3612)
        self.counters(120)
        preview = reader.reply(dict(seq=2))["meters"][0]
        self.assertTrue(preview["historyReadOnly"])
        if not writer_saw_reset:
            self.assertEqual(preview["session"]["download"], 50)
            self.assertEqual(preview["history"]["total"], [50, 0])
            self.assertTrue(preview["history"]["partialTotal"])
        current = owner.reply(dict(seq=3))["meters"][0]
        return owner, reader, current["recordingRevision"]

    def test_reader_reset_survives_writer_handoff_once(self):
        for writer_saw_reset in (False, True):
            with self.subTest(writer_saw_reset=writer_saw_reset):
                owner, reader, _ = self.panels_after_counter_reset(writer_saw_reset)
                owner.reply(dict(seq=4, op="suspend"))
                adopted = reader.reply(dict(seq=3))["meters"][0]
                self.assertFalse(adopted["historyReadOnly"])
                reader.close()
                owner.close()
                self.counters(125)
                reopened = self.persistent_panel().reply(dict(seq=1))["meters"][0]
                expected = 60 if writer_saw_reset else 50
                for meter, count in ((adopted, expected), (reopened, expected + 5)):
                    with self.subTest(expected=count):
                        history = meter["history"]
                        self.assertEqual((meter["session"]["download"], history["total"], history["partialTotal"]),
                                         (count, [count, 0], True))

    def test_handoff_after_recording_resumes_ignores_old_reader_totals(self):
        owner, reader, revision = self.panels_after_counter_reset()
        stopped = owner.reply(dict(seq=4, detail="network", recordHistory=False, recordingRevision=revision))
        self.counters(140)
        owner.reply(dict(seq=5, detail="network", recordHistory=True,
                         recordingRevision=stopped["meters"][0]["recordingRevision"]))
        owner.reply(dict(seq=6, op="suspend"))
        self.counters(145)
        adopted = reader.reply(dict(seq=3))["meters"][0]
        self.assertTrue(adopted["recording"])
        # Only the 20 saved before stopping and 5 since resuming belong here.
        self.assertEqual(adopted["history"]["total"], [25, 0])

    def test_delayed_enable_cannot_override_a_newer_stop_from_the_other_view(self):
        root = self.private_network()
        self.counters(100)
        owner = self.persistent_panel()
        reader = self.persistent_panel()

        def toggle(panel, value, revision):
            return panel.reply(dict(seq=1, detail="network", recordHistory=value, recordingRevision=revision))

        initial = owner.reply(dict(seq=1))["meters"][0]["recordingRevision"]
        self.assertEqual(initial, "initial")
        first = toggle(owner, False, initial)["meters"][0]["recordingRevision"]
        self.assertFalse(owner.history.recording)
        observed = reader.reply(dict(seq=1))["meters"][0]["recordingRevision"]
        self.assertEqual(observed, first)
        enabled = toggle(owner, True, first)["meters"][0]["recordingRevision"]
        self.counters(150)
        owner.reply(dict(seq=2))
        latest = toggle(owner, False, enabled)["meters"][0]["recordingRevision"]
        self.assertEqual(len({initial, first, enabled, latest}), 4)
        saved = owner.history.path.read_bytes()
        marker = root / "systems/network-recording"
        stopped = marker.read_bytes()
        self.counters(5000)
        for stale in (observed, initial, None, "", [latest]):
            reply = toggle(reader, True, stale)
            self.assertEqual(reply["effect"], "traffic.settingFailed")
            meter = reply["meters"][0]
            self.assertFalse(meter["recording"])
            self.assertEqual(meter["recordingRevision"], latest)
        self.assertEqual(marker.read_bytes(), stopped)
        self.assertEqual(owner.history.path.read_bytes(), saved)
        self.assertTrue(toggle(reader, True, latest)["meters"][0]["recording"])
        self.assertEqual(json.loads(owner.history.path.read_bytes())["total"], [50, 0])

    def test_checkpoint_while_recording_off_preserves_only_login_counters(self):
        self.private_network()
        owner = self.persistent_panel()
        self.counters(100, 200)
        owner.reply(dict(seq=1))
        owner.reply(dict(seq=2, detail="network", recordHistory=False, recordingRevision="initial"))
        saved = owner.history.path.read_bytes()
        self.counters(120, 240)
        owner.reply(dict(seq=3, op="checkpoint"))
        self.assertEqual(owner.history.path.read_bytes(), saved)
        self.assertFalse(owner.history.recording)
        # A reset before the next live sample must not lose the checkpoint.
        self.counters(1, 1)
        meter = owner.reply(dict(seq=4, op="restart"))["meters"][0]
        self.assertEqual(meter["session"]["download"], 20)
        self.assertEqual(meter["session"]["upload"], 40)
        self.assertEqual(meter["history"]["total"], [0, 0])
        self.assertFalse(meter["recording"])

    def test_restart_resets_baselines_without_closing_the_drive_cache(self):
        self.panel.reply({"seq": 1, "query": {}})
        self.panel.reply({"seq": 2, "op": "restart"})
        self.work.clear.assert_called_once()
        self.devices.reset.assert_called_once()
        self.devices.close.assert_not_called()
        self.assertIs(self.panel.devices, self.devices)
        self.assertFalse(self.panel.listing)

    def test_kernel_sleep_expires_live_readings_but_keeps_traffic(self):
        self.private_network()
        self.devices.reset.side_effect = lambda: setattr(self.devices, "network", monitor.Network())
        panel = self.persistent_panel()
        awake = self.enterContext(patch.object(monitor.time, "monotonic"))
        boot = self.enterContext(patch.object(monitor.time, "clock_gettime"))

        def sample(now, suspended, count):
            awake.return_value = now
            boot.return_value = now + suspended
            self.counters(count)
            return panel.reply(dict(seq=now, detail="network"))

        sample(10, 0, 100)
        self.assertEqual(sample(12, 0, 120)["meters"][0]["seconds"], 2)
        first = sample(14, 28800, 135)
        self.assertTrue(first["afterGap"])
        self.assertEqual(first["at"], 28814)
        meter = first["meters"][0]
        self.assertIsNone(meter["seconds"])
        self.assertIsNone(meter["interfaces"][0]["read"])
        self.assertEqual(meter["session"]["download"], 35)
        self.assertEqual(meter["history"]["total"], [35, 0])
        next_tick = sample(16, 28800, 175)
        self.assertNotIn("afterGap", next_tick)
        self.assertEqual(next_tick["meters"][0]["interfaces"][0]["read"], 20)
        self.devices.reset.assert_called_once()

    def test_sleep_during_task_scan_preserves_counters_before_an_adapter_reset(self):
        self.private_network()
        self.devices.reset.side_effect = lambda: setattr(self.devices, "network", monitor.Network())
        panel = self.persistent_panel()
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        self.counters(100)
        panel.reply(dict(seq=1, query={}))
        self.counters(150)
        clocks.return_value = (12, 12)

        def scan(now, query):
            if clocks.return_value == (12, 12):
                clocks.return_value = (13, 3613)
                self.counters(120)
                return {"rows": [{"cpu": 90}]}
            return {"rows": [{"cpu": None}]}

        self.work.poll.side_effect = scan
        result = panel.reply(dict(seq=2, query={}))
        self.assertTrue(result["afterGap"])
        self.assertEqual((result["at"], result["uptime"]), (3613, 3613))
        self.assertIsNone(result["jobs"]["rows"][0]["cpu"])
        meter = result["meters"][0]
        self.assertIsNone(meter["seconds"])
        self.assertEqual(meter["session"]["download"], 50)
        self.assertEqual(meter["history"]["total"], [50, 0])
        self.assertTrue(meter["history"]["partialTotal"])
        self.devices.reset.assert_called_once()
        self.work.clear.assert_called_once()
        clocks.return_value = (15, 3615)
        self.assertNotIn("afterGap", panel.reply(dict(seq=3, query={})))

    def test_sleep_prevents_stale_clear_and_start_but_allows_stop(self):
        self.private_network()
        panel = self.persistent_panel()
        self.devices.read.side_effect = lambda *a, **kw: [dict(kind="cpu", key="cpu", value=21, facts=[])]
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        request = dict(seq=1, op="tick", detail="cpu", trendSpan=3600, trendRevision="")
        enabled = panel.reply(request | dict(recordTrends=True))["trends"]
        request["trendRevision"] = enabled["revision"]
        clocks.return_value = (11, 111)
        refused = panel.reply(request | dict(clearTrends=True))
        self.assertEqual(refused["effect"], "trends.failed")
        self.assertTrue(refused["trends"]["recording"])
        self.assertFalse(refused["trends"]["cleared"])
        self.assertTrue(any(row["count"] for row in refused["trends"]["history"]["rows"]))
        clocks.return_value = (12, 212)
        stopped = panel.reply(request | dict(recordTrends=False))["trends"]
        self.assertFalse(stopped["recording"])
        clocks.return_value = (13, 313)
        refused = panel.reply(request | dict(trendRevision=stopped["revision"], recordTrends=True))
        self.assertEqual(refused["effect"], "trends.failed")
        self.assertFalse(refused["trends"]["recording"])

    def test_sleep_while_opening_the_transaction_cannot_erase_readings(self):
        from engine import trends
        self.private_network()
        panel = self.persistent_panel()
        self.devices.read.side_effect = lambda *a, **kw: [dict(kind="memory", key="memory", value=62)]
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        request = dict(seq=1, op="tick", detail="memory", trendSpan=3600, trendRevision="")
        enabled = panel.reply(request | dict(recordTrends=True))["trends"]
        read = trends._setting

        def wake(db):
            clocks.return_value = (11, 111)
            return read(db)

        with patch.object(trends, "_setting", side_effect=wake):
            result = panel.reply(request | dict(clearTrends=True, trendRevision=enabled["revision"]))
        self.assertEqual(result["effect"], "trends.failed")
        self.assertTrue(result["afterGap"])
        self.assertEqual(result["trends"]["revision"], enabled["revision"])
        self.assertTrue(result["trends"]["recording"])
        self.assertTrue(any(row["count"] for row in result["trends"]["history"]["rows"]))

    def test_stop_survives_gpu_removal_during_an_interrupted_scan(self):
        self.private_network()
        panel = self.persistent_panel()
        card = "gpu:0000:01:00.0"
        request = dict(seq=1, op="tick", detail=card, trendSpan=3600, trendRevision="")
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        self.devices.read.side_effect = lambda *a, **kw: [dict(kind="gpu", key=card, value=7, facts=[])]
        enabled = panel.reply(request | dict(recordTrends=True))["trends"]

        def disappeared(*args, **kwargs):
            clocks.return_value = (11, 111)
            return []

        self.devices.read.side_effect = disappeared
        result = panel.reply(request | dict(recordTrends=False, trendRevision=enabled["revision"]))
        self.assertTrue(result["afterGap"])
        self.assertNotIn("effect", result)
        self.assertFalse(result["trends"]["recording"])
        panel.close()
        self.assertFalse(self.persistent_panel().trends.enabled())

    def test_network_start_expires_across_sleep_and_stop_still_works(self):
        self.private_network()
        panel = self.persistent_panel()
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        self.counters(100)
        request = dict(seq=1, op="tick", detail="network")
        original = panel.reply(request)["meters"][0]
        clocks.return_value = (11, 111)
        stopped = panel.reply(request | dict(recordHistory=False, recordingRevision=original["recordingRevision"]))
        self.assertFalse(stopped["meters"][0]["recording"])
        start = request | dict(recordHistory=True, recordingRevision=stopped["meters"][0]["recordingRevision"])
        clocks.return_value = (12, 212)
        refused = panel.reply(start)
        self.assertEqual(refused["effect"], "traffic.settingFailed")
        self.assertFalse(refused["meters"][0]["recording"])
        from engine import history
        read = history.read_setting

        def wake(directory):
            clocks.return_value = (13, 313)
            return read(directory)

        with patch.object(history, "read_setting", side_effect=wake):
            expired = panel.reply(start)
        self.assertTrue(expired["afterGap"])
        self.assertEqual(expired["effect"], "traffic.settingFailed")
        self.assertFalse(expired["meters"][0]["recording"])
        self.assertTrue(panel.reply(start)["meters"][0]["recording"])

    def test_counter_read_failure_cannot_prevent_stopping_network_history(self):
        root = self.private_network()
        self.counters(100)
        panel = self.persistent_panel()
        request = dict(seq=1, detail="network")
        revision = panel.reply(request)["meters"][0]["recordingRevision"]
        self.counters(150)
        panel.reply(request)
        self.devices.network = monitor.Network()
        self.devices.read.side_effect = lambda *a, **kw: [dict(kind="network")]
        stopped = panel.reply(request | dict(recordHistory=False, recordingRevision=revision))
        self.assertIs(stopped["meters"][0]["recording"], False)
        self.assertNotIn("effect", stopped)
        panel.close()
        state = json.loads((root / "systems/network-history.json").read_bytes())
        self.assertEqual(state["total"], [50, 0])
        self.assertFalse(state["partial"])
        self.assertTrue((root / "systems/network-recording").read_bytes().startswith(b"off "))

    def test_sleep_during_history_write_does_not_repeat_a_setting(self):
        self.private_network()
        self.counters(200)
        self.panel.history = history = Mock(recording=True)
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))

        def save(*args, **kwargs):
            clocks.return_value = (11, 111)

        history.sample.side_effect = save
        result = self.panel.reply(dict(seq=1, detail="network", recordHistory=False))
        self.assertEqual([call.kwargs["recording"] for call in history.sample.call_args_list], [False, None])
        self.assertEqual(result["effect"], "traffic.settingFailed")
        self.assertTrue(result["afterGap"])
        self.assertEqual(result["at"], 111)

    def test_signal_sent_once_if_the_following_scan_is_interrupted(self):
        key = "12:321"
        self.work.poll.return_value = {"detail": dict(key=key, visible=True, canEnd=True)}
        self.work.signal.return_value = "sent"
        clocks = self.enterContext(patch.object(monitor, "_clocks", return_value=(10, 10)))
        self.panel.reply(dict(seq=1, query={"selected": key}))

        def read(*args, **kwargs):
            clocks.return_value = (42, 42)
            return []

        self.devices.read.side_effect = read
        result = self.panel.reply(dict(seq=2, op="signal", force=False, key=key, query={"selected": key}))
        self.work.signal.assert_called_once_with(key, False)
        self.assertEqual(result["effect"], "sent")
        self.assertTrue(result["afterGap"])

    def test_repeated_interruption_never_loops_or_publishes_a_mixed_reading(self):
        with patch.object(monitor, "_clocks", side_effect=[(10, 10), (11, 111), (12, 212)]):
            with self.assertRaises(ValueError):
                self.panel.reply(dict(seq=1, query={}))
        self.assertEqual(self.devices.read.call_count, 2)
        self.assertFalse(self.panel.listing)
        self.assertIsNone(self.panel.selected)

    def test_stale_live_target_cannot_receive_a_signal(self):
        key = "12:321"
        self.work.poll.return_value = {"detail": dict(key=key, visible=True, canEnd=True)}
        for frozen, sleeping in ((32, 32), (2, 3602)):
            with self.subTest(frozen=frozen, sleeping=sleeping), \
                 patch.object(monitor, "_clocks", return_value=(30, 30)) as clocks:
                self.panel.reply(dict(seq=1, query={"selected": key}))
                self.assertEqual(self.panel.selected, key)
                clocks.return_value = (30 + frozen, 30 + sleeping)
                result = self.panel.reply(dict(seq=2, op="signal", force=True,
                                               query={"selected": key}, key=key))
                self.assertTrue(result["afterGap"])
                self.assertEqual(result["effect"], "denied")
                self.work.signal.assert_not_called()

    def test_card_processes_only_for_the_expanded_card(self):
        key = "gpu:0000:01:00.0"
        self.panel.reply(dict(seq=1, detail=key))
        self.panel.reply(dict(seq=2, detail="cpu", gpuApps=True))
        self.panel.reply(dict(seq=3, query={}, detail=key, gpuApps=True))
        self.devices.gpu_apps.assert_not_called()
        clients = Clients({731: {"memory": 65536}}, query_failed=True)
        self.devices.gpu_apps.return_value = clients
        windows = [dict(app="Example", pid=731)]
        with patch("engine.workloads.gpu_groups", return_value={"rows": [], "partial": True}) as groups:
            report = self.panel.reply(dict(seq=4, detail=key, gpuApps=True, windows=windows))
            self.devices.gpu_apps.assert_called_once_with(key, self.devices.read.call_args.args[0])
            groups.assert_called_once_with(clients.readings, windows)
            self.assertEqual(report["gpuReport"], dict(key=key, data=dict(rows=[], partial=True, queryFailed=True)))
            self.assertNotIn("jobs", report)
            self.devices.gpu_apps.return_value = None
            missing = self.panel.reply(dict(seq=5, detail=key, gpuApps=True))
            self.assertEqual(missing["gpuReport"], dict(key=key, data=None))
            groups.assert_called_once()

    def test_app_tracking_is_explicit_and_limited_to_supported_graphs(self):
        self.work.app_leaders.return_value = {"memory": {"name": "Example", "value": 4096}}
        for detail in ("", "network", "gpu:0", "battery"):
            self.assertNotIn("apps", self.panel.reply(dict(seq=1, trackApps=True, detail=detail)))
        self.assertNotIn("apps", self.panel.reply(dict(seq=2, detail="cpu")))
        self.work.app_leaders.assert_not_called()
        windows = [dict(pid=100, app="Example")]
        for detail in ("cpu", "memory", "disk"):
            response = self.panel.reply(dict(seq=3, detail=detail, trackApps=True, windows=windows))
            self.assertEqual(response["apps"], self.work.app_leaders.return_value)
            sampled_at, supplied = self.work.app_leaders.call_args.args
            self.assertGreaterEqual(sampled_at, self.devices.read.call_args.args[0])
            self.assertEqual(supplied, windows)
            self.assertNotIn("jobs", response)
        self.assertEqual(self.work.app_leaders.call_count, 3)
        with self.assertRaises(ValueError):
            self.panel.reply({"seq": 4, "op": "view", "query": {}})
        self.panel.reply(dict(seq=5, detail="memory", trackApps=False))
        self.work.clear.assert_called_once()
        self.work.poll.assert_not_called()
        self.work.inspect.assert_not_called()

    def test_insights_do_not_expose_an_actionable_list(self):
        self.work.inspect.return_value = {"constraints": [], "leaders": {}}
        self.panel.reply({"seq": 1, "query": {}})
        with patch("engine.profile.profile", return_value=[]) as read:
            for seq in (2, 3):
                report = self.panel.reply({"seq": seq, "insights": True})
                self.assertIn("insights", report)
                self.assertNotIn("jobs", report)
            read.assert_called_once()
        with self.assertRaises(ValueError):
            self.panel.reply({"seq": 4, "query": {}, "op": "view"})
        with self.assertRaises(ValueError):
            self.panel.reply({"seq": 5, "query": {}, "insights": True})
        self.panel.reply({"seq": 6})
        self.work.clear.assert_called_once()

    def test_profile_expires_and_refreshes_on_return_and_resume(self):
        self.work.inspect.return_value = {}
        with patch("engine.profile.profile", return_value=[]) as read, \
             patch.object(monitor, "_clocks") as clocks:
            for seq, now in enumerate([1, 20, 31, 32, 33, 34]):
                clocks.return_value = (now, now)
                self.panel.reply(dict(seq=seq, op="restart" if seq == 5 else "tick", insights=seq != 3))
            self.assertEqual(read.call_count, 4)

    def test_must_confirm_the_displayed_target(self):
        key = "33:101"
        self.work.signal.return_value = "sent"
        request = dict(seq=2, op="signal", key=key, force=False, query={"selected": key})
        self.panel.reply({"seq": 1, "query": {}})
        self.assertEqual(self.panel.reply(request)["effect"], "denied")
        for target, visible, allowed in [(key, False, True), (key, True, False), ("34:102", True, True)]:
            detail = dict(key=target, visible=visible, canEnd=allowed)
            self.work.view.return_value = {"detail": detail}
            self.panel.reply({"seq": 3, "op": "view", "query": {"selected": target}})
            self.assertEqual(self.panel.reply(request)["effect"], "denied")
        self.work.signal.assert_not_called()
        self.work.view.return_value = {"detail": dict(key=key, visible=True, canEnd=True)}
        self.panel.reply({"seq": 4, "op": "view", "query": {"selected": key}})
        self.assertEqual(self.panel.reply(request)["effect"], "sent")
        self.work.signal.assert_called_once_with(key, False)

    def test_recover_after_invalid_input_without_echoing_it(self):
        output = StringIO()
        monitor.serve(BytesIO(b'not json\n{"seq":1,"op":"unknown"}\n{"seq":2}\n'), output)
        first, second, good = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(first, {"error": True})
        self.assertEqual(second, first)
        self.assertEqual(good["seq"], 2)
        self.devices.close.assert_called_once()

    def test_overlong_line_stops_the_session(self):
        output = StringIO()
        monitor.serve(BytesIO(b" " * 262145 + b'{"seq":1}\n'), output)
        self.assertEqual(output.getvalue(), "")
        self.devices.close.assert_called_once()
