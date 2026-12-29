"""Optional live bar and desktop test on Deck's private headless Sway display.

From the project root, check capacity and run the two-cycle smoke test.

../deck/tools/run-limited.sh --capacity --high 768M --max 1G --swap 0
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 50 -- /usr/bin/python3 -IBS tests/check_stability.py

For a sustained run, use --seconds 750 and append --cycles 12 --step-ms 1000.
Add --hold-seconds to keep Tasks open in both views before cycling. Include
that time in the GUI runner's deadline, plus a margin for timer drift.
Each cycle takes 48 steps. PSS, private dirty memory and open file medians
cover successive quarters with a resident helper. Real task rows and adapter
counters stay private.
"""
import argparse
from contextlib import closing, contextmanager
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools"), str(ROOT)]
import benchmark
import check_window
import desktop
import package
from engine.history import _DAYS, _MONTHS, _verify
from engine.trends import Trends

# Keep this host independent of the synthetic panel fixture.
BAR = """
import QtQuick
import Quickshell
import "plugin" as Plugin

ShellRoot {
    QtObject {
        id: host
        property bool sessionLocked: false
        property bool vertical: false
        property int barSize: 32
        property string position: "top"
        property string fontFamily: "monospace"
        property color barForeground: "white"
        property color urgent: "red"
        property bool foregroundAnimationEnabled: false
        property var activePopout: false
        function requestPopout(key) { activePopout = key }
        function releasePopout(key) { activePopout = false }
        function showTooltip(item, text) {}
        function hideTooltip(item) {}
    }
    FloatingWindow {
        visible: true
        implicitWidth: 160
        implicitHeight: host.barSize
        Plugin.Systems { id: widget; bar: host; anchors.centerIn: parent }
    }
    LiveCycle { panel: widget; view: widget.desk }
}
"""


def stage_widget(folder):
    """Package the live widget with its normal imports on a private display."""
    bundle = folder / desktop.APP
    widget = bundle / package.package(ROOT, bundle)
    for name, module in desktop.MODULES.items():
        (folder / name).symlink_to(module, target_is_directory=True)
    (folder / "plugin").symlink_to(widget.parent, target_is_directory=True)
    # The live panel frame probe also uses this host.
    shutil.copyfile(ROOT / "tests/GuiTest.qml", folder / "GuiTest.qml")
    return bundle


def stage(folder, env):
    bundle = stage_widget(folder)
    data = Path(env["XDG_DATA_HOME"])
    subprocess.run([sys.executable, "-IBS", ROOT / "tools/desktop.py", bundle], check=True,
                   env=env, cwd=folder, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    app, = data.rglob("shell.qml")
    shell = app.read_text().rstrip()
    if not shell.endswith("}"):
        raise SystemExit("Unexpected desktop root.")
    app.write_text(shell[:-1] + "    LiveCycle { view: desk }\n}\n")
    bar = folder / "shell.qml"
    bar.write_text(BAR)
    for target in (bar, app):
        shutil.copyfile(ROOT / "tests/LiveCycle.qml", target.with_name("LiveCycle.qml"))
    return bar, app


def helpers(pid):
    # Quickshell can launch a resident process on any thread. Exclude the
    # short-lived --baseline invocation and tolerate exits during a scan.
    found = set()
    for path in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            children = path.read_text().split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        for child in children:
            try:
                if Path(f"/proc/{child}/cmdline").read_bytes().endswith(b"/monitor.py\0--bar\0"):
                    found.add(child)
            except (FileNotFoundError, ProcessLookupError):
                pass
    return found


def quarters(values):
    n = len(values)
    return [round(median(values[n * i // 4:n * (i + 1) // 4])) for i in range(4)]


def usage(pid):
    proc = Path(f"/proc/{pid}")
    # PSS changes as other applications map or release shared libraries.
    # Read the process's own modified pages in the same kernel snapshot.
    memory = {}
    with (proc / "smaps_rollup").open() as stream:
        for line in stream:
            key, _, value = line.partition(":")
            if key in ("Pss", "Private_Dirty"):
                memory[key] = int(value.split()[0])
    return memory["Pss"], memory["Private_Dirty"], len(list((proc / "fd").iterdir()))


class View:
    def __init__(self, name, proc):
        self.name = name
        self.proc = proc
        os.set_blocking(proc.stdout.fileno(), False)
        self.tail = b""
        self.seen = set()
        self.cycles = 0
        self.last = time.monotonic()
        self.released = False
        self.samples = []
        self.holding = False
        self.reading = None

    def poll(self, rounds, measure=True):
        # Consume logs incrementally. Never echo QML diagnostics or task data.
        data = self.tail + (self.proc.stdout.read() or b"")
        lines, _, self.tail = data.rpartition(b"\n")
        if failure := re.search(rb"LIVE_FAIL ([a-z_]+ [0-9]+)", lines):
            raise SystemExit(f"{self.name} failed at {failure[1].decode()}.")
        if re.search(rb"TypeError|ReferenceError|Binding loop|Unable to assign|ERROR|Scene crashed", lines):
            raise SystemExit(f"{self.name} reported QML errors.")
        if self.proc.poll() is not None:
            raise SystemExit(f"{self.name} exited unexpectedly.")
        now = time.monotonic()
        for event in re.findall(rb"LIVE (reader|writer|closed|cycle|holding|held)", lines):
            if event in (b"holding", b"held"):
                self.holding = event == b"holding"
            elif event == b"closed":
                self.last = None
                self.released = False
            elif event == b"cycle":
                self.cycles += 1
                if self.name == "bar":
                    if not self.released:
                        raise SystemExit("Closed bar retained its helper.")
                    self.last = now
            else:
                self.last = now
            self.seen.add(event)
        if self.cycles < rounds and self.last is not None and now - self.last > 7.5:
            raise SystemExit(f"{self.name} stopped receiving fresh readings.")
        self.reading = None
        children = helpers(self.proc.pid)
        if len(children) > 1:
            raise SystemExit(f"{self.name} has duplicate resident helpers.")
        if not children:
            if self.holding:
                raise SystemExit(f"{self.name} lost its helper while Tasks was open.")
            if self.last is None:
                self.released = True
            return False
        if not measure:
            return True
        try:
            self.reading = (*usage(self.proc.pid), *usage(children.pop()))
            self.samples.append(self.reading)
        except (FileNotFoundError, ProcessLookupError):
            pass
        return True

    def report(self):
        if len(self.samples) < 4:
            raise SystemExit(f"Missing {self.name} resource measurements.")
        fields = ("app_pss_kib", "app_dirty_kib", "app_fds", "helper_pss_kib", "helper_dirty_kib", "helper_fds")

        print(self.name, dict(zip(fields, map(quarters, zip(*self.samples)))))


@contextmanager
def launch(name, entry, env):
    with subprocess.Popen(["/usr/bin/qs", "--no-color", "-p", entry], cwd=env["HOME"], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        try:
            yield View(name, proc)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


def checkpoint(path):
    if path.stat().st_mode & 0o077:
        raise SystemExit("Network history is not private.")
    return json.loads(path.read_bytes())


def check_bytes(previous, current, field, gaps):
    if current["started"] != previous["started"] or current["last"] < previous["last"]:
        raise SystemExit("Network history lost its baseline.")
    before, after = previous["links"], current["links"]
    for i in range(2):
        delta = current[field][i] - previous[field][i]
        if delta < 0:
            raise SystemExit("Network history went backwards.")
        # Resets and adapter changes break the endpoint comparison.
        if "total" not in gaps and before.keys() == after.keys():
            if delta != sum(after[k][i] - before[k][i] for k in before):
                raise SystemExit("Network bytes were lost or duplicated.")


def check_calendar(saved):
    """The disposable history begins empty, including its boundary notes."""
    _verify(saved)
    for field, limit in (("days", _DAYS), ("months", _MONTHS)):
        periods = saved[field]
        if len(periods) == limit:
            continue  # Older periods may have left the retention window.
        for i, total in enumerate(saved["total"]):
            assigned = sum(pair[i] for pair in periods.values())
            # A transfer spanning midnight appears in each adjacent
            # period's note, but only once in the running total.
            notes = sum(saved["details"].get(key, {}).get("unassigned", (0, 0))[i] for key in periods)
            if 2 * (total - assigned) != notes:
                raise SystemExit(f"Network {field} do not reconcile with the total.")


def check(folder, cycles, step_ms, hold_seconds=0):
    env = benchmark.environment(folder)
    env.update({k: os.environ[k] for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")})
    env.update(OMARCHY_PATH="/usr/share/omarchy", DBUS_SYSTEM_BUS_ADDRESS="disabled:",
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software",
               XDG_SESSION_ID=folder.name, SYSTEMS_CYCLES=str(cycles), SYSTEMS_STEP_MS=str(step_ms),
               SYSTEMS_HOLD_STEPS=str(math.ceil(hold_seconds * 1000 / step_ms)))
    bar_entry, app_entry = stage(folder, env)
    state = Path(env["XDG_STATE_HOME"]) / "systems"
    state.mkdir(mode=0o700)
    network = state / "network-history.json"
    login = Path(env["XDG_RUNTIME_DIR"]) / f"starbay-systems-traffic-{folder.name}.json"
    resources = state / "trends/history.sqlite3"
    with closing(Trends(resources)) as trends:
        if not trends.sample([], time.monotonic(), time.time(), recording=True)["recording"]:
            raise SystemExit("Failed to enable private resource history.")
    duration = cycles * 48 * step_ms / 1000 + hold_seconds
    deadline = time.monotonic() + duration * 1.25 + 15
    # Bound the test's own overhead and sample list on overnight runs.
    spacing = duration / 8192
    next_sample = 0
    together, held = [], []
    with launch("bar", bar_entry, env) as bar:
        while b"writer" not in bar.seen:
            time.sleep(.1)
            bar.poll(cycles)
            if b"closed" in bar.seen:
                raise SystemExit("Bar did not acquire the history lock.")
        bar.seen.clear()
        saved, first_login = checkpoint(network), checkpoint(login)
        check_calendar(saved)
        start = saved["last"]
        completed = 0
        checkpoints = 1
        next_report = time.monotonic() + 1800
        with launch("desktop", app_entry, env) as app:
            while True:
                time.sleep(.4)
                now = time.monotonic()
                measure = now >= next_sample
                bar_live, app_live = bar.poll(cycles, measure), app.poll(cycles, measure)
                if measure:
                    next_sample = now + spacing
                    if bar.reading and app.reading:
                        pair = tuple(sum(view.reading[i] + view.reading[i + 3] for view in (bar, app))
                                     for i in range(3))
                        together.append(pair)
                        if bar.holding and app.holding:
                            held.append(pair)
                if b"writer" in app.seen and (b"closed" not in bar.seen or b"reader" not in app.seen):
                    raise SystemExit("Desktop took ownership before the bar closed.")
                current = checkpoint(network)
                if current != saved:
                    check_calendar(current)
                    check_bytes(saved, current, "total", current["gaps"])
                    saved = current
                    checkpoints += 1
                observed = min(bar.cycles, app.cycles)
                if now >= next_report or (duration < 3600 and observed > completed and observed % 5 == 0):
                    phase = "Holding Tasks" if bar.holding and app.holding else f"Completed {observed} of {cycles} cycles"
                    print(f"{phase}, {checkpoints} checkpoints."
                          f" Last joint sample (KiB PSS, private dirty KiB, descriptors) "
                          f"{together[-1] if together else None}", flush=True)
                    next_report = now + 1800
                completed = observed
                if completed == cycles and not (bar_live or app_live):
                    break
                if time.monotonic() > deadline:
                    raise SystemExit("Live cycles stalled.")
            if b"writer" not in app.seen or b"reader" not in bar.seen or saved["last"] <= start:
                raise SystemExit("Missing writer handoff or checkpoint.")
    # The login checkpoint is updated in place. Compare it only after both
    # helpers have flushed their final readings and released their locks.
    last_login = checkpoint(login)
    if last_login["last"] <= first_login["last"]:
        raise SystemExit("Login checkpoint did not advance.")
    check_bytes(first_login, last_login, "bytes", saved["gaps"])
    with closing(sqlite3.connect(resources.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise SystemExit("Damaged resource history.")
        rows = db.execute("SELECT meter, mask, n FROM readings").fetchall()
        if (sum(n for meter, _, n in rows if meter == "memory") < cycles
                or any(not 0 < mask < 1 << 60 or mask.bit_count() != n for _, mask, n in rows)):
            raise SystemExit("Missing or duplicated resource readings.")
    for view in (bar, app):
        view.report()
    if hold_seconds and any(b"held" not in view.seen for view in (bar, app)):
        raise SystemExit("Both windows must complete the sustained Tasks run.")
    for label, values in (("both open", together), ("holding Tasks", held)):
        if len(values) >= 4:
            print(label, dict(zip(("pss_kib", "dirty_kib", "fds"), map(quarters, zip(*values)))))
            print(label, "peak PSS (KiB)", max(row[0] for row in values))
    print(f"Passed {cycles} live cycles per view, writer handoff and private history checks."
          f" Reconciled {checkpoints} checkpoints over {len(saved['days'])} calendar day(s).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--step-ms", type=int, default=250)
    parser.add_argument("--hold-seconds", type=int, default=0)
    args = parser.parse_args()
    if args.cycles < 2 or not 250 <= args.step_ms <= 1000:
        parser.error("Use at least two cycles and 250–1000 ms per step.")
    if not 0 <= args.hold_seconds <= 86400:
        parser.error("The initial hold must be between 0 and 86400 seconds.")
    try:
        with tempfile.TemporaryDirectory(dir=check_window.private_runtime()) as private:
            check(Path(private), args.cycles, args.step_ms, args.hold_seconds)
    except (OSError, ValueError, TypeError, LookupError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        raise SystemExit(f"Private stability check failed ({type(error).__name__}).") from None
