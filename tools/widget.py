"""Install or update the packaged Systems widget for the current Omarchy user."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


APP = "starbay.systems"


def _run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, text=True, check=True, timeout=5).stdout


def _check(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Expected a local package directory at {folder}")
    if (folder / ".git").exists() or (folder / ".git").is_symlink():
        raise ValueError(f"Use the original installer for the Git checkout at {folder}")
    path = folder / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular manifest at {path}")
    try:
        manifest = json.loads(path.read_bytes())
        entry = manifest["entryPoints"]["barWidget"]
        match = re.fullmatch(r"build-([0-9]+\.[0-9]+\.[0-9]+)-[0-9a-f]{16}/Systems\.qml", entry)
        if (manifest["id"] == APP and manifest["kinds"] == ["bar-widget"]
                and match and match[1] == manifest["version"]
                and not any(item.is_symlink() for item in folder.rglob("*")) and (folder / entry).is_file()):
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError(f"Expected a packaged Systems widget at {folder}")


def _check_duplicates(plugins):
    # Omarchy indexes by manifest ID, even for a differently named checkout.
    for path in plugins.glob("*/manifest.json"):
        if path.parent.name == APP or path.parent.name.startswith(".") or not path.is_file():
            continue
        try:
            manifest = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict) and manifest.get("id") == APP:
            raise ValueError(f"Systems is already installed at {path.parent}. Use its original installer.")


def _publish(stage, live, update):
    # Linux renameat2 either moves the entire directory or changes nothing.
    # An exchange leaves the previous widget at the staging path for recovery.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if not rename:
        raise OSError("This installation needs Linux renameat2 support")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    at_cwd, no_replace, exchange = -100, 1, 2
    if rename(at_cwd, os.fsencode(stage), at_cwd, os.fsencode(live), exchange if update else no_replace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), live)


def _enable():
    # The shell scans asynchronously, including after an explicit rescan.
    try:
        _run("omarchy-shell", "shell", "rescanPlugins")
        for _ in range(40):
            plugins = json.loads(_run("omarchy", "plugin", "list", "--json"))
            if not isinstance(plugins, list):
                break
            if any(isinstance(item, dict) and item.get("id") == APP for item in plugins):
                _run("omarchy", "plugin", "enable", APP)
                return
            time.sleep(.05)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    raise ValueError("Systems was installed. When the bar is ready, run "
                     "'omarchy-shell shell rescanPlugins', then 'omarchy plugin enable starbay.systems'.")


def install(package, *, update=False):
    """Return the backup path after an update. A first install enables the widget."""
    # Omarchy uses this path even when XDG_CONFIG_HOME is set.
    plugins = Path.home() / ".config/omarchy/plugins"
    live = plugins / APP
    if not plugins.is_absolute() or plugins.is_symlink():
        raise ValueError(f"Expected a local Omarchy plugins directory at {plugins}")
    if update:
        _check(live)
        original = live.stat()
    elif live.exists() or live.is_symlink():
        raise ValueError(f"Left {live} untouched. Use --update for a manual Systems installation.")
    _check(package)
    plugins.mkdir(parents=True, exist_ok=True)
    # The shell ignores hidden folders. Keep staging on the plugin filesystem.
    stage = Path(tempfile.mkdtemp(prefix=".systems-", dir=plugins)) / APP
    try:
        shutil.copytree(package, stage, symlinks=True)
        _check(stage)
        _run("omarchy", "plugin", "validate", str(stage))
        _check_duplicates(plugins)
        if update:
            _check(live)
            if not os.path.samestat(original, live.stat()):
                raise ValueError("The installed widget changed during the update. Try again.")
        _publish(stage, live, update)
    except (OSError, ValueError, subprocess.SubprocessError):
        shutil.rmtree(stage.parent, ignore_errors=True)
        raise
    if update:
        return stage
    stage.parent.rmdir()
    _enable()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--update", action="store_true", help="Replace a manual installation and keep a backup")
    args = parser.parse_args()
    try:
        backup = install(args.package, update=args.update)
        print(f"Systems updated. Previous widget saved at {backup}" if backup else "Systems installed and enabled.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
