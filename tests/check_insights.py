"""Run the live Insights binding checks on Deck's private headless display."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ui import SOURCE
from check_window import private_runtime
from gallery_data import reply


def check():
    with tempfile.TemporaryDirectory(dir=private_runtime()) as work:
        folder = Path(work)
        for name in ("Ui", "Commons"):
            (folder / name).symlink_to(Path("/usr/share/omarchy/shell") / name, target_is_directory=True)
        for name in ("ui", "i18n"):
            shutil.copytree(SOURCE / name, folder / name)
        shutil.copyfile(SOURCE / "tests/InsightsTest.qml", folder / "shell.qml")
        sample = reply({"seq": 1, "insights": True})
        snapshot = dict(sample["insights"], meters=sample["meters"], uptime=sample["uptime"])
        (folder / "danish").write_text("da")
        env = {key: os.environ[key] for key in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
        env.update(HOME=work, TMPDIR=work, PATH="/usr/bin", LANG="C.UTF-8", OMARCHY_PATH="/usr/share/omarchy",
                   QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", DBUS_SYSTEM_BUS_ADDRESS="disabled:",
                   INSIGHTS_SAMPLE=json.dumps(snapshot), INSIGHTS_LANGUAGE=str(folder / "danish"))
        run = subprocess.run(["/usr/bin/qs", "--no-color", "-p", folder], env=env, cwd=work,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=8)
        if (run.returncode or "INSIGHTS_PASS" not in run.stdout
                or re.search(r"TypeError|ReferenceError|Binding loop|Unable to assign|INSIGHTS_FAIL", run.stdout)):
            raise SystemExit(run.stdout[-3000:] or "Missing Insights test output.")
        print("Insights refresh, layout and language checks passed.")


if __name__ == "__main__":
    check()
