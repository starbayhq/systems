"""Measure the desktop window and helper together on Deck's private Sway display.

Use real local counters with disposable app state. Only aggregate readings
leave the temporary directory. Report window and helper CPU time separately
as well as together. The compositor is outside the measurement.
"""

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import benchmark
import desktop
import package
from check_window import private_runtime

# Add a probe only to the disposable window. Wait for the scene to settle
# after each reply before reading both process clocks. Stop changing pages
# during each measurement, and let the normal two-second timer drive it.
PROBE = """
    Connections {
        target: desk.session
        function onReplyProcessed(effect) {
            if (desk.session.failed || desk.session.paused) return
            if (marker.extended && desk.page === "overview") {
                desk.inspect("memory")
                desk.session.trendSpan = 86400
                return
            }
            if (marker.extended && desk.page === "detail") {
                if (!desk.session.trends?.recording) {
                    desk.session.setTrends({recordTrends:true})
                    return
                }
                if (!desk.session.trendData) return
            }
            if (desk.page === "tasks" && !desk.session.tasks) return
            if (marker.extended && desk.page === "tasks" && !desk.session.tasks[desk.session.query.mode]) return
            if (desk.page === "insights" && !desk.session.insights) return
            if (++marker.replies >= 2) marker.restart()
        }
    }
    Timer {
        id: marker
        readonly property bool extended: Quickshell.env("SYSTEMS_BENCH_EXTENDED") === "1"
        property int replies: 0
        interval: 250
        onTriggered: {
            const page = desk.page === "detail" ? "history" : desk.session.query.mode
            console.log("SYSTEMS_COST", extended ? page : desk.page)
            if (replies === 10) advance.start()
        }
    }
    Timer {
        id: advance
        interval: 250
        onTriggered: {
            marker.replies = 0
            if (marker.extended && desk.page === "detail") {
                desk.session.change({mode:"services"})
                desk.go("tasks")
            } else if (marker.extended && desk.session.query.mode === "services")
                desk.session.change({mode:"startup"})
            else if (desk.page === "overview") desk.go("tasks")
            else if (!marker.extended && desk.page === "tasks") desk.go("insights")
            else {
                desk.session.togglePause()
                idle.start()
            }
        }
    }
    Timer {
        id: idle
        interval: 1000
        onTriggered: {
            if (!desk.session.paused || desk.session.waiting) return Qt.quit()
            console.log("SYSTEMS_COST paused")
            if (interval === 1000) {
                interval = 8000
                restart()
            } else done.start()
        }
    }
    Timer { id: done; interval: 250; onTriggered: Qt.quit() }
"""


def clocks(pid, app):
    # Quickshell can start the helper on a different thread. Ignore any
    # auxiliary processes and require exactly one matching direct child.
    children = {int(child) for file in Path(f"/proc/{pid}/task").glob("*/children")
                for child in file.read_text().split()}
    helper, = (child for child in children if os.fsencode(app / "monitor.py") in
               Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0"))
    for process in (pid, helper):
        clock = ctypes.c_int()
        if ctypes.CDLL(None).clock_getcpuclockid(process, ctypes.byref(clock)):
            raise RuntimeError("Process CPU clock unavailable")
        yield clock.value, Path(f"/proc/{process}")


def combined(a, b):
    pss = None if a.pss is None or b.pss is None else a.pss + b.pss
    return benchmark.Sample(a.wall, a.cpu + b.cpu, a.rss + b.rss, pss)


def summary(page, pairs):
    # The same two process clock readings supply the breakdown and total.
    # Rounding the time for each process can change the sum by 0.001 ms.
    idle = page == "paused"
    result = benchmark.summary(page, 8000 if idle else 2000, [combined(*pair) for pair in pairs])
    if idle:
        result["idle_ms"] = result.pop("actual_ms")
        result.pop("cpu_ms_per_refresh")
        result.pop("requested_ms")
        result["refreshes"] = 0
    else:
        for name, samples in zip(("window", "helper"), zip(*pairs)):
            elapsed = samples[-1].cpu - samples[0].cpu
            result[name + "_cpu_ms_per_refresh"] = round(elapsed / 1e6 / result["refreshes"], 3)
    return result


def measure(folder, *, extended=False):
    bundle = folder / desktop.APP
    env = benchmark.environment(folder)
    env["SYSTEMS_BENCH_EXTENDED"] = "1" if extended else "0"
    env.update({k: os.environ[k] for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")})
    env.update(OMARCHY_PATH="/usr/share/omarchy", DBUS_SYSTEM_BUS_ADDRESS="disabled:",
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software")
    package.package(package.SOURCE, bundle)
    data = Path(env["XDG_DATA_HOME"])
    desktop.install(bundle, data)
    entry, = data.rglob("shell.qml")
    contents = entry.read_text().rstrip()
    if not contents.endswith("}"):
        raise RuntimeError("Unexpected window root")
    entry.write_text(contents[:-1] + PROBE + "}\n")
    pair = None
    with subprocess.Popen(["/usr/bin/qs", "--no-color", "-p", entry], env=env, cwd=folder,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:
        try:
            pages = ("history", "services", "startup") if extended else ("overview", "tasks", "insights")
            for page in (*pages, "paused"):
                readings = []
                for line in child.stdout:
                    if re.search("TypeError|ReferenceError|Binding loop|Unable to assign", line):
                        raise RuntimeError("Window diagnostics during measurement")
                    if "SYSTEMS_COST " not in line:
                        continue
                    if line.strip().split()[-1] != page:
                        raise RuntimeError("Unexpected measurement order")
                    if pair is None:
                        pair = list(clocks(child.pid, entry.parent))
                    readings.append(tuple(benchmark.sample(*proc) for proc in pair))
                    if len(readings) == (2 if page == "paused" else 9):
                        break
                else:
                    raise RuntimeError("Incomplete measurement")
                print(json.dumps(summary(page, readings)), flush=True)
            if child.wait(timeout=3):
                raise RuntimeError("Unexpected exit")
        finally:
            if child.poll() is None:
                child.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true", help="Measure History, Services and Startup")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=private_runtime()) as temp:
        measure(Path(temp), extended=args.extended)
