import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.profile import profile


class ProfileTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dmi = self.root / "sys/class/dmi/id"
        self.cpu = self.root / "sys/devices/system/cpu"
        self.uname = self.enterContext(patch("engine.profile.os.uname"))
        self.uname.return_value = SimpleNamespace(machine="aarch64", nodename="private")

    def put(self, path, text):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")

    def facts(self):
        return profile(self.root / "proc", self.root / "sys", self.root / "etc")

    def test_public_fields_only(self):
        self.put("etc/os-release", 'PRETTY_NAME="Example Linux 5 (Blue)"\nVERSION_ID=5\nID=private')
        self.put("proc/sys/kernel/osrelease", "6.12.1-test")
        self.put("proc/sys/kernel/hostname", "private")
        self.put(self.dmi / "product_name", "Notebook  15")
        self.put(self.dmi / "product_serial", "private")
        self.put(self.dmi / "product_uuid", "private")
        self.put(self.dmi / "bios_version", "F10")
        self.put(self.dmi / "bios_date", "01/02/2025")
        for i, governor in enumerate(("powersave", "performance", "powersave")):
            policy = self.cpu / f"cpufreq/policy{i}"
            self.put(policy / "scaling_governor", governor)
            self.put(policy / "scaling_driver", "example_driver")
        self.assertEqual(self.facts(), [
            ["Distribution", "Example Linux 5 (Blue)", ""],
            ["Kernel", "6.12.1-test", ""],
            ["Architecture", "aarch64", ""],
            ["Model", "Notebook 15", ""],
            ["BIOS version", "F10", ""],
            ["BIOS date", "01/02/2025", ""],
            ["CPU governor", "performance, powersave", ""],
            ["Scaling driver", "example_driver", ""],
        ])

    def test_use_descriptive_board_name_when_model_is_only_its_code(self):
        self.put(self.dmi / "product_name", "MS-1234")
        self.put(self.dmi / "board_name", "Example Mainboard (MS-1234)")
        self.assertIn(["Motherboard", "Example Mainboard (MS-1234)", ""], self.facts())
        self.assertFalse(any(key == "Model" for key, *_ in self.facts()))

    def test_boot_time_uses_only_the_kernel_timestamp(self):
        self.put("proc/stat", "cpu 1 2 3 4\nbtime  1735776000\nprocesses 200")
        self.assertEqual(self.facts(), [
            ["Boot time", "1735776000", ""],
            ["Architecture", "aarch64", ""],
        ])
        for stamp in ("", "0", "-1", "1234 unexpected", "01234567890123456789"):
            with self.subTest(stamp=stamp):
                self.put("proc/stat", f"btime {stamp}")
                self.assertEqual(self.facts(), [["Architecture", "aarch64", ""]])

    def test_fallbacks(self):
        self.put("etc/os-release", 'PRETTY_NAME="broken\nNAME="Example Linux"\nVERSION_ID="3.1"')
        self.put(self.dmi / "product_name", "To Be Filled By O.E.M.")
        self.put(self.dmi / "board_name", "Example Board")
        self.put(self.dmi / "bios_version", "Default string")
        self.put(self.cpu / "cpu0/cpufreq/scaling_governor", "schedutil")
        self.assertEqual(self.facts(), [
            ["Distribution", "Example Linux 3.1", ""],
            ["Architecture", "aarch64", ""],
            ["Motherboard", "Example Board", ""],
            ["CPU governor", "schedutil", ""],
        ])

    def test_missing_or_unusable_fields(self):
        self.uname.side_effect = OSError
        self.assertEqual(self.facts(), [])
        self.put("etc/os-release", "ID=private\nVERSION_ID=4")
        self.put(self.dmi / "product_name", "System Product Name")
        self.put(self.dmi / "board_name", "Unknown")
        self.put(self.dmi / "bios_date", "\x1b[31m")
        self.assertEqual(self.facts(), [])


if __name__ == "__main__":
    unittest.main()
