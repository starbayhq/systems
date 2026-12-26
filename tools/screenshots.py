"""Capture Systems with invented readings on Deck's isolated headless desktop."""

import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from check_window import private_runtime

PAGES = ("overview", "history", "storage", "network", "apps", "services", "startup", "insights")


def capture(output, *, light=False, compact=False):
    home = private_runtime()
    width, height = (462, 424) if compact else (1104, 680)
    if not output.is_absolute() or output.exists():
        raise SystemExit("Choose a new absolute directory for screenshots.")
    with tempfile.TemporaryDirectory(dir=home) as work:
        folder = Path(work)
        for name in ("Ui", "Commons"):
            (folder / name).symlink_to(Path("/usr/share/omarchy/shell") / name, target_is_directory=True)
        # Deliberately omit monitor.py and every Linux sampler from this tree.
        # The real UI can only read the demo stream, even if a signal misfires.
        for name in ("ui", "i18n", "assets"):
            shutil.copytree(ROOT / name, folder / name)
        shutil.copyfile(ROOT / "tests/gallery_data.py", folder / "monitor.py")
        shutil.copyfile(ROOT / "tests/Gallery.qml", folder / "shell.qml")
        theme = folder / ".local/state/omarchy/current/theme"
        theme.mkdir(parents=True)
        ink, background, accent = (("#30363a", "#fcfaf3", "#9e4428") if light else
                                   ("#e2dac1", "#1e282b", "#ffab73"))
        (theme / "colors.toml").write_text(
            f'foreground = "{ink}"\nbackground = "{background}"\naccent = "{accent}"\n')
        env = {key: os.environ[key] for key in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
        env.update(HOME=work, PATH="/usr/bin", LANG="C.UTF-8", TZ="UTC", TMPDIR=work,
                   OMARCHY_PATH="/usr/share/omarchy", QT_QPA_PLATFORM="wayland",
                   DBUS_SYSTEM_BUS_ADDRESS="disabled:", LIBGL_ALWAYS_SOFTWARE="1",
                   LP_NUM_THREADS="2", QSG_RHI_BACKEND="opengl", SYSTEMS_GALLERY=work,
                   EXAMPLE_WIDTH=str(width), EXAMPLE_HEIGHT=str(height))
        entry = folder / "shell.qml"
        run = subprocess.run(["/usr/bin/qs", "--no-color", "-p", entry], env=env, cwd=folder,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=20)
        if (run.returncode or "GALLERY_PASS" not in run.stdout
                or re.search(r"TypeError|ReferenceError|Binding loop|Unable to assign|Injection of parameters", run.stdout)):
            raise SystemExit(run.stdout[-3200:] or "No capture response")
        for page in PAGES:
            image = folder / f"{page}.png"
            with image.open("rb") as f:
                header = f.read(24)
            if header[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", header[-8:]) != (width, height):
                raise SystemExit(f"Unexpected capture size for {page}")
        output.mkdir(mode=0o700, parents=True)
        for page in PAGES:
            shutil.copyfile(folder / f"{page}.png", output / f"{page}.png")
        print(f"Captured {len(PAGES)} views at {width} × {height}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--light", action="store_true")
    parser.add_argument("--compact", action="store_true")
    options = parser.parse_args()
    capture(options.output, light=options.light, compact=options.compact)
