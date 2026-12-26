"""Install synthetic widget trees under a temporary HOME with a fake shell."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import widget


def package(folder, version):
    build = folder / ("build-" + version + "-" + "a" * 16)
    build.mkdir(parents=True)
    entry = build / "Systems.qml"
    entry.write_text(version)
    manifest = dict(id=widget.APP, version=version, kinds=["bar-widget"],
                    entryPoints=dict(barWidget=build.name + "/Systems.qml"))
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return entry


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / "elsewhere")))
        self.plugins = self.home / ".config/omarchy/plugins"
        self.live = self.plugins / widget.APP
        self.source = self.home / "New bundle" / widget.APP
        self.entry = package(self.source, "0.2.0")
        self.run = self.enterContext(patch.object(widget, "_run"))
        self.sleep = self.enterContext(patch.object(widget.time, "sleep"))

    def test_install_validates_a_hidden_copy_and_waits_for_discovery(self):
        def validate(*args):
            self.assertEqual(args[:3], ("omarchy", "plugin", "validate"))
            stage = Path(args[3])
            self.assertEqual(stage.parent.parent, self.plugins)
            self.assertTrue(stage.parent.name.startswith("."))
            self.assertFalse(self.live.exists())
            self.assertTrue((stage / "manifest.json").is_file())
            self.run.side_effect = ["", "[]", '[{"id":"starbay.systems"}]', ""]

        self.run.side_effect = validate
        self.assertIsNone(widget.install(self.source))
        self.assertEqual(self.run.call_args_list[1:], [
            call("omarchy-shell", "shell", "rescanPlugins"),
            call("omarchy", "plugin", "list", "--json"),
            call("omarchy", "plugin", "list", "--json"),
            call("omarchy", "plugin", "enable", widget.APP)])
        self.assertEqual(list(self.plugins.iterdir()), [self.live])
        self.assertFalse((self.home / "elsewhere").exists())
        self.assertTrue(self.entry.is_file())

    def test_discovery_timeout_leaves_a_recoverable_installation(self):
        self.run.return_value = "[]"
        with self.assertRaisesRegex(ValueError, "omarchy plugin enable"):
            widget.install(self.source)
        self.assertEqual(self.sleep.call_count, 40)
        self.assertTrue((self.live / "manifest.json").is_file())
        self.assertNotIn(call("omarchy", "plugin", "enable", widget.APP), self.run.call_args_list)

    def test_upgrade_and_restore_leave_enablement_and_placement_to_the_shell(self):
        old = package(self.live, "0.1.1").relative_to(self.live)
        new = self.entry.relative_to(self.source)
        backup = widget.install(self.source, update=True)
        self.assertEqual((self.live / new).read_text(), "0.2.0")
        self.assertEqual((backup / old).read_text(), "0.1.1")
        self.assertFalse((self.live / old).exists())
        self.assertTrue(backup.parent.name.startswith("."))
        self.run.assert_called_once_with("omarchy", "plugin", "validate", str(backup))
        previous = widget.install(backup, update=True)
        self.assertEqual((self.live / old).read_text(), "0.1.1")
        self.assertEqual((previous / new).read_text(), "0.2.0")
        self.assertEqual(self.run.call_count, 2)

    def test_first_install_never_replaces_an_existing_or_late_arriving_directory(self):
        self.run.side_effect = lambda *_: self.live.mkdir()
        with self.assertRaises(FileExistsError):
            widget.install(self.source)
        self.assertEqual(list(self.live.iterdir()), [])
        with self.assertRaises(ValueError):
            widget.install(self.source)
        self.assertEqual(self.run.call_count, 1)

    def test_refuses_wrong_id_unversioned_or_missing_entry_and_symlinks(self):
        path = self.source / "manifest.json"
        data = json.loads(path.read_text())
        for change in (dict(id="another.widget"), dict(version="0.1.1"), dict(kinds=["panel"]),
                       dict(entryPoints=dict(barWidget="Systems.qml")), dict(entryPoints={})):
            path.write_text(json.dumps(data | change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                widget.install(self.source)
        path.write_text(json.dumps(data))
        self.entry.unlink()
        with self.assertRaises(ValueError):
            widget.install(self.source)
        self.entry.symlink_to(path)
        with self.assertRaises(ValueError):
            widget.install(self.source)
        self.run.assert_not_called()
        self.assertFalse(self.live.exists())

    def test_never_updates_unrelated_linked_or_git_managed_plugins(self):
        self.plugins.mkdir(parents=True)
        with self.assertRaises(ValueError):
            widget.install(self.source, update=True)
        for linked in (self.source, self.home / "missing"):
            self.live.symlink_to(linked)
            for update in (False, True):
                with self.assertRaises(ValueError):
                    widget.install(self.source, update=update)
            self.assertEqual(self.live.readlink(), linked)
            self.live.unlink()
        original = package(self.live, "0.1.1")
        git = self.live / ".git"
        git.write_text("gitdir: elsewhere")
        with self.assertRaises(ValueError):
            widget.install(self.source, update=True)
        git.unlink()
        (self.live / "manifest.json").write_text('{"id":"another.widget"}')
        with self.assertRaises(ValueError):
            widget.install(self.source, update=True)
        self.assertEqual(original.read_text(), "0.1.1")
        self.run.assert_not_called()

    def test_same_id_under_another_folder_cannot_redirect_enable(self):
        alternate = self.plugins / "other-folder"
        original = package(alternate, "0.1.1")
        with self.assertRaisesRegex(ValueError, "other-folder"):
            widget.install(self.source)
        self.assertEqual(list(self.plugins.iterdir()), [alternate])
        self.assertEqual(original.read_text(), "0.1.1")
        self.assertEqual(self.run.call_count, 1)

    def test_failed_validation_or_unsupported_exchange_keeps_old_widget(self):
        original = package(self.live, "0.1.1")
        self.run.side_effect = subprocess.CalledProcessError(1, "validate")
        with self.assertRaises(subprocess.CalledProcessError):
            widget.install(self.source, update=True)
        self.run.side_effect = None
        with patch.object(widget, "_publish", side_effect=OSError), self.assertRaises(OSError):
            widget.install(self.source, update=True)
        self.assertEqual(list(self.plugins.iterdir()), [self.live])
        self.assertEqual(original.read_text(), "0.1.1")

    def test_recheck_target_after_validation(self):
        def replace(*_):
            self.live.rename(self.home / "original")
            shutil.copytree(self.source, self.live)
        package(self.live, "0.1.1")
        self.run.side_effect = replace
        with self.assertRaisesRegex(ValueError, "changed"):
            widget.install(self.source, update=True)
        self.assertEqual(list(self.plugins.iterdir()), [self.live])
