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
import resource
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
            if (marker.processes && desk.page === "overview") {
                desk.session.change({mode:"processes", search:marker.target})
                desk.go("tasks")
                return
            }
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
            if (marker.target) {
                // Select this benchmark's own stable, protected process.
                // Resolve its full identity before restoring the CPU ranking.
                const s = desk.session
                if (s.query.search) {
                    const row = s.tasks.rows.find(item => String(item.pid) === marker.target)
                    if (!row) return Qt.quit()
                    s.change({mode:"processes", selected:row.key, search:""})
                    return
                }
                if (s.tasks.detail?.key !== s.query.selected || !s.tasks.detail.visible
                    || s.tasks.detail.canEnd || String(s.tasks.detail.pid) !== marker.target) return Qt.quit()
            }
            if (marker.extended && desk.page === "tasks" && !desk.session.tasks[desk.session.query.mode]) return
            if (desk.page === "insights" && !desk.session.insights) return
            if (++marker.replies >= 2) marker.restart()
        }
    }
    Timer {
        id: marker
        readonly property bool extended: Quickshell.env("SYSTEMS_BENCH_EXTENDED") === "1"
        readonly property bool processes: Quickshell.env("SYSTEMS_BENCH_PROCESSES") === "1"
        readonly property string target: Quickshell.env("SYSTEMS_BENCH_TARGET") || ""
        property int replies: 0
        interval: 250
        onTriggered: {
            const page = desk.page === "detail" ? "history" : desk.session.query.mode
            console.log("SYSTEMS_COST", extended || processes ? page : desk.page)
            if (processes && replies === 8) done.start()
            else if (replies === 10) advance.start()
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


def measure(folder, *, extended=False, processes=False, fd_limit=None, selected=False):
    bundle = folder / desktop.APP
    env = benchmark.environment(folder)
    env["SYSTEMS_BENCH_EXTENDED"] = "1" if extended else "0"
    env["SYSTEMS_BENCH_PROCESSES"] = "1" if processes else "0"
    env["SYSTEMS_BENCH_TARGET"] = str(os.getpid()) if selected else ""
    env.update({k: os.environ[k] for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")})
    env.update(OMARCHY_PATH="/usr/share/omarchy", DBUS_SYSTEM_BUS_ADDRESS="disabled:",
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software")
    package.package(package.SOURCE, bundle)
    data = Path(env["XDG_DATA_HOME"])
    desktop.install(bundle, data)
    entry, = data.rglob("shell.qml")
    if fd_limit is not None:
        # Apply the limit before the first scan, only in the disposable helper.
        monitor = entry.parent / "monitor.py"
        monitor.write_text("import resource\n"
                           f"resource.setrlimit(resource.RLIMIT_NOFILE, ({fd_limit}, "
                           "resource.getrlimit(resource.RLIMIT_NOFILE)[1]))\n" + monitor.read_text())
    contents = entry.read_text().rstrip()
    if not contents.endswith("}"):
        raise RuntimeError("Unexpected window root")
    entry.write_text(contents[:-1] + PROBE + "}\n")
    pair = None
    with subprocess.Popen(["/usr/bin/qs", "--no-color", "-p", entry], env=env, cwd=folder,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:
        try:
            pages = ("history", "services", "startup") if extended else ("overview", "tasks", "insights")
            sequence = ("processes",) if processes else (*pages, "paused")
            for page in sequence:
                readings = []
                expected = {"paused": 2, "processes": 7}.get(page, 9)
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
                    if len(readings) == expected:
                        break
                else:
                    raise RuntimeError("Incomplete measurement")
                report = summary("selected" if selected else page, readings)
                if processes:
                    helper = pair[1][1]
                    limit = resource.prlimit(int(helper.name), resource.RLIMIT_NOFILE)[0]
                    if fd_limit is not None and limit != fd_limit:
                        raise RuntimeError("Unexpected helper file limit")
                    report.update(fd_limit=limit, handles=len(os.listdir(helper / "fd")),
                                  tasks=sum(pid.isdigit() for pid in os.listdir("/proc")))
                print(json.dumps(report), flush=True)
            if child.wait(timeout=3):
                raise RuntimeError("Unexpected exit")
        finally:
            if child.poll() is None:
                child.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    views = parser.add_mutually_exclusive_group()
    views.add_argument("--extended", action="store_true", help="Measure History, Services and Startup")
    views.add_argument("--processes", action="store_true", help="Measure six intervals on Processes alone")
    views.add_argument("--selected", action="store_true", help="Measure Processes with the benchmark selected")
    parser.add_argument("--fd-limit", type=int, help="Set the helper's soft file limit for --processes or --selected")
    args = parser.parse_args()
    processes = args.processes or args.selected
    if args.fd_limit is not None:
        soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        if not processes:
            parser.error("Use --fd-limit with --processes or --selected.")
        if args.fd_limit < 32 or (soft != resource.RLIM_INFINITY and args.fd_limit > soft):
            parser.error("Choose a file limit from 32 to the current soft limit.")
    with tempfile.TemporaryDirectory(dir=private_runtime()) as temp:
        measure(Path(temp), extended=args.extended, processes=processes, fd_limit=args.fd_limit, selected=args.selected)
