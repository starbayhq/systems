"""Exercise the desktop in nested Hyprland with two virtual outputs.

Requires bubblewrap, a Mesa PCI render node, wlroots-0.20 development files,
pkg-config, cc, gtk-launch and wtype. Run from the project root with Deck alongside it.

../deck/tools/run-limited.sh --capacity --high 768M --max 1G --swap 0
../deck/tools/run-gui.py --high 768M --max 1G --swap 0 --seconds 40 -- /usr/bin/python3 -IBS tests/check_hyprland.py
"""
from contextlib import ExitStack, contextmanager
from itertools import groupby
import json
import os
from pathlib import Path
import re
import resource
import shutil
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ui import SOURCE, stage
from check_window import APP_ID, private_runtime, wait_for


def sandbox():
    # Verify Deck's disposable service before opening any sockets. Its Pixman
    # display cannot host Aquamarine, so we pass no session sockets onward.
    unit = Path("/proc/self/cgroup").read_text().strip().rsplit("/", 1)[-1]
    if not re.fullmatch(r"deck-gui-[a-z0-9_]+\.service", unit) or unit != Path.home().parent.name + ".service":
        raise SystemExit("Use Deck's run-gui.py with a private headless display.")
    private_runtime()

    # Expose just one render-only device and its libdrm metadata. The isolated
    # /dev has no card nodes, physical seats or input devices. No host /run,
    # home, network, service manager or activation environment is available.
    for node in sorted(Path("/dev/dri").glob("renderD*")):
        if node.is_symlink() or not node.is_char_device():
            continue
        dev = node.stat().st_rdev
        if os.major(dev) != 226 or not 128 <= os.minor(dev) < 192:
            continue
        link = Path(f"/sys/dev/char/226:{os.minor(dev)}")
        render = link.resolve(strict=True)
        gpu = render.parent.parent
        driver = (gpu / "driver").resolve()
        if driver.parent == Path("/sys/bus/pci/drivers") and driver.name in ("amdgpu", "i915", "xe"):
            break
    else:
        raise SystemExit("No supported Mesa PCI render node found.")
    mounts = ["--dev-bind", node, node, "--ro-bind", render, render, "--symlink", render, link,
              "--symlink", render, "/sys/class/drm/" + node.name, "--dir", driver,
              "--symlink", driver, gpu / "driver", "--symlink", "/sys/bus/pci", gpu / "subsystem"]
    for name in ("uevent", "vendor", "device", "revision", "subsystem_vendor", "subsystem_device", "class"):
        mounts += ["--ro-bind", gpu / name, gpu / name]
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.execv("/usr/bin/bwrap", [
        "bwrap", "--unshare-all", "--new-session", "--die-with-parent", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
        "--symlink", "usr/bin", "/bin", "--ro-bind", "/etc/fonts", "/etc/fonts",
        "--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache", "--proc", "/proc", "--dev", "/dev",
        "--tmpfs", "/tmp", "--tmpfs", "/run", "--dir", "/work", "--chdir", "/work",
        "--ro-bind", SOURCE, "/src", *mounts, "--setenv", "HOME", "/work", "--setenv", "PATH", "/usr/bin",
        "/usr/bin/python3", "-IBS", "-u", "-c",
        "import sys; sys.path.insert(0, '/src/tests'); import check_hyprland; check_hyprland.run()",
    ])


@contextmanager
def child(command, env, log, *, stdout=None):
    with log.open("wb") as output, subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL, stdout=stdout or output, stderr=output) as proc:
        try:
            yield proc
        except BaseException:
            if proc.poll() != 0:
                print(log.read_text(errors="replace")[-1200:], file=sys.stderr)
            raise
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()


def verify(path, proc):
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(1)
        peer.connect(str(path))
        pid, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if proc.poll() is not None or (pid, uid) != (proc.pid, os.getuid()):
            raise SystemExit(f"Refusing unexpected socket owner for {path.name}.")
    return path


def ready(proc, pattern):
    def find():
        if proc.poll() is not None:
            raise SystemExit(f"{proc.args[0]} exited during startup.")
        return next((verify(p, proc) for p in Path("/work/rt").glob(pattern) if p.is_socket()), None)
    return wait_for(find, f"Missing private socket {pattern}.")


# Observe the staged desktop without driving its rendering or polling timers.
PROBE = """
    Connections {
        target: desk.session
        function onBackgroundChanged() { console.log("HIDDEN", desk.session.background) }
        function onPausedChanged() { console.log("PAUSED", desk.session.paused) }
        function onTasksChanged() {
            const tasks = desk.session.tasks
            if (!tasks?.rows?.length) console.log("EMPTY")
            const name = tasks?.detail?.title || tasks?.rows?.find(row => row.title)?.title
            if (name === "Draft" || name === "Notes")
                console.log(tasks.detail ? "SELECTED" : "LISTED", name)
        }
        function onReplyProcessed() {
            const s = desk.session
            if (s.listing && s.tasks?.rows?.length)
                console.log("READ", s.sentOp, s.tasks.rows[0].cpu == null ? "baseline" : "rate", Date.now())
        }
    }
"""


def exercise(stack, env, hypr, display, ipc):
    def ctl(*args):
        verify(ipc, hypr)
        return subprocess.check_output(["hyprctl", "-i", ipc.parent.name, *args], env=env, text=True,
                                       timeout=3).strip()

    def dispatch(action):
        if ctl("dispatch", "hl.dsp." + action) != "ok":
            raise SystemExit(f"Hyprland refused {action}.")

    def focus(workspace):
        dispatch(f"focus({{workspace={workspace}}})")
        wait_for(lambda: any(m["focused"] and m["activeWorkspace"]["id"] == workspace
                             for m in json.loads(ctl("-j", "monitors"))), "Workspace did not change.")

    def keys(*args):
        verify(display, hypr)
        subprocess.run(["wtype", "-s", "120", *args, "-s", "80"], check=True, env=env, timeout=3)

    def key(k):
        keys("-M", "ctrl", "-k", k)

    if ctl("reload") != "ok" or ctl("configerrors") or ctl("output", "create", "headless", "RIGHT") != "ok":
        raise SystemExit("Private Hyprland setup failed.")

    def outputs():
        return {m["activeWorkspace"]["id"]: m["name"] for m in json.loads(ctl("-j", "monitors"))}

    wait_for(lambda: outputs() == {1: "WAYLAND-1", 2: "RIGHT"}, "Expected two independent outputs.")
    focus(1)
    stage(Path.cwd())
    plugin = Path("plugin")
    for module in ("Ui", "Commons"):
        Path(module).rename(plugin / module)
    entry = plugin / "shell.qml"
    window = (SOURCE / "desktop/shell.qml").read_text().rstrip()
    entry.write_text(window.removesuffix("}") + PROBE + "}\n")
    launcher = Path(env["XDG_DATA_HOME"]) / "applications" / (APP_ID + ".desktop")
    launcher.parent.mkdir(parents=True, exist_ok=True)
    template = (SOURCE / "desktop" / launcher.name).read_text()
    launcher.write_text(template.replace("@ENTRY@", str(entry.absolute())))
    scans = plugin / "engine/sample/task-scans"
    scans.touch()
    released = scans.with_name("readers-released")
    verify(display, hypr)
    stack.enter_context(child(["wtype", "-s", "39000"], env, Path("keyboard.log")))
    log = Path("app.log")
    app = stack.enter_context(child(["qs", "--no-color", "-p", entry.absolute()], env, log))

    def client(workspace, floating):
        return any(w["class"] == APP_ID and w["pid"] == app.pid and w["mapped"]
                   and w["workspace"]["id"] == workspace and w["floating"] == floating
                   for w in json.loads(ctl("-j", "clients")))

    def events():
        return log.read_text(errors="replace")

    def refocus():
        verify(display, hypr)
        verify(ipc, hypr)
        subprocess.run(["gtk-launch", "--", launcher.name], env=env, check=True, timeout=3)
        wait_for(lambda: json.loads(ctl("-j", "activewindow")).get("pid") == app.pid,
                 "Launching Systems did not focus the original window.")

    def resumed(before, start):
        match = wait_for(lambda: re.search(r"READ restart baseline (\d+)", events()[before:]),
                         "No fresh Tasks reply.", timeout=1.5)
        elapsed = int(match[1]) - start
        # Advance the synthetic CPU clock once between the two readings.
        idle = time.monotonic_ns() // 10_000_000
        scans.with_name("stat").write_text(f"cpu 10 20 30 {idle}\ncpu0 10 20 30 {idle}\n")
        wait_for(lambda: "READ tick rate" in events()[before + match.end():],
                 "No rates after the baseline.", timeout=1.5)
        return elapsed

    wait_for(lambda: client(1, False), "Systems did not tile on the first output.")
    key("2")
    # Leave CPU counters static on entry. One fast retry is enough even
    # when the rate is still unavailable on the second reading.
    wait_for(lambda: events().count("READ tick baseline") >= 2, "Tasks did not warm up.", timeout=1.5)
    frames = Path("frames")
    first_frame = len(frames.read_bytes().splitlines()) - 1
    initial = len(events())

    def unfocused(workspace, floating):
        before = scans.read_bytes()
        time.sleep(2.3)
        if (scans.read_bytes() != before + b"T" or not client(workspace, floating)
                or workspace not in outputs() or json.loads(ctl("-j", "activewindow")).get("pid") == app.pid):
            raise SystemExit("Expected a visible, refreshing window without focus.")

    # A second native tile takes keyboard focus without hiding Systems.
    other = Path("other.qml")
    other.write_text('import Quickshell\nFloatingWindow { visible: true; title: "Other tile" }\n')
    with child(["qs", "--no-color", "-p", other.absolute()], env, Path("tile.log")) as tile:
        wait_for(lambda: json.loads(ctl("-j", "activewindow")).get("pid") == tile.pid,
                 "The second tile never received focus.")
        unfocused(1, False)
    wait_for(lambda: json.loads(ctl("-j", "activewindow")).get("pid") == app.pid,
             "Systems did not regain focus.")

    def round_trip(workspace, floating, *, relaunch=False):
        before = len(events())
        focus(3)
        wait_for(lambda: "HIDDEN true" in events()[before:], "Hidden window kept sampling.")
        frozen = scans.read_bytes()
        time.sleep(2.3)
        if scans.read_bytes() != frozen or not released.exists() or not client(workspace, floating):
            raise SystemExit("Hidden window scanned again, retained process readers or unmapped.")
        if relaunch:
            focus(1)
        before = len(events())
        start = time.time_ns() // 1000000
        if relaunch:
            # Use the same desktop ID as the bar's Open window action while
            # the original is out of sight on a different monitor.
            refocus()
        else:
            focus(workspace)
        ms = resumed(before, start)
        if relaunch:
            pids = [w["pid"] for w in json.loads(ctl("-j", "clients")) if w["class"] == APP_ID]
            if pids != [app.pid] or not client(workspace, floating):
                raise SystemExit("Relaunch duplicated or moved the original window.")
            print("The desktop launcher refocused the original window.")
        if not scans.read_bytes().startswith(frozen + b"RT") or released.exists():
            raise SystemExit("Tasks reused pre-switch rate counters.")
        mode = "floating" if floating else "tiled"
        print(f"Workspace {workspace} ({mode}) had 0 hidden scans in 2.3 s "
              f"and a fresh reply in {ms} ms, followed by rates.")

    round_trip(1, False)
    dispatch('window.float({action="on"})')
    wait_for(lambda: client(1, True), "Window did not float.")
    round_trip(1, True)
    focus(2)
    unfocused(1, True)
    # On both workspace trips, the primary display should go blank exactly
    # once and remain populated after returning, including during focus changes.
    counts = list(map(int, frames.read_bytes().splitlines()[first_frame:]))
    if [visible for visible, _ in groupby(n > 128 for n in counts)] != [True, False, True, False, True]:
        raise SystemExit("Unexpected blank or repeated flash on the first output.")
    print(f"Checked {len(counts)} primary frames with no extra blank frames across two round trips.")
    focus(1)
    dispatch('window.move({monitor="RIGHT"})')
    wait_for(lambda: client(2, True), "Window did not move to the second output.")
    round_trip(2, True, relaunch=True)
    focus(1)
    unfocused(2, True)
    focus(2)

    key("p")
    wait_for(lambda: "PAUSED true" in events(), "Manual pause did not engage.")
    frozen = scans.read_bytes()
    before = len(events())
    focus(3)
    wait_for(lambda: "HIDDEN true" in events()[before:], "Paused window did not suspend.")
    focus(2)
    time.sleep(2.3)
    if scans.read_bytes() != frozen or "PAUSED false" in events()[before:] or not client(2, True):
        raise SystemExit("Workspace switch cancelled a manual pause.")
    before = len(events())
    start = time.time_ns() // 1000000
    key("p")
    resumed(before, start)
    trace = events()[initial:]
    if (re.findall(r"HIDDEN (true|false)", trace) != ["true", "false"] * 4
            or trace.count("READ restart") != 4 or "EMPTY" in trace):
        raise SystemExit("Unexpected exposure, restart or empty task list.")

    # Give one synthetic process two native handles. Check the compositor's
    # actual focus after each search, including the second window of a PID.
    documents = Path("documents.qml")
    documents.write_text("""//@ pragma AppId systems.fixture
import Quickshell
ShellRoot {
    FloatingWindow { visible: true; title: "Draft" }
    FloatingWindow { visible: true; title: "Notes" }
}
""")
    with child(["qs", "--no-color", "-p", documents.absolute()], env, Path("documents.log")) as editor:
        def titles():
            return sorted(w["title"] for w in json.loads(ctl("-j", "clients"))
                          if w["pid"] == editor.pid and w["mapped"])

        def focused(title):
            window = json.loads(ctl("-j", "activewindow"))
            return window.get("pid") == editor.pid and window.get("title") == title

        wait_for(lambda: titles() == ["Draft", "Notes"], "Missing document windows.")
        sample = scans.parent
        pending = shutil.copytree(sample / "731", sample / "editor")
        stat = pending / "stat"
        stat.write_text(stat.read_text().replace("731 ", f"{editor.pid} ", 1))
        pending.rename(sample / str(editor.pid))
        refocus()
        wait_for(lambda: "LISTED" in events(), "Tasks missed the document windows.")
        for title in ("Notes", "Draft"):
            before = len(events())
            key("f")
            keys(title.lower(), "-k", "Return")
            wait_for(lambda: f"SELECTED {title}" in events()[before:], "Search selected the wrong document.")
            keys("-k", "Return")
            wait_for(lambda: focused(title), "Enter activated the wrong window.")
            refocus()
        print("Title search and activation passed for both windows of one process.")
    if re.search(r"TypeError|ReferenceError|Binding loop|Unable to assign", events()):
        raise SystemExit("Unexpected QML diagnostic.")
    key("q")
    if app.wait(timeout=3) != 0:
        raise SystemExit("Systems failed to quit.")
    print("Unfocused refresh, second monitor, pause, resume and exit passed.")


def run():
    if SOURCE != Path("/src") or Path.cwd() != Path("/work") or Path.home() != Path("/work"):
        raise SystemExit("Missing private test filesystem.")
    os.umask(0o077)
    Path("rt").mkdir()
    node, = Path("/dev/dri").glob("renderD*")
    env = dict(PATH="/usr/bin", HOME="/work", TMPDIR="/work", LANG="C.UTF-8", XDG_RUNTIME_DIR="/work/rt",
               XDG_CONFIG_HOME="/work/config", XDG_DATA_HOME="/work/data", XDG_CACHE_HOME="/work/cache",
               XDG_STATE_HOME="/work/state", XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="Hyprland",
               DBUS_SYSTEM_BUS_ADDRESS="disabled:", DBUS_SESSION_BUS_ADDRESS="unix:path=/work/rt/bus",
               GSETTINGS_BACKEND="memory", LP_NUM_THREADS="2", OMARCHY_PATH="/usr/share/omarchy",
               QT_QPA_PLATFORM="wayland")
    Path("bus.conf").write_text("""<busconfig><type>session</type><listen>unix:path=/work/rt/bus</listen>
        <policy context="default"><allow send_destination="*"/><allow receive_sender="*"/>
        <allow own="*"/></policy></busconfig>""")
    Path("hyprland.lua").write_text("""
        hl.monitor({output="", mode="1280x720@60", position="auto", scale=1})
        hl.config({
            xwayland = {enabled=false},
            ecosystem = {no_donation_nag=true, no_update_news=true},
            misc = {disable_watchdog_warning=true, disable_autoreload=true, disable_hyprland_logo=true,
                    disable_splash_rendering=true, disable_hyprland_guiutils_check=true}
        })
    """)
    flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "wlroots-0.20", "wayland-server",
                                     "libdrm"], text=True, env=env, timeout=3)
    subprocess.run(["cc", "-O2", "-o", "host", SOURCE / "tests/hyprland_host.c", *flags.split()],
                   env=env, check=True, timeout=8)
    with ExitStack() as stack:
        bus_cmd = ["dbus-daemon", "--nofork", "--config-file", "bus.conf"]
        bus = stack.enter_context(child(bus_cmd, env, Path("bus.log")))
        ready(bus, "bus")
        host_env = dict(env, WLR_RENDERER="gles2", WLR_RENDER_DRM_DEVICE=str(node))
        frames = stack.enter_context(Path("frames").open("wb"))
        host = stack.enter_context(child(["./host"], host_env, Path("host.log"), stdout=frames))
        parent = ready(host, "wayland-parent")
        # No autostart helpers, systemd environment propagation or XWayland.
        hypr_env = dict(env, WAYLAND_DISPLAY=parent.name, PATH="/work/empty", HYPRLAND_NO_SD_VARS="1",
                        HYPRLAND_NO_SD_NOTIFY="1", HYPRLAND_NO_SD_TARGET="1", HYPRLAND_NO_CRASHREPORTER="1",
                        AQ_DRM_DEVICES="/dev/null")
        hypr_cmd = ["/usr/bin/Hyprland", "-c", "/work/hyprland.lua"]
        hypr = stack.enter_context(child(hypr_cmd, hypr_env, Path("hypr.log")))
        ipc = ready(hypr, "hypr/*/.socket.sock")
        verify(ipc.with_name(".socket2.sock"), hypr)
        display = ready(hypr, "wayland-[0-9]*")
        env.update(WAYLAND_DISPLAY=display.name, HYPRLAND_INSTANCE_SIGNATURE=ipc.parent.name)
        exercise(stack, env, hypr, display, ipc)
        if host.poll() is not None or hypr.poll() is not None:
            raise SystemExit("Compositor exited early.")


if __name__ == "__main__":
    sandbox()
