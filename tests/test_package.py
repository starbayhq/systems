"""Exercise the packaging command on a disposable source tree."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "source"
        self.tool = self.source / "tools/package.py"
        self.tool.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1] / "tools/package.py", self.tool)
        self.manifest = {"version": "0.0.7", "id": "example.widget", "barWidget": {"defaultSection": "right"},
                         "entryPoints": {"barWidget": "Systems.qml", "other": "unchanged"}}
        self.files = {"Systems.qml": "Item {}",
                      "ui/Product.js": 'const release = "0.0.7"\nconst desktopId = "example.widget"\n',
                      "monitor.py": "# monitor", "engine/__init__.py": "", "ui/Panel.qml": "Item {}",
                      "ui/lib/Facts.js": "const a = 1", "assets/icon.svg": "<svg/>", "i18n/en.json": "{}"}
        for name, text in {**self.files, "LICENSE": "MIT", "manifest.json": json.dumps(self.manifest),
                           "engine/__pycache__/mock.pyc": "junk", "ui/.scratch.qml": "junk",
                           "tests/Local.qml": "junk", "ui/Panel.qml~": "junk"}.items():
            file = self.source / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)

    def build(self, output, *, fail=False):
        run = subprocess.run([sys.executable, "-IBS", self.tool, output], cwd=self.root,
                             capture_output=True, text=True, timeout=5)
        self.assertEqual(bool(run.returncode), fail, run.stderr)
        return run.stdout.strip()

    def test_only_runtime_files_and_manifest_entry_changes(self):
        output = self.root / "widget"
        entry = self.build(output)
        self.assertRegex(entry, r"^build-0\.0\.7-[0-9a-f]{16}/Systems\.qml$")
        build = Path(entry).parent
        self.assertEqual({f.name for f in output.iterdir()}, {"LICENSE", "manifest.json", str(build)})
        self.assertEqual((output / "LICENSE").read_text(), "MIT")
        self.manifest["entryPoints"]["barWidget"] = entry
        self.assertEqual(json.loads((output / "manifest.json").read_text()), self.manifest)
        actual = {f.relative_to(output / build).as_posix(): f.read_text()
                  for f in (output / build).rglob("*") if f.is_file()}
        self.assertEqual(actual, self.files)

    def test_same_version_gets_new_url_only_on_payload_change(self):
        entry = self.build(self.root / "first")
        (self.source / "engine/__pycache__/mock.pyc").write_text("changed")
        self.assertEqual(entry, self.build(self.root / "second"))
        (self.source / "ui/Panel.qml").write_text("Item { width: 5 }")
        self.assertNotEqual(entry, self.build(self.root / "third"))

    def test_refuses_relative_or_existing_output(self):
        self.build("relative", fail=True)
        self.assertFalse((self.root / "relative").exists())
        self.build(self.source, fail=True)
        self.assertEqual((self.source / "Systems.qml").read_text(), self.files["Systems.qml"])

    def test_mismatch_leaves_no_package(self):
        output = self.root / "widget"
        (self.source / "ui/Product.js").write_text('const release = "0.0.6"\nconst desktopId = "example.widget"\n')
        self.build(output, fail=True)
        self.assertFalse(output.exists())

    def test_desktop_id_matches_widget(self):
        output = self.root / "widget"
        info = self.source / "ui/Product.js"
        info.write_text(info.read_text().replace("example.widget", "other.widget"))
        self.build(output, fail=True)
        self.assertFalse(output.exists())
