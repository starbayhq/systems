"""Exercise desktop retention in a disposable release bundle with a synthetic procfs."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "tools"))
import package


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / 'data 100% "quoted" $HOME'
        self.root = self.data / "starbay/systems"
        self.launcher = self.data / "applications/starbay.systems.desktop"
        self.source = self.home / "source"
        for path in ("manifest.json", "ui/Product.js", "assets/icon.svg", "engine/__init__.py",
                     "i18n/en.json", "LICENSE", "monitor.py"):
            target = self.source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / path, target)
        # Load the installer as shipped, without package.py or the source manifest beside it.
        tool = self.home / "release/tools/desktop.py"
        tool.parent.mkdir(parents=True)
        shutil.copyfile(SOURCE / "tools/desktop.py", tool)
        shutil.copytree(SOURCE / "desktop", tool.parents[1] / "desktop")
        spec = importlib.util.spec_from_file_location("desktop", tool)
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        self.tool.PROC = self.home / "proc"
        self.tool.MODULES = {name: self.home / "modules" / name for name in ("Ui", "Commons")}
        for folder in self.tool.MODULES.values():
            folder.mkdir(parents=True)
        self.process(os.getpid(), "desktop.py")
        self.validate = self.enterContext(patch("subprocess.run"))
        self.enterContext(redirect_stderr(StringIO()))

    def process(self, pid, *args, cwd=None):
        folder = self.tool.PROC / str(pid)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cmdline").write_bytes(b"\0".join(map(os.fsencode, args)) + b"\0")
        if cwd:
            (folder / "cwd").symlink_to(cwd)
        return folder

    def install(self, revision, *, keep=True):
        bundle = self.home / revision
        if not bundle.exists():
            (self.source / "Systems.qml").write_text(revision)
            package.package(self.source, bundle)
        self.tool.install(bundle, self.data, keep_all=keep)
        return self.tool._launcher(self.launcher, self.root)[0]

    def maintain(self, **options):
        with redirect_stdout(StringIO()) as output:
            self.tool.maintain(self.data, **options)
        return output.getvalue()

    def test_early_build_without_product_file_still_requires_exact_hash(self):
        build = self.install("before-product")
        (build / "ui/Product.js").unlink()
        (build / "ui/Desk.qml").write_text("Item {}")
        manifest = self.tool.LEGACY_MANIFEST.replace(b"@VERSION@", b"0.0.11")
        files = {p.relative_to(build): p.read_bytes() for p in build.rglob("*")
                 if p.is_file() and p.name != "shell.qml"}
        files[Path("manifest.json")] = manifest
        digest = hashlib.sha256()
        for path in sorted(files):
            digest.update(path.as_posix().encode() + b"\0" + hashlib.sha256(files[path]).digest())
        shell = hashlib.sha256((build / "shell.qml").read_bytes()).hexdigest()[:12]
        early = build.rename(self.root / ("build-0.0.11-" + digest.hexdigest()[:16] + "-" + shell))
        self.assertTrue(self.tool._verified(early))
        (early / "ui/Desk.qml").write_text("Item { width: 5 }")
        self.assertFalse(self.tool._verified(early))

    def test_real_package_hash_legacy_upgrade_repeat_and_rollback(self):
        version = json.loads((SOURCE / "manifest.json").read_text())["version"]
        (self.source / "manifest.json").write_bytes(self.tool.LEGACY_MANIFEST.replace(b"@VERSION@", b"0.1.1"))
        product = self.source / "ui/Product.js"
        product.write_text(product.read_text().replace(version, "0.1.1"))
        first = self.install("first")
        shell = hashlib.sha256((first / "shell.qml").read_bytes()).hexdigest()[:12]
        first = first.rename(self.root / (first.name.rsplit("-", 1)[0] + "-" + shell))
        self.launcher.write_bytes(self.tool._launcher_text(first, None))
        self.assertNotIn("X-Starbay-Previous", self.launcher.read_text())
        for path in ("manifest.json", "ui/Product.js"):
            shutil.copyfile(SOURCE / path, self.source / path)
        second = self.install("second")
        self.assertIn(first.name, self.launcher.read_text())
        third = self.install("third")
        first.touch()
        original = self.launcher.read_bytes()
        preview = self.maintain(preview=True)
        self.assertIn("would remove " + first.name, preview)
        self.assertIn("keep previous " + second.name, preview)
        self.assertEqual(set(self.root.iterdir()), {first, second, third})
        self.install("third", keep=False)
        self.assertEqual(self.launcher.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), {second, third})
        self.maintain(rollback=True)
        self.assertEqual(self.tool._launcher(self.launcher, self.root), (second, third))
        self.maintain(rollback=True)
        self.assertEqual(self.launcher.read_bytes(), original)

    def test_installed_fingerprint_survives_manifest_changes_and_covers_shell(self):
        manifest = self.source / "manifest.json"
        updated = dict(json.loads(manifest.read_bytes()), description="Updated description")
        manifest.write_text(json.dumps(updated))
        first = self.install("first")
        shell = self.tool.DESKTOP / "shell.qml"
        shell.write_text(shell.read_text() + "// Updated desktop layout\n")
        second = self.install("first")
        self.assertEqual(first.name.rsplit("-", 1)[0], second.name.rsplit("-", 1)[0])
        self.assertNotEqual(first, second)
        self.assertTrue(self.tool._verified(first))
        self.maintain(rollback=True)
        self.assertEqual(self.tool._launcher(self.launcher, self.root), (first, second))

    def test_active_shell_without_helper_relative_path_helper_and_other_launcher(self):
        window, relative, helper, shortcut, linked, old, previous, current = (
            self.install(revision) for revision in "abcdefgh")
        self.process(101, "/usr/bin/qs", "-n", "-p", window / "shell.qml")
        self.process(102, "quickshell", "-p", "shell.qml", cwd=relative)
        self.process(103, "python3", "-IBS", helper / "monitor.py")
        extra = self.launcher.parent / "shortcuts/other.desktop"
        extra.parent.mkdir()
        extra.write_text(self.tool._launcher_text(shortcut, None).decode())
        alias = self.root / "favorite"
        alias.symlink_to(linked)
        report = self.maintain()
        for path in (window, relative, helper, shortcut, linked):
            self.assertIn("keep referenced " + path.name, report)
            self.assertTrue(path.is_dir())
        self.assertFalse(old.exists())
        self.assertEqual(alias.readlink(), linked)
        for pid in (101, 102, 103):
            shutil.rmtree(self.tool.PROC / str(pid))
        extra.unlink()
        alias.unlink()
        self.maintain()
        self.assertEqual(set(self.root.iterdir()), {current, previous})

    def test_rollback_restores_matching_icon_and_failed_switch_leaves_it_intact(self):
        first = self.install("a")
        icon = self.data / "icons/hicolor/scalable/apps/starbay.systems.svg"
        original = icon.read_bytes()
        (self.source / "assets/icon.svg").write_bytes(b"<svg/>")
        second = self.install("b")
        self.assertEqual(icon.read_bytes(), b"<svg/>")
        replace = os.replace

        def fail_launcher(source, target):
            if target == self.launcher:
                raise OSError("Could not publish")
            replace(source, target)

        with patch("os.replace", side_effect=fail_launcher), self.assertRaisesRegex(OSError, "publish"):
            self.maintain(rollback=True)
        self.assertEqual(self.tool._launcher(self.launcher, self.root), (second, first))
        self.assertEqual(icon.read_bytes(), b"<svg/>")
        self.maintain(rollback=True)
        self.assertEqual(icon.read_bytes(), original)
        icon.write_bytes(b"custom artwork")
        with self.assertRaisesRegex(ValueError, "unrelated icon"):
            self.maintain(rollback=True)
        self.assertEqual(icon.read_bytes(), b"custom artwork")

    def test_user_content_and_uncertain_builds_are_never_removed(self):
        edited, shell, extra, link, module, empty, pipe, hardlink, renamed, old, previous, current = (
            self.install(revision) for revision in "abcdefghijkl")
        (edited / "ui/Product.js").write_text("my edits")
        (shell / "shell.qml").write_text("local window")
        (extra / ".notes").write_text("keep me")
        (link / "monitor.py").unlink()
        (link / "monitor.py").symlink_to(self.source / "monitor.py")
        (module / "Ui").unlink()
        (module / "Ui").symlink_to(self.source)
        (empty / "notes").mkdir()
        os.mkfifo(pipe / "stream")
        (self.home / "mine").hardlink_to(hardlink / "LICENSE")
        wrong = self.root / ("build-0.2.0-" + "a" * 16 + "-" + renamed.name[-16:])
        renamed.rename(wrong)
        alias = self.root / renamed.name
        alias.symlink_to(self.source)
        (self.root / "scratch").mkdir()
        (self.root / "notes").write_text("keep")
        expected = set(self.root.iterdir()) - {old}
        self.maintain()
        self.assertEqual(set(self.root.iterdir()), expected)
        self.assertEqual((edited / "ui/Product.js").read_text(), "my edits")
        self.assertEqual(alias.readlink(), self.source)
        self.assertEqual((module / "Ui").readlink(), self.source)
        self.assertTrue((self.source / "monitor.py").is_file())
        self.assertEqual((self.root / "notes").read_text(), "keep")

    def test_no_verified_rollback_no_cleanup(self):
        first, second, third = (self.install(revision) for revision in "abc")
        (second / "LICENSE").write_text("local")
        self.assertIn("Skipped cleanup", self.maintain())
        with self.assertRaisesRegex(ValueError, "No verified"):
            self.maintain(rollback=True)
        self.assertEqual(set(self.root.iterdir()), {first, second, third})
        self.launcher.write_bytes(self.tool._launcher_text(third, None))
        self.install("c", keep=False)
        self.assertEqual(set(self.root.iterdir()), {first, second, third})

    def test_rollback_can_recover_from_a_damaged_current_build(self):
        first, second = (self.install(revision) for revision in "ab")
        (second / "shell.qml").write_text("local changes")
        self.maintain(rollback=True)
        self.assertEqual(self.tool._launcher(self.launcher, self.root), (first, None))
        self.assertEqual((second / "shell.qml").read_text(), "local changes")

    def test_unknown_activity_or_changed_launcher_prevents_cleanup(self):
        first, second, third = (self.install(revision) for revision in "abc")
        process = self.process(101, "qs")
        (process / "cmdline").unlink()
        with self.assertRaises(OSError):
            self.maintain()
        (process / "cmdline").write_bytes(b"")
        (process / "status").write_text("State:\tS (sleeping)\n")
        with self.assertRaisesRegex(ValueError, "Incomplete process"):
            self.maintain()
        self.launcher.write_bytes(self.launcher.read_bytes() + b"# custom\n")
        with self.assertRaisesRegex(ValueError, "modified launcher"):
            self.maintain()
        self.assertEqual(set(self.root.iterdir()), {first, second, third})

    def test_new_reference_during_cleanup_restores_the_entire_build(self):
        first, second, third = (self.install(revision) for revision in "abc")
        before = self.tool._verified(first)
        with patch.object(self.tool, "_active", side_effect=[set(), {first.name}]):
            self.assertIn("keep changed or active", self.maintain())
        self.assertEqual(self.tool._verified(first), before)
        self.assertEqual(set(self.root.iterdir()), {first, second, third})

    def test_temporarily_empty_command_is_checked_again_for_references(self):
        first, old, previous, current = (self.install(revision) for revision in "abcd")
        process = self.process(101, "qs")
        (process / "cmdline").write_bytes(b"")
        (process / "status").write_text("State:\tR (running)\n")
        with patch("time.sleep", side_effect=lambda delay: self.process(101, "qs", "-p", first / "shell.qml")):
            self.assertIn("keep referenced " + first.name, self.maintain())
        self.assertFalse(old.exists())
        self.assertEqual(set(self.root.iterdir()), {first, previous, current})

    def test_failed_final_process_scan_restores_the_whole_batch(self):
        builds = [self.install(revision) for revision in "abcdef"]
        with patch.object(self.tool, "_active", side_effect=[set(), ValueError("Incomplete process information")]):
            with self.assertRaisesRegex(ValueError, "Incomplete process"):
                self.maintain()
        self.assertEqual(set(self.root.iterdir()), set(builds))
        self.assertTrue(all(self.tool._verified(build) for build in builds))
        with patch.object(self.tool, "_active", side_effect=[set(), {builds[1].name}]) as scan:
            self.maintain()
            self.assertEqual(scan.call_count, 2)
        self.assertEqual(set(self.root.iterdir()), {builds[1], builds[4], builds[5]})

    def test_launcher_change_during_cleanup_preserves_all_builds(self):
        first, second, third = (self.install(revision) for revision in "abc")

        def change_launcher(root, launcher):
            if not first.exists():
                launcher.write_bytes(self.tool._launcher_text(first, second))
            return set()

        with patch.object(self.tool, "_active", side_effect=change_launcher):
            with self.assertRaisesRegex(ValueError, "changed during cleanup"):
                self.maintain()
        self.assertEqual(set(self.root.iterdir()), {first, second, third})
        self.assertEqual(self.tool._launcher(self.launcher, self.root), (first, second))
        self.assertTrue(self.tool._verified(first))

    def test_linked_installation_root_is_never_traversed_for_cleanup(self):
        paths = [self.install(revision) for revision in "abc"]
        original = self.home / "original"
        self.root.rename(original)
        self.root.symlink_to(original)
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            self.maintain()
        self.assertEqual(self.root.readlink(), original)
        self.assertEqual(set(self.root.iterdir()), set(paths))

    def test_content_changes_during_retirement_are_preserved(self):
        first, second, third = (self.install(revision) for revision in "abc")
        move = self.tool._move

        def changed(source, destination):
            move(source, destination)
            if source == first:
                (destination / "my notes").write_text("keep")

        with patch.object(self.tool, "_move", side_effect=changed):
            self.assertIn("keep changed or active", self.maintain())
        self.assertEqual((first / "my notes").read_text(), "keep")
        self.assertEqual(set(self.root.iterdir()), {first, second, third})

    def test_publish_failure_and_existing_target_edits_preserve_installed_builds(self):
        first, second = (self.install(revision) for revision in "ab")
        original = self.launcher.read_bytes()
        self.validate.side_effect = subprocess.CalledProcessError(1, "desktop-file-validate")
        with self.assertRaises(subprocess.CalledProcessError):
            self.install("c", keep=False)
        self.assertTrue(first.is_dir())
        self.assertTrue(second.is_dir())
        self.assertEqual(self.launcher.read_bytes(), original)
        (second / "Systems.qml").write_text("local")
        with self.assertRaisesRegex(ValueError, "modified"):
            self.install("b", keep=False)
        self.assertEqual((second / "Systems.qml").read_text(), "local")
        self.assertEqual(self.launcher.read_bytes(), original)
