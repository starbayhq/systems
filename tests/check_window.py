"""Exercise the installed desktop entry and window on Deck's private Sway display.

Sway can test duplicate prevention. Refocusing across workspaces is Hyprland-specific.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ui import SOURCE, stage

APP_ID = "starbay.systems"

# Observe the disposable session between frames as well as after replies.
# Simulate quick returns while the first background job stalls. They must
# neither extend its deadline nor start overlapping checks.
PROBE = """
    readonly property bool testRows: model.meters.length > 0 && !!model.tasks?.rows?.length
    onTestRowsChanged: if (model.listing && !testRows) console.log("TASKS_EMPTY")
    Connections {
        target: model
        function onBackgroundChanged() {
            if (model.background) console.log("TASKS_HIDDEN")
        }
        function onReplyProcessed() {
            if (model.listing && model.testRows && model.ready && !model.parked && !model.resumePending)
                console.log("TASKS_READ", model.sentOp, model.tasks.rows[0].cpu == null ? "baseline" : "rate")
        }
    }
    CheckpointTimer {
        id: schedule
        readonly property bool testParked: model.parked && !model.ready
        onTestParkedChanged: if (testParked && running) Qt.callLater(due)
        property bool firstCheck: true
        property Connections observe: Connections {
            target: idleCheck
            function onBusyChanged() { if (!idleCheck.busy) schedule.firstCheck = false }
        }
        property Timer switches: Timer {
            running: schedule.firstCheck && idleCheck.busy
            interval: 200
            repeat: true
            onTriggered: {
                model.background = false
                model.background = true
                schedule.due()
                schedule.due()
            }
        }
"""

# Issue the change and close in the same event so the helper cannot reply
# between them. Exercise both the in-app button and Qt's native close event.
CLOSE_PROBE = """
    function control(name, item = desk) {
        if (!item.visible) return null
        if (item.objectName === name) return item
        for (const child of item.children) {
            const found = control(name, child)
            if (found) return found
        }
        return null
    }
    Shortcut {
        sequence: "Ctrl+N"
        onActivated: {
            desk.inspect("network")
            desk.session.dispatch("tick")
            desk.session.saveHistory(false)
            if (desk.session.historyChange?.ticket !== 0) return
            desk.session.historyChange.recordingRevision = "stale"
            desk.dismiss()
        }
    }
    Shortcut {
        sequence: "Ctrl+H"
        onActivated: {
            desk.inspect("memory")
            desk.session.trendSpan = 3600
            desk.session.setTrends({recordTrends:true})
        }
    }
    Shortcut {
        sequence: "Ctrl+D"
        onActivated: {
            window.control("trend-save")?.activate()
            if (desk.session.trendChange) desk.Window.window.close()
        }
    }
    Connections {
        target: desk.session
        function onReplyProcessed() {
            const s = desk.session
            if (!desk.enabled || !s.ready || s.waiting) return
            if (s.page === "overview" && s.meters.some(m => m.kind === "network" && m.recording && !m.historyReadOnly))
                console.log("NETWORK_READY")
            if (s.notice && window.control("status-notice")?.text === words.t(s.notice))
                console.log("HISTORY_NOTICE", s.notice)
            const save = s.trendSpan && window.control("trend-save")
            if (save?.enabled && save.checked && !save.busy) console.log("HISTORY_READY")
        }
    }
"""


def private_runtime():
    # Only send keys if this service's own Sway owns both test sockets.
    home = Path.home()
    display = os.getenv("WAYLAND_DISPLAY", "")
    ipc = Path(os.getenv("SWAYSOCK", ""))
    if (os.getenv("WLR_BACKENDS") != "headless" or str(home) != os.getenv("XDG_RUNTIME_DIR")
            or not home.parent.name.startswith("deck-gui-") or ipc.parent != home
            or not re.fullmatch(r"wayland-[0-9]+", display)
            or os.getenv("DBUS_SESSION_BUS_ADDRESS") != f"unix:path={home}/bus"):
        raise SystemExit("Use Deck's run-gui.py with a private headless display.")
    for path in (ipc, home / display):
        with socket.socket(socket.AF_UNIX) as peer:
            peer.connect(str(path))
            pid, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if (uid != os.getuid() or ipc.name != f"sway-ipc.{uid}.{pid}.sock"
                    or Path(f"/proc/{pid}/cgroup").read_bytes() != Path("/proc/self/cgroup").read_bytes()):
                raise SystemExit("Refusing a different compositor.")
    return home


def wait_for(condition, message, timeout=4):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if result := condition():
            return result
        time.sleep(.05)
    raise SystemExit(message)


def check(folder, log):
    data = folder / "data"
    env = {k: os.environ[k] for k in ("WAYLAND_DISPLAY", "SWAYSOCK", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(HOME=str(folder), TMPDIR=str(folder), PATH="/usr/bin", LANG="C.UTF-8",
               XDG_CONFIG_HOME=str(folder / "config"), XDG_CACHE_HOME=str(folder / "cache"),
               XDG_STATE_HOME=str(folder / "state"), XDG_DATA_HOME=str(data), XDG_SESSION_ID="test",
               DBUS_SYSTEM_BUS_ADDRESS="disabled:", OMARCHY_PATH="/usr/share/omarchy",
               QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software", GDK_BACKEND="wayland")

    def run(*args, output=log, timeout=5):
        return subprocess.run(args, check=True, timeout=timeout, cwd=folder, env=env, stdout=output, stderr=log).stdout

    def windows():
        def walk(node):
            if node.get("pid"):
                yield node
            for child in node["nodes"] + node["floating_nodes"]:
                yield from walk(child)
        return list(walk(json.loads(run("swaymsg", "-t", "get_tree", "-r", output=subprocess.PIPE))))

    def current(title):
        found = windows()
        if len(found) == 1 and found[0]["app_id"] == APP_ID and found[0]["focused"] and found[0]["name"] == title:
            return found[0]

    def keypress(key):
        # Let Sway focus the newly attached virtual keyboard before the key
        # arrives and process its release before the keyboard disconnects.
        modifiers = [] if key == "Escape" else ["-M", "ctrl"]
        run("wtype", "-s", "120", *modifiers, "-k", key, "-s", "80")

    def check_history_close():
        entry = monitor.with_name("shell.qml")
        entry.write_text(entry.read_text().replace("id: window", "id: window\n" + CLOSE_PROBE))
        events = Path(log.name)
        offset = events.stat().st_size
        run("gtk-launch", APP_ID)
        original = wait_for(lambda: current("Systems"), "Could not open the history test window.")

        def expect(message):
            wait_for(lambda: message in events.read_bytes()[offset:], f"Missing {message!r} after history change.")
            same = current("Systems")
            if not same or (same["id"], same["pid"]) != (original["id"], original["pid"]):
                raise SystemExit("A failed history change closed or replaced the window.")

        expect(b"NETWORK_READY")
        keypress("n")
        expect(b"HISTORY_NOTICE traffic.settingFailed")
        keypress("h")
        expect(b"HISTORY_READY")
        with closing(sqlite3.connect(history.parent / "trends/history.sqlite3")) as db:
            db.execute("BEGIN IMMEDIATE")
            offset = events.stat().st_size
            keypress("d")
            expect(b"HISTORY_NOTICE trends.failed")
            if db.execute("SELECT enabled FROM settings").fetchone() != (1,):
                raise SystemExit("Blocked recording change did not preserve the previous setting.")
            offset = events.stat().st_size
            db.rollback()
            expect(b"HISTORY_READY")
            keypress("d")
            wait_for(lambda: not windows() and not Path(f"/proc/{original['pid']}").exists(),
                     "Successful history change did not finish closing the window.")
            if db.execute("SELECT enabled FROM settings").fetchone() != (0,):
                raise SystemExit("Retry did not stop resource history.")

    def check_exposure(scans):
        private_runtime()
        workspaces = json.loads(run("swaymsg", "-t", "get_workspaces", "-r", output=subprocess.PIPE))
        original = next(item["num"] for item in workspaces if item["focused"])
        events = Path(log.name)
        released = scans.with_name("readers-released")

        def switch(number):
            run("swaymsg", "workspace", "number", str(number))

        def starts(role="--bar"):
            records = scans.with_name("helper-starts").read_text().splitlines()
            return [Path("/proc", pid) for command, pid in map(str.split, records) if command == role]

        def hide():
            offset = events.stat().st_size
            switch(original + 1)
            wait_for(lambda: b"TASKS_HIDDEN" in events.read_bytes()[offset:], "Window did not suspend.")
            wait_for(released.exists, "Hidden Tasks retained its process readers.")
            return scans.read_bytes()

        def resume(before, *, paused=False):
            offset = events.stat().st_size
            if paused:
                keypress("p")
            else:
                switch(original)
            wait_for(lambda: b"TASKS_READ restart baseline" in events.read_bytes()[offset:],
                     "Returning did not promptly reset the live task readings.", timeout=1.5)
            # Advance the synthetic host counter between the two readings.
            idle = time.monotonic_ns() // 10_000_000
            scans.with_name("stat").write_text(f"cpu 10 20 30 {idle}\ncpu0 10 20 30 {idle}\n")
            wait_for(lambda: b"TASKS_READ tick rate" in events.read_bytes()[offset:],
                     "No fresh Tasks rates after the restart.", timeout=1.5)
            if not scans.read_bytes().startswith(before + b"RT") or released.exists():
                raise SystemExit("Tasks scanned while hidden or reused old counters.")

        wait_for(lambda: b"T" in scans.read_bytes(), "Tasks did not warm up.")
        if released.exists():
            raise SystemExit("Live Tasks lost its process readers.")
        first, = starts()
        resume(hide())
        if starts() != [first] or not first.exists():
            raise SystemExit("A short workspace switch replaced the helper.")

        before = hide()
        hidden = time.monotonic()
        time.sleep(2.3)  # Longer than both the shortened idle delay and a regular refresh.
        wait_for(lambda: not first.exists(), "Hidden window retained its primary helper.")
        wait_for(lambda: starts("--baseline"), "Parked session missed its checkpoint.")
        wait_for(lambda: len(starts("--baseline")) >= 2, "Stalled checkpoint blocked the next reading.", timeout=7)
        wait_for(lambda: not any(pid.exists() for pid in starts("--baseline")), "The checkpoint helper did not exit.")
        if len(starts("--baseline")) != 2:
            raise SystemExit("Busy checkpoints did not coalesce into one follow-up.")
        if json.loads(history.read_bytes())["last"] <= hidden:
            raise SystemExit("The parked checkpoint did not advance network history.")
        if starts() != [first] or scans.read_bytes() != before:
            raise SystemExit("Parked Tasks restarted a primary helper or kept scanning.")
        resume(before)
        helpers = starts()
        if len(helpers) != 2:
            raise SystemExit("Returning did not start exactly one replacement helper.")

        keypress("p")
        before = hide()
        # Stay hidden beyond the accelerated retirement interval, then
        # visible beyond one normal refresh. Browse the frozen rows.
        time.sleep(2.3)
        switch(original)
        time.sleep(2.3)
        offset = events.stat().st_size
        keypress("f")
        run("wtype", "atlas")
        wait_for(lambda: b"TASKS_READ view" in events.read_bytes()[offset:], "Could not browse paused Tasks.")
        if scans.read_bytes() != before or not released.exists():
            raise SystemExit("Paused Tasks ran or retained process readers across a workspace switch.")
        resume(before, paused=True)
        if starts() != helpers or not helpers[1].exists():
            raise SystemExit("Manual pause replaced the frozen helper.")
        if b"TASKS_EMPTY" in events.read_bytes():
            raise SystemExit("Tasks briefly cleared its rows or meters.")

    bundle = folder / APP_ID
    for tool in ("package", "desktop"):
        run(sys.executable, "-IBS", SOURCE / "tools" / (tool + ".py"), bundle)
    launcher = data / "applications" / (APP_ID + ".desktop")
    run("desktop-file-validate", launcher)
    icon = data / "icons/hicolor/scalable/apps" / (APP_ID + ".svg")
    if ("Icon=" + APP_ID not in launcher.read_text().splitlines()
            or icon.read_bytes() != (SOURCE / "assets/logo-dark.svg").read_bytes()):
        raise SystemExit("The desktop launcher must use the same artwork as the Systems header.")
    # Replace Linux inputs and instrument only the private test copy.
    stage(folder)
    monitor, = (data / "starbay/systems").rglob("monitor.py")
    if not monitor.resolve().is_relative_to(folder):
        raise SystemExit("Expected an independent install in private test data.")
    engine = monitor.parent / "engine"
    shutil.copyfile(folder / "plugin/engine/__init__.py", engine / "__init__.py")
    shutil.copytree(folder / "plugin/engine/sample", engine / "sample")
    # Record every start, including duplicate processes too short to see
    # in a snapshot of the window's children.
    with (engine / "__init__.py").open("a") as fixture:
        fixture.write("""
import sys
with (data / "helper-starts").open("a") as starts:
    print(sys.argv[1], os.getpid(), file=starts)
if sys.argv[1] == "--baseline" and not (data / "stalled").exists():
    import time
    (data / "stalled").touch()
    time.sleep(30)
""")
    session = monitor.parent / "ui/Session.qml"
    qml, count = re.subn(r"(id: releaseIdle\s*;?\s*interval: )60000\b", r"\g<1>1500", session.read_text())
    if count != 1 or qml.count("CheckpointTimer {") != 1:
        raise SystemExit("Expected one idle release timer and one checkpoint timer.")
    session.write_text(qml.replace("CheckpointTimer {", PROBE))
    scans = engine / "sample/task-scans"
    scans.touch()
    shutil.rmtree(bundle)

    # Use the exact desktop ID and option boundary used by the bar's Open window.
    run("gtk-launch", "--", APP_ID + ".desktop")
    first = wait_for(lambda: current("Systems"), "Launcher did not open the Systems window.")
    history = folder / "state/systems/network-history.json"
    wait_for(history.is_file, "Window did not start sampling.")
    run("gtk-launch", APP_ID)
    time.sleep(.5)
    second = current("Systems")
    if not second or (second["id"], second["pid"]) != (first["id"], first["pid"]):
        raise SystemExit("Second launch changed the active window.")
    run("swaymsg", f'[con_id={first["id"]}] floating enable, resize set 462 540')
    wait_for(lambda: (win := current("Systems")) and win["rect"]["width"] < 500, "Window did not resize.")
    for key, title in (("2", "Tasks · Systems"), ("3", "Insights · Systems"), ("Escape", "Systems")):
        keypress(key)
        wait_for(lambda: current(title), f"Window did not navigate to {title}.")
        if key == "2":
            check_exposure(scans)
    keypress("q")
    wait_for(lambda: not windows() and not Path(f"/proc/{first['pid']}").exists(), "Ctrl+Q did not exit.")
    check_history_close()

    # Give Qt a keyboard seat on this private display. The test injects
    # events into its own window with synthetic readings and process rows.
    private_runtime()
    scenes = (
        ("TaskNavigation.qml", b"NAV", "Task navigation"),
        ("TaskQueries.qml", b"QUERY", "Task sorting or search"),
        ("TaskWindows.qml", b"WINDOWS", "Task window search or activation"),
        ("TaskActivityTest.qml", b"ACTIVITY", "Task activity comparison"),
        ("LiveGraphs.qml", b"GRAPHS", "Overview or live graph interaction"),
        ("GraphNavigation.qml", b"CURSOR", "Graph navigation"),
        ("Investigation.qml", b"INVESTIGATION", "Insights to live tasks navigation"),
    )
    keyboard = subprocess.Popen(["wtype", "-s", str(len(scenes) * 11000)], cwd=folder, env=env, stderr=log)
    try:
        for scene, _, _ in scenes:
            # Some scenes move the synthetic processes into service units.
            # Give each scene a fresh process tree and monitor.
            with tempfile.TemporaryDirectory(dir=folder) as directory:
                stage(Path(directory), scene)
                run("/usr/bin/qs", "--no-color", "-p", directory, timeout=10)
    finally:
        keyboard.terminate()
        keyboard.wait(timeout=2)
    output = Path(log.name).read_bytes()
    for _, marker, description in scenes:
        if marker + b"_PASS" not in output or marker + b"_FAIL" in output:
            raise SystemExit(f"{description} failed.")
    if re.search(rb"TypeError|ReferenceError|Binding loop|Unable to assign|DelegateModel::cancel: index out", output):
        raise SystemExit("Unexpected QML diagnostics.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=private_runtime()) as private:
        root = Path(private)
        log = root / "launch.log"
        try:
            with log.open("wb") as stream:
                check(root, stream)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, SystemExit):
            print(log.read_text(errors="replace")[-3000:], file=sys.stderr)
            raise
        print("Desktop launch, single instance, narrow layout, idle retirement, checkpoint, "
              "resume, pause, navigation, recording failure, retry and exit passed.")
