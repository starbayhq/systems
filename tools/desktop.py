"""Install a tested Systems package as a per-user Omarchy desktop application."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


DESKTOP = Path(__file__).resolve().parents[1] / "desktop"
APP = "starbay.systems"


def exec_path(path):
    # The template quotes this entire argument. The desktop parser unescapes
    # string values before interpreting Exec quotes and percent field codes.
    text = str(path)
    if any(ord(char) < 32 for char in text):
        raise ValueError("Desktop paths cannot contain control characters")
    return re.sub(r'(["$`\\])', r'\\\1', text).replace("\\", "\\\\").replace("%", "%%")


def publish(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        temp = Path(scratch) / path.name
        temp.write_bytes(data)
        if path.suffix == ".desktop":
            subprocess.run(["/usr/bin/desktop-file-validate", temp], check=True)
        os.replace(temp, path)


def install(package, data):
    if not data.is_absolute():
        raise ValueError("Use an absolute XDG data path")
    manifest = json.loads((package / "manifest.json").read_bytes())
    entry = manifest["entryPoints"]["barWidget"]
    if manifest["id"] != APP or not re.fullmatch(r"build-[0-9.]+-[0-9a-f]{16}/Systems\.qml", entry):
        raise ValueError("Use the widget produced by tools/package.py")
    source = (package / entry).parent
    code = (DESKTOP / "shell.qml").read_bytes()
    # A new build is assembled beside the old one. Running windows keep
    # their QML files until closed, even if the bar plugin is later removed.
    root = data / "starbay/systems"
    build = root / (source.name + "-" + hashlib.sha256(code).hexdigest()[:12])
    launcher = data / "applications" / (APP + ".desktop")
    icon = data / "icons/hicolor/scalable/apps" / (APP + ".svg")
    if launcher.is_symlink() or (launcher.exists() and "X-Starbay-Systems=true" not in launcher.read_text().splitlines()):
        raise ValueError(f"An unrelated launcher exists at {launcher}")
    mark = (source / "assets/icon.svg").read_bytes()
    if icon.is_symlink() or (icon.exists() and not launcher.exists() and icon.read_bytes() != mark):
        raise ValueError(f"An unrelated icon exists at {icon}")

    root.mkdir(parents=True, exist_ok=True)
    if not build.exists():
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            stage = Path(scratch) / "app"
            shutil.copytree(source, stage)
            shutil.copyfile(package / "LICENSE", stage / "LICENSE")
            (stage / "shell.qml").write_bytes(code)
            for name in ("Ui", "Commons"):
                module = Path("/usr/share/omarchy/shell") / name
                if not module.is_dir():
                    raise ValueError("The installed Omarchy shell modules are required")
                (stage / name).symlink_to(module, target_is_directory=True)
            stage.rename(build)
    template = (DESKTOP / launcher.name).read_text()
    publish(icon, mark)
    publish(launcher, template.replace("@ENTRY@", exec_path(build / "shell.qml")).encode())
    return launcher


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    try:
        print(install(args.package, data))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
