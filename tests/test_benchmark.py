"""Synthetic timing, output and isolation checks. No live process sampling."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import benchmark as bench
import benchmark_panel
import benchmark_window


class BenchmarkTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)

    def test_private_fresh_state(self):
        env = bench.environment(self.home)
        self.assertEqual(env["HOME"], str(self.home))
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
                    "XDG_RUNTIME_DIR", "TMPDIR"):
            path = Path(env[key])
            self.assertEqual(path.parent, self.home)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertNotIn("DISPLAY", env)
        self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", env)

    def test_matching_interval_and_request_shape(self):
        self.assertEqual(bench.command("top", 2000, self.home), ["/usr/bin/top", "-d", "2.0"])
        args = bench.command("btop", 2000, self.home)
        self.assertEqual(args[-2:], ["-u", "2000"])
        self.assertEqual(Path(args[2]).read_text(), 'clock_format = ""\n')
        self.assertEqual(bench.command("systems-overview", 2000, self.home)[-1], "--bar")
        self.assertNotIn("query", json.loads(bench.packet("systems-overview", 1)))
        packet = json.loads(bench.packet("systems-processes", 2))
        self.assertEqual((packet["op"], packet["seq"]), ("tick", 2))
        self.assertEqual(packet["query"], dict(mode="processes", sort="cpu", limit=50))

    def test_average_cpu_and_median_memory_exclude_warmup(self):
        readings = [bench.Sample(0, 600000000, 80000, 50000),
                    bench.Sample(2000000000, 605000000, 1024, 512),
                    bench.Sample(4000000000, 620000000, 3072, 1024)]
        result = bench.summary("example", 2000, readings)
        self.assertEqual(result, dict(case="example", requested_ms=2000, actual_ms=2000, refreshes=2,
                                      cpu_ms_per_refresh=10, cpu_percent=0.5, rss_mib=2, pss_mib=0.75))
        readings[-1] = readings[-1]._replace(pss=None)
        self.assertIsNone(bench.summary("example", 2000, readings)["pss_mib"])

    def test_window_and_helper_costs_use_the_same_intervals(self):
        def pair(second, window_ms, helper_ms):
            wall = second * 1_000_000_000
            return (bench.Sample(wall, window_ms * 1_000_000, 1024, 512),
                    bench.Sample(wall + 1, helper_ms * 1_000_000, 2048, 768))

        samples = [pair(0, 4, 21), pair(2, 7, 28), pair(4, 8, 33)]
        report = benchmark_window.summary("tasks", samples)
        self.assertEqual(report["refreshes"], 2)
        self.assertEqual(report["window_cpu_ms_per_refresh"], 2)
        self.assertEqual(report["helper_cpu_ms_per_refresh"], 6)
        self.assertEqual(report["cpu_ms_per_refresh"], 8)
        self.assertEqual(report["pss_mib"], 1.25)
        idle = benchmark_window.summary("paused", [samples[0], pair(8, 4, 21)])
        self.assertEqual((idle["idle_ms"], idle["refreshes"]), (8000, 0))
        self.assertFalse(any("per_refresh" in key for key in idle))

    def test_cadence_drift_is_rejected(self):
        start = bench.Sample(0, 0, 1024, None)
        for wall in (10000000, 4000000000):
            with self.assertRaisesRegex(RuntimeError, "cadence"):
                bench.summary("test", 2000, [start, start._replace(wall=wall)])

    def test_frame_probes_require_their_own_completion_and_discard_diagnostics(self):
        addresses = dict(WAYLAND_DISPLAY="test", XDG_RUNTIME_DIR="test", DBUS_SESSION_BUS_ADDRESS="test")
        with patch.dict(os.environ, addresses), patch.object(benchmark_panel.subprocess, "run") as launch:
            launch.return_value.returncode = 0
            timing = 'qml: TASK_FRAME {"action":"sort","ms":14}\n'
            for index, end in enumerate(("PANEL_FRAMES_DONE", "TASK_FRAME_FAIL\nTASK_FRAMES_DONE",
                                         "TypeError\nTASK_FRAMES_DONE", "TASK_FRAMES_DONE")):
                folder = self.home / str(index)
                folder.mkdir()
                launch.return_value.stdout = 'private\nPANEL_FRAME {"ms":42}\n' + timing + end
                if end == "TASK_FRAMES_DONE":
                    self.assertEqual(benchmark_panel.capture(folder, "Task"), [dict(action="sort", ms=14)])
                else:
                    with self.assertRaises(SystemExit) as error:
                        benchmark_panel.capture(folder, "Task")
                    self.assertNotIn("private", str(error.exception))

    def test_common_rss_with_optional_pss(self):
        (self.home / "status").write_text("VmPeak: 2048 kB\nVmRSS: 1300 kB\n")
        with patch.object(bench.time, "monotonic_ns", return_value=5), \
                patch.object(bench.time, "clock_gettime_ns", return_value=9):
            self.assertEqual(bench.sample(123, self.home), bench.Sample(5, 9, 1300, None))
            (self.home / "smaps_rollup").write_text("Rss: 1420 kB\nPss: 900 kB\n")
            self.assertEqual(bench.sample(123, self.home), bench.Sample(5, 9, 1300, 900))

    def test_helper_replies_discarded_and_errors_redacted(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        os.write(writer, b'{"seq":42,"jobs":{"rows":["private"]}}\n')
        self.assertIsNone(bench.drain(reader, 42, .5))
        os.write(writer, b'{"seq":42,"jobs":{"rows":["private"]}}\n')
        with self.assertRaises(RuntimeError) as error:
            bench.drain(reader, 43, .5)
        self.assertNotIn("private", str(error.exception))

    def test_terminal_control_sequence_does_not_count_as_a_screen_update(self):
        with patch.object(bench.select, "select", side_effect=[
            ([7], [], []), ([7], [], []), ([], [], [])
        ]) as ready, patch.object(bench.os, "read", side_effect=[b"\x1b[?1049h", b"x" * 1024]):
            bench.drain(7, None, 1)
        self.assertGreater(ready.call_args_list[1].args[-1], .04)
        self.assertEqual(ready.call_args_list[2].args[-1], .04)


if __name__ == "__main__":
    unittest.main()
