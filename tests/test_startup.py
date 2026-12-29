"""Static sign-in listings, using temporary desktop and service fixtures only."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.startup import Startup


class StartupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.user = self.home / ".config"
        self.vendor = self.home / "vendor"
        self.bin = self.home / "bin"
        self.env = dict(HOME=str(self.home), PATH=str(self.bin), XDG_CONFIG_DIRS=str(self.vendor),
                        XDG_CURRENT_DESKTOP="Hyprland:Other", LANG="es_MX.UTF-8")
        self.units = [d / "systemd/user" for d in (self.user, self.vendor)]

    def sample(self):
        return Startup(self.env, self.units).sample(0)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def desktop(self, name, extra="", folder=None):
        return self.write((folder or self.user) / f"autostart/{name}.desktop",
                          f"[Desktop Entry]\nName={name}\nType=Application\nExec=/bin/app --token PRIVATE\n{extra}")

    def link(self, unit, target="default.target.wants", directory=None):
        path = (directory or self.units[0]) / target / unit.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(unit)
        return path

    def service(self, name, description=""):
        return self.write(self.units[1] / f"{name}.service",
                          f"[Unit]\nDescription={description}\n[Service]\nExecStart=/bin/app PRIVATE\n")

    def test_override_precedence_including_hidden_and_unreadable(self):
        for name in ("Disabled", "Changed", "Other", "Broken"):
            self.desktop(name, folder=self.vendor)
        self.write(self.user / "autostart/Disabled.desktop", "[Desktop Entry]\nHidden=true\n")
        self.desktop("Changed", "Name=Personal\n")
        self.desktop("Other", "OnlyShowIn=KDE;\n")
        self.desktop("Broken").write_bytes(b"\xff")
        self.assertEqual(self.sample(), dict(entries=[dict(name="Personal", source="xdg")], partial=True))

    def test_desktop_selection_names_actions_and_disabled_extensions(self):
        self.desktop("App", "OnlyShowIn=GNOME;Other;\nName[es]=Local\nName[es_MX]=Mexicano\n"
                           "[Desktop Action Private]\nName=PRIVATE\nHidden=true\n")
        self.desktop("Menu hidden", "NoDisplay=true\nName[es]=Otro\n")
        self.desktop("B", "NotShowIn=Hyprland;\n")
        self.desktop("C", "OnlyShowIn=hyprland;\n")
        self.desktop("D", "X-GNOME-Autostart-enabled=false\n")
        self.desktop("E", "X-systemd-skip=true\n")
        self.desktop("F", "Type=Link\n")
        self.desktop("G", "Exec=\n")
        self.desktop("H", "NotShowIn=Other;KDE;\n")
        self.assertEqual(self.sample(), dict(entries=[dict(name="Mexicano", source="xdg"),
                                                       dict(name="Otro", source="xdg")], partial=False))
        self.env.pop("XDG_CURRENT_DESKTOP")
        self.assertEqual([r["name"] for r in self.sample()["entries"]], ["B", "H", "Otro"])

    def test_try_exec_checks_only_permissions(self):
        marker = self.home / "executed"
        executable = self.write(self.bin / "example", f"#!/bin/sh\ntouch {marker}\n")
        executable.chmod(0o700)
        spaced = self.write(self.bin / "two words", executable.read_text())
        spaced.chmod(0o700)
        self.write(self.bin / "denied", "")
        for name, value in (("Works", "example"), ("Absolute", spaced), ("Missing", "gone"),
                            ("Relative", "bin/example"), ("Denied", "denied"), ("Directory", self.bin)):
            self.desktop(name, f"TryExec={value}\n")
        self.assertEqual(self.sample(), dict(entries=[dict(name="Absolute", source="xdg"),
                                                       dict(name="Works", source="xdg")], partial=False))
        self.assertFalse(marker.exists())

    def test_xdg_config_home_and_additional_directories(self):
        other = self.home / "other"
        self.env.update(XDG_CONFIG_HOME=str(other), XDG_CONFIG_DIRS=f"{self.vendor}:.:{self.user}")
        self.desktop("Here", "Name=Default", folder=self.user)
        self.desktop("Here", "Name=Second", folder=self.vendor)
        self.desktop("Here", "Name=First", folder=other)
        self.desktop("Later")
        self.assertEqual([r["name"] for r in self.sample()["entries"]], ["First", "Later"])
        self.env.update(XDG_CONFIG_HOME="relative")
        self.assertEqual([r["name"] for r in self.sample()["entries"]], ["Default", "Later"])

    def test_desktop_conditions_are_not_evaluated(self):
        self.desktop("A", "AutostartCondition=if-exists PRIVATE\n")
        self.desktop("B", "X-KDE-autostart-condition=PRIVATE\n")
        self.desktop("C", "X-GNOME-Autostart-Phase=Initialization\n")
        self.assertEqual(self.sample(), dict(entries=[], partial=True))

    def test_masked_desktop_and_incomplete_enumeration_do_not_restore_defaults(self):
        self.desktop("Vendor", folder=self.vendor)
        self.user.mkdir()
        directory = self.user / "autostart"
        directory.mkdir()
        (directory / "Vendor.desktop").symlink_to("/dev/null")
        self.assertEqual(self.sample(), dict(entries=[], partial=False))
        (directory / "Vendor.desktop").unlink()
        directory.rmdir()
        directory.touch()
        self.assertEqual(self.sample(), dict(entries=[], partial=True))

    def test_services_only_explicit_links_into_login_targets(self):
        service = self.service("client", "Calendar")
        self.link(service)
        self.link(service, "basic.target.requires")
        self.link(self.service("notes-sync"), "graphical-session.target.wants")
        self.link(self.service("cloud@PRIVATE", "Cloud %i"), "graphical-session-pre.target.wants")
        self.link(self.service("session", "Wallet"), "xdg-desktop-autostart.target.wants")
        self.link(self.service("unrelated"), "printing.target.wants")
        self.link(self.units[1] / "missing.service")
        self.link(self.write(self.units[1] / "on-demand.socket", "[Socket]"))
        self.write(self.units[0] / "default.target.wants/regular.service", "[Unit]\nDescription=No\n")
        self.service("installed-only")
        self.assertEqual(self.sample(), dict(entries=[dict(name=name, source="systemd")
                                                      for name in ("Calendar", "Cloud", "Notes sync", "Wallet")],
                                              partial=False))

    def test_override_masks_and_duplicate_services(self):
        for name in ("masked", "empty", "replaced"):
            self.link(self.service(name, "Vendor default"), directory=self.units[1])
        self.write(self.units[0] / "replaced.service", "[Unit]\nDescription=User choice\n")
        self.write(self.units[0] / "empty.service", "")
        (self.units[0] / "masked.service").symlink_to("/dev/null")
        self.link(self.units[0] / "replaced.service")
        self.assertEqual(self.sample(), dict(entries=[dict(name="User choice", source="systemd")], partial=False))

    def test_omarchy_static_shortcuts_and_source_order(self):
        self.write(self.user / "hypr/autostart.lua",
                   '-- o.launch_on_start("disabled")\n'
                   'o.launch_on_start("address-book --private PRIVATE") -- Notes\n'
                   "o.exec_on_start('/usr/bin/clock --key=PRIVATE');\n")
        self.desktop("Zed")
        self.link(self.service("calendar"))
        result = self.sample()
        self.assertEqual(result, dict(entries=[dict(name="Zed", source="xdg"),
                                               dict(name="Calendar", source="systemd"),
                                               dict(name="Address book", source="omarchy"),
                                               dict(name="Clock", source="omarchy")], partial=False))
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("/", json.dumps(result))

    def test_never_run_or_report_dynamic_scripts_and_comments(self):
        marker = self.home / "executed"
        for script in ('--[=[\no.launch_on_start("hidden")\n]=]', 'if test then\no.exec_on_start("hidden")\nend',
                       f'os.execute("touch {marker}")', 'o.launch_on_start("sh -c PRIVATE")',
                       'o.exec_on_start("app && other")', 'o.launch_on_start(command)'):
            with self.subTest(script=script):
                self.write(self.user / "hypr/autostart.lua", script)
                self.assertEqual(self.sample(), dict(entries=[], partial=True))
                self.assertFalse(marker.exists())

    def test_known_direct_launches_survive_unsupported_wrappers(self):
        self.write(self.user / "hypr/autostart.lua",
                   'o.launch_on_start("env PRIVATE=SECRET app")\n'
                   'o.launch_on_start("my-service")\n')
        self.assertEqual(self.sample(), dict(entries=[dict(name="My service", source="omarchy")], partial=True))

    def test_reject_controls_paths_markup_and_oversized_or_special_files(self):
        self.desktop("Large", "X" * 65536)
        self.desktop("Bidi", "Name=Hidden\u202ePRIVATE\n")
        self.desktop("Path", "Name=/home/PRIVATE\n")
        self.desktop("Markup", "Name=<b>PRIVATE</b>\n")
        os.mkfifo(self.user / "autostart/Pipe.desktop")
        self.link(self.service("remote-sync", "Mount for /home/PRIVATE"))
        self.assertEqual(self.sample(), dict(entries=[dict(name="Remote sync", source="systemd")], partial=True))

    def test_cache_expires_and_resets_on_clock_rollback(self):
        scanner = Startup(self.env, self.units)
        empty = dict(entries=[], partial=False)
        self.assertEqual(scanner.sample(1), empty)
        app = self.desktop("App")
        self.assertEqual(scanner.sample(60.9), empty)
        self.assertEqual(scanner.sample(61), dict(entries=[dict(name="App", source="xdg")], partial=False))
        app.unlink()
        self.assertEqual(scanner.sample(0), empty)

    def test_search_precedes_display_limit_and_never_rereads_files(self):
        for i in reversed(range(66)):
            self.desktop(f"App {i:02d}")
        script = self.write(self.user / "hypr/autostart.lua", 'o.launch_on_start("clock --secret PRIVATE")')
        self.link(self.service("audio"))
        scanner = Startup(self.env, self.units)
        result = scanner.sample(0)
        self.assertEqual([e["name"] for e in result["entries"]], [f"App {i:02d}" for i in range(64)])
        self.assertEqual(result["total"], 68)
        self.assertFalse(result["partial"])
        script.unlink()
        clock = dict(entries=[dict(name="Clock", source="omarchy")], partial=False)
        self.assertEqual(scanner.view("OMARCHY"), clock)
        self.assertEqual(scanner.view("clock"), clock)
        self.assertEqual(scanner.view("localized label", ["omarchy"]), clock)
        self.assertEqual(scanner.view("service", ["systemd"])["entries"], [dict(name="Audio", source="systemd")])
        self.assertEqual(scanner.view("xdg")["total"], 66)
        self.assertEqual(scanner.view("app 65")["entries"], [dict(name="App 65", source="xdg")])
        self.assertEqual(scanner.view("private"), dict(entries=[], partial=False))
        self.assertEqual(scanner.view(), result)
        scanner.sample(61)
        self.assertFalse(scanner.view("clock")["entries"])


if __name__ == "__main__":
    unittest.main()
