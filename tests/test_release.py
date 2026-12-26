"""Exercise the distribution archives without needing a checkout or user data."""

import hashlib
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "tests")))

    def example(self, name):
        folder = self.root / name
        source, output = folder / "source", folder / "artifacts"
        output.mkdir(parents=True)
        for path in ("LICENSE", "manifest.json", "CHANGELOG.md", "INSTALL.md", "Systems.qml",
                     "monitor.py", "tools/desktop.py", "tools/widget.py", "tools/package.py", "desktop/shell.qml",
                     "desktop/starbay.systems.desktop", "ui/Product.js", "assets/icon.svg",
                     "assets/starbay.systems.svg", "assets/logo-dark.svg", "i18n/en.json", "engine/__init__.py"):
            (source / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, source / path)
        return source, output

    def test_reproducible_complete_archives(self):
        a, first = self.example("first")
        b, second = self.example("second")
        (b / "Systems.qml").touch()
        release.build(a, first)
        release.build(b, second)
        sums = (first / "SHA256SUMS").read_text()
        self.assertEqual(sums, (second / "SHA256SUMS").read_text())
        self.assertEqual(len(sums.splitlines()), 2)
        for row in sums.splitlines():
            digest, name = row.split()
            target = first / name
            self.assertEqual(digest, hashlib.sha256(target.read_bytes()).hexdigest())
            with tarfile.open(target) as tar:
                self.assertTrue(all(item.isfile() and not item.uid and not item.uname and not item.mtime
                                    for item in tar))
                tar.extractall(self.root, filter="data")
            root = self.root / name.removesuffix(".tar.gz")
            self.assertEqual((root / "LICENSE").read_bytes(), (a / "LICENSE").read_bytes())
            self.assertEqual((root / "tools/widget.py").read_bytes(), (a / "tools/widget.py").read_bytes())
            if name.endswith("-omarchy.tar.gz"):
                widget = root / "starbay.systems"
                manifest = json.loads((widget / "manifest.json").read_bytes())
                entry = widget / manifest["entryPoints"]["barWidget"]
                assets = entry.parent / "assets"
                self.assertEqual(entry.read_bytes(), (a / "Systems.qml").read_bytes())
                self.assertTrue((root / "desktop/shell.qml").is_file())
                self.assertTrue((root / "tools/desktop.py").is_file())
                self.assertFalse((root / "tools/package.py").exists())
            else:
                assets = root / "assets"
                self.assertTrue((root / "tools/package.py").is_file())
                self.assertTrue((root / "CHANGELOG.md").is_file())
            for icon in ("icon.svg", "starbay.systems.svg"):
                self.assertEqual((assets / icon).read_bytes(), (a / "assets/logo-dark.svg").read_bytes())

    def test_missing_notes_or_mismatched_project_icon_stops_packaging(self):
        for name in ("CHANGELOG.md", "assets/icon.svg", "assets/starbay.systems.svg"):
            with self.subTest(name=name):
                source, output = self.example(Path(name).stem)
                (source / name).write_text("wrong")
                with self.assertRaises(ValueError):
                    release.build(source, output)
                self.assertFalse(list(output.iterdir()))

    def test_matching_icons_must_also_match_the_cream_wave_logo(self):
        source, output = self.example("stale-icons")
        assets = source / "assets"
        changed = (assets / "logo-dark.svg").read_bytes() + b"\n"
        for icon in ("icon.svg", "starbay.systems.svg"):
            (assets / icon).write_bytes(changed)
        with self.assertRaises(ValueError):
            release.build(source, output)
        self.assertFalse(list(output.iterdir()))

    def test_existing_output_is_preserved(self):
        marker = self.root / "SHA256SUMS"
        marker.write_text("keep")
        with self.assertRaises(ValueError):
            release.release(self.root)
        self.assertEqual(marker.read_text(), "keep")
