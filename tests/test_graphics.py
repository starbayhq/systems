import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.graphics import extra


def read(**responses):
    def query(method, *outputs):
        if method not in responses:
            return False
        values = responses[method]
        if method == "UtilizationRates":
            usage = outputs[0]._obj
            usage.gpu, usage.memory = values
        else:
            for output, value in zip(outputs, values, strict=True):
                output._obj.value = value
        return True

    return extra(query)


class GraphicsTests(unittest.TestCase):
    def test_engine_activity_and_watts(self):
        result = read(UtilizationRates=(73, 8), EncoderUtilization=(0, 500000),
                      DecoderUtilization=(100, 100000), EnforcedPowerLimit=(79500,))
        self.assertEqual(result, dict(load=73, memoryActivity=8, encoder=0,
                                      decoder=100, powerLimit=79.5))

    def test_missing_or_invalid_measurements(self):
        self.assertEqual(read(), {})
        self.assertEqual(read(UtilizationRates=(101, 42), DecoderUtilization=(-1, 100),
                              EnforcedPowerLimit=(-1,)), {"memoryActivity": 42})
        self.assertEqual(read(UtilizationRates=(0, 101), EnforcedPowerLimit=(0,)), {"load": 0})

    def test_compact_checks_active_limits_without_querying_technical_sensors(self):
        calls = []

        def query(method, *outputs):
            calls.append(method)
            if method == "CurrentClocksThrottleReasons":
                outputs[0]._obj.value = 0x20
                return True
            return False

        self.assertEqual(extra(query, compact=True), {"thermalSlowdown": True})
        self.assertEqual(calls, ["UtilizationRates", "CurrentClocksEventReasons", "CurrentClocksThrottleReasons"])

    def test_specific_active_reasons(self):
        for thermal in (0x20, 0x40):
            result = read(CurrentClocksEventReasons=(thermal | 0x04,))
            self.assertIs(result["thermalSlowdown"], True)
            self.assertIs(result["powerCapped"], True)

    def test_only_report_inactive_if_supported(self):
        self.assertEqual(read(CurrentClocksEventReasons=(0x08 | 0x80,)), {})
        self.assertEqual(read(SupportedClocksEventReasons=(0x64,)), {})
        self.assertEqual(read(CurrentClocksEventReasons=(-1,)), {})
        self.assertEqual(read(CurrentClocksEventReasons=(0,), SupportedClocksEventReasons=(0x24,)),
                         {"powerCapped": False})

    def test_legacy_names_and_idle_clocks(self):
        result = read(CurrentClocksThrottleReasons=(1,), SupportedClocksThrottleReasons=(0x64,))
        self.assertIs(result["thermalSlowdown"], False)
        self.assertIs(result["powerCapped"], False)
