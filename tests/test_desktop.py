"""Exercise desktop packaging without a running shell or a user's application directory."""
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
TOOL = SOURCE / "tools/desktop.py"
APP = "starbay.systems"


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / "App data 100%"
        self.bundle = self.home / APP
        self.bundle.mkdir()
        (self.bundle / "LICENSE").write_text("MIT")
        self.launcher = self.data / "applications/starbay.systems.desktop"
        self.icon = self.data / "icons/hicolor/scalable/apps/starbay.systems.svg"
        self.widget("a")

    def widget(self, revision):
        build = self.bundle / ("build-0.0.1-" + revision * 16)
        (build / "assets").mkdir(parents=True)
        (build / "assets/icon.svg").write_text("<svg/>")
        (build / "Systems.qml").write_text(revision)
        manifest = {"id": APP, "entryPoints": {"barWidget": build.name + "/Systems.qml"}}
        (self.bundle / "manifest.json").write_text(json.dumps(manifest))

    def install(self, data):
        # The separate window smoke test exercises real Omarchy and desktop-file-validate.
        is_dir = Path.is_dir
        modules = {Path("/usr/share/omarchy/shell") / name for name in ("Ui", "Commons")}
        with (patch.dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(data)),
              patch.object(sys, "argv", [str(TOOL), str(self.bundle)]),
              patch.object(Path, "is_dir", lambda p: p in modules or is_dir(p)),
              patch("subprocess.run") as validate, redirect_stdout(StringIO()) as output):
            runpy.run_path(str(TOOL), run_name="__main__")
            validate.assert_called_once()
            self.assertEqual(validate.call_args.args[0][0], "/usr/bin/desktop-file-validate")
            return Path(output.getvalue().strip())

    def test_repeat_and_upgrade_preserve_running_build(self):
        self.assertEqual(self.install(self.data), self.launcher)
        root = self.data / "starbay/systems"
        first, = root.iterdir()
        original = self.launcher.read_text()
        self.assertIn(' -p "' + str(first / "shell.qml").replace("%", "%%") + '"', original)
        self.assertEqual(self.icon.read_text(), "<svg/>")
        self.install(self.data)
        self.assertEqual(list(root.iterdir()), [first])
        self.assertEqual(self.launcher.read_text(), original)
        self.widget("b")
        self.install(self.data)
        second, = set(root.iterdir()) - {first}
        self.assertIn(second.name, self.launcher.read_text())
        self.assertEqual((first / "Systems.qml").read_text(), "a")
        self.assertEqual((second / "Systems.qml").read_text(), "b")
        self.assertEqual((second / "shell.qml").read_bytes(), (SOURCE / "desktop/shell.qml").read_bytes())
        self.assertEqual((second / "LICENSE").read_text(), "MIT")
        self.assertFalse((self.home / ".local").exists())

    def test_empty_xdg_uses_home(self):
        self.assertEqual(self.install(""), self.home / ".local/share/applications/starbay.systems.desktop")

    def assert_refused(self, data, reason):
        with redirect_stderr(StringIO()) as output, self.assertRaises(SystemExit) as error:
            self.install(data)
        self.assertEqual(error.exception.code, 2)
        self.assertIn(reason, output.getvalue())

    def test_relative_xdg_is_rejected(self):
        with chdir(self.home):
            self.assert_refused("relative", "absolute XDG data path")
        self.assertFalse((self.home / "relative").exists())

    def test_foreign_files_and_dangling_links_are_untouched(self):
        for path in (self.launcher, self.icon):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("unrelated")
                self.assert_refused(self.data, "unrelated")
                self.assertEqual(path.read_text(), "unrelated")
                path.unlink()
                path.symlink_to(self.home / "missing")
                self.assert_refused(self.data, "unrelated")
                self.assertEqual(path.readlink(), self.home / "missing")
                path.unlink()
                self.assertFalse((self.data / "starbay").exists())
