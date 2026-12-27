"""Run the real timer with Qt Core and synthetic link notifications."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


QML = shutil.which("qml6")
FIXTURE = Path(__file__).with_name("CheckpointTimerTest.qml").resolve()


@unittest.skipUnless(QML, "Qt 6 QML runner unavailable")
class CheckpointTimerTests(unittest.TestCase):
    def test_schedule(self):
        with tempfile.TemporaryDirectory() as folder:
            module = Path(folder) / "QtNetwork"
            module.mkdir()
            (module / "qmldir").write_text("module QtNetwork\nsingleton NetworkInformation 1.0 NetworkInformation.qml\n")
            (module / "NetworkInformation.qml").write_text("""
pragma Singleton
import QtQml
QtObject {
    enum Reachability { Unknown, Disconnected, Local, Site, Online }
    enum TransportMedium { Unknown, Ethernet, Cellular, WiFi, Bluetooth }
    property int reachability: 0
    property int transportMedium: 0
}
""")
            # Exercise local midnight at a fixed, non-hour offset from UTC.
            result = subprocess.run(
                [QML, "-a", "core", "-I", folder, FIXTURE], cwd=folder, timeout=5, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env=dict(HOME=folder, TMPDIR=folder, XDG_RUNTIME_DIR=folder, LANG="C.UTF-8",
                         TZ="Asia/Kathmandu", QT_FORCE_STDERR_LOGGING="1",
                         DBUS_SESSION_BUS_ADDRESS="disabled:", DBUS_SYSTEM_BUS_ADDRESS="disabled:"))
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("CHECKPOINT_PASS", result.stdout)
