"""Exercise the installed desktop entry and window on Deck's private Sway display.

Sway can test duplicate prevention. Refocusing across workspaces is Hyprland-specific.
"""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ui import SOURCE, stage

APP_ID = "starbay.systems"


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

    def run(*args, output=log):
        return subprocess.run(args, check=True, timeout=5, cwd=folder, env=env, stdout=output, stderr=log).stdout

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

    def check_exposure(scans):
        private_runtime()
        workspaces = json.loads(run("swaymsg", "-t", "get_workspaces", "-r", output=subprocess.PIPE))
        original = next(item["num"] for item in workspaces if item["focused"])

        def switch(number):
            run("swaymsg", "workspace", "number", str(number))

        wait_for(lambda: b"T" in scans.read_bytes(), "Tasks did not warm up.")
        released = scans.with_name("readers-released")
        if released.exists():
            raise SystemExit("Live Tasks lost its process readers.")
        switch(original + 1)
        # Let the compositor finish its last frame, then wait longer than
        # the normal two-second refresh. Inactive windows remain mapped.
        time.sleep(.8)
        before = scans.read_bytes()
        time.sleep(2.3)
        if scans.read_bytes() != before or not released.exists():
            raise SystemExit("Off-screen Tasks kept scanning or retained process readers.")
        switch(original)
        wait_for(lambda: scans.read_bytes().startswith(before + b"R"),
                 "Returning did not promptly reset the live task readings.", timeout=1.5)

        keypress("p")
        before = scans.read_bytes()
        switch(original + 1)
        time.sleep(.8)
        switch(original)
        time.sleep(2.3)
        if scans.read_bytes() != before or not released.exists():
            raise SystemExit("Paused Tasks ran or retained process readers across a workspace switch.")
        keypress("p")
        wait_for(lambda: scans.read_bytes().startswith(before + b"R"),
                 "Resuming a paused window did not restart Tasks.", timeout=1.5)

    bundle = folder / APP_ID
    for tool in ("package", "desktop"):
        run(sys.executable, "-IBS", SOURCE / "tools" / (tool + ".py"), bundle)
    launcher = data / "applications" / (APP_ID + ".desktop")
    run("desktop-file-validate", launcher)
    icon = data / "icons/hicolor/scalable/apps" / (APP_ID + ".svg")
    if ("Icon=" + APP_ID not in launcher.read_text().splitlines()
            or icon.read_bytes() != (SOURCE / "assets/logo-dark.svg").read_bytes()):
        raise SystemExit("The desktop launcher must use the same artwork as the Systems header.")
    # Replace only the private test copy's Linux inputs. Leave its desktop
    # command, Quickshell entry, window, key handling and sampling loop intact.
    stage(folder)
    monitor, = (data / "starbay/systems").rglob("monitor.py")
    if not monitor.resolve().is_relative_to(folder):
        raise SystemExit("Expected an independent install in private test data.")
    engine = monitor.parent / "engine"
    shutil.copyfile(folder / "plugin/engine/__init__.py", engine / "__init__.py")
    shutil.copytree(folder / "plugin/engine/sample", engine / "sample")
    scans = engine / "sample/task-scans"
    scans.touch()
    shutil.rmtree(bundle)

    # Use the exact desktop ID and option boundary used by the bar's Open window.
    run("gtk-launch", "--", APP_ID + ".desktop")
    first = wait_for(lambda: current("Systems"), "Launcher did not open the Systems window.")
    wait_for((folder / "state/systems/network-history.json").is_file, "Window did not start sampling.")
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

    # Give Qt a keyboard seat on this private display. The test injects
    # events into its own window while rearranging synthetic process rows.
    private_runtime()
    keyboard = subprocess.Popen(["wtype", "-s", "10000"], cwd=folder, env=env, stderr=log)
    try:
        for scene in ("TaskNavigation.qml", "TaskQueries.qml"):
            shutil.copyfile(SOURCE / "tests" / scene, folder / "shell.qml")
            run("/usr/bin/qs", "--no-color", "-p", folder)
    finally:
        keyboard.terminate()
        keyboard.wait(timeout=2)
    output = Path(log.name).read_bytes()
    if b"NAV_PASS" not in output or b"NAV_FAIL" in output:
        raise SystemExit("Task navigation failed.")
    if b"QUERY_PASS" not in output or b"QUERY_FAIL" in output:
        raise SystemExit("Task sorting or search failed.")
    if re.search(rb"TypeError|ReferenceError|Binding loop|Unable to assign", output):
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
        print("Desktop launch, single instance, narrow layout, workspace suspension, pause, navigation and exit passed.")
