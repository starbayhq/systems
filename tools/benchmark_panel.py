"""Time widget clicks through the first painted title, footer and readings.

../deck/tools/run-limited.sh --capacity --high 320M --max 512M --swap 0
../deck/tools/run-gui.py --high 320M --max 512M --swap 0 --seconds 30 -- /usr/bin/python3 -IBS tools/benchmark_panel.py --check

Cold means first click in a new shell. Warm follows a full unmap. Reopen
right-clicks during the fade. Qt's frame swap excludes compositor presentation.
The default uses the panel test's synthetic counters for repeatability.
Use --live to measure the packaged widget with Linux counters and private
history. Both modes print only frame timings and geometry checks.
Overview can immediately show the current session's existing readings.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import benchmark
from check_ui import stage
from check_window import private_runtime


def run(folder, check, live=False):
    if live:
        from check_stability import stage_widget
        stage_widget(folder)
    else:
        stage(folder)
    shutil.copyfile(ROOT / "tests/PanelFrames.qml", folder / "shell.qml")
    env = benchmark.environment(folder)
    env.update({k: os.environ[k] for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")})
    env.update(OMARCHY_PATH="/usr/share/omarchy", DBUS_SYSTEM_BUS_ADDRESS="disabled:", XDG_SESSION_ID=folder.name,
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", QSG_RENDER_LOOP="basic")
    result = subprocess.run(["/usr/bin/qs", "--no-color", "-p", folder / "shell.qml"], cwd=folder, env=env,
                            timeout=20, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    samples = [json.loads(line.split("PANEL_FRAME ", 1)[1])
               for line in result.stdout.splitlines() if "PANEL_FRAME " in line]
    for sample in samples:
        print(json.dumps(sample))
    if (result.returncode or not samples or "PANEL_FRAMES_DONE" not in result.stdout or
            re.search(r"TypeError|ReferenceError|Binding loop|Unable to assign|PANEL_FRAME_FAIL", result.stdout)):
        raise SystemExit("Panel frame check failed.")
    if check:
        for sample in samples:
            if sample.get("clipped_frames"):
                raise SystemExit(f"Clipped footer on {sample['action']}.")
            if sample["action"] == "warm" and sample["late_resizes"]:
                raise SystemExit("Unexpected resize on warm open.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Require stable geometry without timing thresholds")
    parser.add_argument("--live", action="store_true", help="Use live Linux counters in the packaged widget")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=private_runtime()) as directory:
        run(Path(directory), args.check, args.live)
