"""Only synthetic driver replies. No NVIDIA hardware or running tasks required."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.gpu_apps import Clients, processes


def entries(*values):
    def read(handle, count, output):
        count._obj.value = len(values)
        if output is None:
            return 7 if values else 0
        for row, (pid, used) in zip(output, values):
            row.pid, row.used = pid, used
        return 0

    return read


class AppCountersTests(unittest.TestCase):
    def test_graphics_and_compute_allocations_do_not_stack(self):
        driver = SimpleNamespace(
            nvmlDeviceGetGraphicsRunningProcesses_v3=entries((33, 500), (52, 0)),
            nvmlDeviceGetComputeRunningProcesses_v3=entries((33, 500), (54, 2**34)),
        )
        self.assertEqual(processes(driver, None), Clients({
            33: {"memory": 500}, 52: {"memory": 0}, 54: {"memory": 2**34}}))

    def test_unknown_is_distinct_from_idle(self):
        driver = SimpleNamespace()
        self.assertIsNone(processes(driver, None))
        driver.nvmlDeviceGetGraphicsRunningProcesses_v2 = entries()
        self.assertIsNone(processes(driver, None))
        driver.nvmlDeviceGetComputeRunningProcesses_v2 = entries()
        self.assertEqual(processes(driver, None), Clients({}))
        driver.nvmlDeviceGetGraphicsRunningProcesses_v2 = entries((32, -1), (0, 10))
        self.assertIsNone(processes(driver, None))

    def test_partial_driver_query_preserves_the_other_list_and_warns(self):
        for graphics, compute in ((Mock(return_value=3), entries((88, 12))),
                                  (entries((88, 12)), Mock(return_value=3))):
            driver = SimpleNamespace(nvmlDeviceGetGraphicsRunningProcesses_v2=graphics,
                                     nvmlDeviceGetComputeRunningProcesses_v2=compute)
            self.assertEqual(processes(driver, None), Clients({88: {"memory": 12}}, query_failed=True))

    def test_client_without_metrics_still_counts_toward_coverage(self):
        driver = SimpleNamespace(nvmlDeviceGetGraphicsRunningProcesses_v3=entries((2, -1), (3, 0)),
                                 nvmlDeviceGetComputeRunningProcesses_v3=entries())
        self.assertEqual(processes(driver, None), Clients({2: {}, 3: {"memory": 0}}))

    @patch("engine.gpu_apps.time.time_ns", return_value=20_000_000_000)
    def test_latest_valid_sm_activity_of_active_clients_only(self, clock):
        def activity(handle, output, count, since):
            self.assertEqual(since.value, 19_000_000)
            values = [(4, 19_500_000, 5), (4, 19_400_000, 6), (4, 19_600_000, -1),
                      (5, 19_800_000, 0), (6, 19_400_000, 105), (7, 18_000_000, 2),
                      (8, 20_500_000, 50), (9, 19_600_000, 11)]
            count._obj.value = len(values)
            if output is None:
                return 7
            for row, (pid, timestamp, sm) in zip(output, values):
                row.pid, row.stamp, row.sm = pid, timestamp, sm
            return 0

        driver = SimpleNamespace(
            nvmlDeviceGetGraphicsRunningProcesses_v3=entries((4, 30), (5, -1), (6, 10), (7, 2), (8, 3)),
            nvmlDeviceGetProcessUtilization=activity)
        self.assertEqual(processes(driver, None), Clients({
            4: {"memory": 30, "activity": 5}, 5: {"activity": 0}, 6: {"memory": 10},
            7: {"memory": 2}, 8: {"memory": 3}}, query_failed=True))

    def test_driver_without_activity_samples_still_reports_memory(self):
        driver = SimpleNamespace(nvmlDeviceGetGraphicsRunningProcesses_v3=entries(),
                                 nvmlDeviceGetComputeRunningProcesses_v3=entries((2, 512)),
                                 nvmlDeviceGetProcessUtilization=Mock(return_value=6))
        self.assertEqual(processes(driver, None), Clients({2: {"memory": 512}}))

    def test_growth_during_enumeration_retries_once(self):
        def clients(handle, count, output):
            if output is None:
                count._obj.value = 1
                return 7
            if count._obj.value < 20:
                count._obj.value = 20
                return 7
            return entries((19, 23))(handle, count, output)

        reader = Mock(side_effect=clients)
        driver = SimpleNamespace(nvmlDeviceGetComputeRunningProcesses_v3=reader)
        self.assertEqual(processes(driver, None), Clients({19: {"memory": 23}}, query_failed=True))
        self.assertEqual(reader.call_count, 3)

    def test_bad_driver_count_does_not_allocate_a_huge_buffer(self):
        def impossible(handle, count, output):
            self.assertIsNone(output)
            count._obj.value = 2**32 - 1
            return 7

        self.assertIsNone(processes(SimpleNamespace(nvmlDeviceGetGraphicsRunningProcesses_v3=impossible), None))
