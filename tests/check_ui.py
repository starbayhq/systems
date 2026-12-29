"""Run under Deck's run-gui.py. Use private shell state and synthetic Linux counters."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
OMARCHY = Path("/usr/share/omarchy")

# Only the staged package sees these filesystem redirects. Keep the panel,
# request protocol, polling, sorting, filtering and process parser intact.
FIXTURE = """
import os
from pathlib import Path
from functools import partial
from time import monotonic_ns
from . import history, instruments, workloads, network, profile
from . import drive, drive_health, volumes, app_network, startup
startup.Startup._scan = lambda self: dict(entries=[
    *(dict(name=f"Notes {i:02d}", source="xdg") for i in range(64)),
    dict(name="Audio", source="systemd"), dict(name="Clock", source="omarchy")], partial=True)

def simulated_apps(self, now, windows):
    assert all(set(win) <= {"app", "pid"} for win in windows)
    if self._last is None:
        self._last = now
        return dict(available=True, warming=True, partial=False, rows=[], total=0, flows=0)
    return dict(available=True, warming=False, partial=True, total=2, flows=3,
                rows=[dict(name="Atlas", download=2596000, upload=53500),
                      dict(name="Lark", download=0, upload=87000)])
app_network.AppNetwork.sample = simulated_apps

def simulated_health(self, now, devices, *, refresh=True):
    if not refresh:
        return devices
    status = {
        "nvme0n1":dict(status="ok", temperature=41, protocol="nvme", updated=1798270000,
                       hours=1234, wear=7, mediaErrors=0, unsafeShutdowns=2),
        "sda":dict(status="stale", stale=True, protocol="ata", temperature=53, updated=1798123000),
        "sdb":dict(status="warning", protocol="ata", pending=3, updated=1798270000)}
    return [dict(device, health=status.get(device["name"],dict(status="unavailable"))) for device in devices]
drive_health.DriveHealth.sample = simulated_health

data = Path(__file__).parent / 'sample'
instruments.Instruments = partial(instruments.Instruments, proc=data, sys=data)
network.Network = partial(network.Network, proc=data, sys=data)
history.History = partial(history.History, boot="headless-test")
profile.profile = lambda: [["Kernel", "Test system", ""]]
def disk_space(self, now, **kwargs):
    self.devices = [
        dict(name="nvme0n1", model="System SSD", size=36<<30, usb=False, state="mounted", volumes=[0]),
        dict(name="sda", model="Travel drive", size=64<<30, usb=True, state="mounted", volumes=[1],
             actions=[dict(token="a"*64, name="sda1", fs="exfat", op="unmount", size=64<<30, volume=1)]),
        dict(name="sdb", model="Spare", size=512<<30, usb=False, state="unmounted", volumes=[],
             actions=[dict(token="b"*64, name="sdb2", fs="ext4", op="mount", size=512<<30, volume=None)]),
        dict(name="sdc", model="Archive", size=256<<30, usb=False, state="locked", volumes=[])]
    volumes = [
        dict(path="/", fs="ext4", home=True, root=True, available=8<<30, total=32<<30, used=24<<30, percent=75),
        dict(path="/media/Photos", fs="exfat", home=False, root=False, readOnly=True,
             available=32<<30, total=64<<30, used=32<<30, percent=50)]
    if (data / "test-mounted").exists() and kwargs.get("changed"):
        self.test_mounted = True
    if getattr(self, "test_mounted", False):
        self.devices[2].update(state="mounted", volumes=[2],
            actions=[dict(token="d"*64, name="sdb2", fs="ext4", op="unmount", size=512<<30, volume=2)])
        volumes.append(dict(path="/media/Spare", fs="ext4", home=False, root=False,
                            available=124<<30, total=500<<30, used=376<<30, percent=75.2))
    return volumes
volumes.Volumes.sample = disk_space
# The independent, isolated action process also imports this fixture.
# Replace the entire action entry point. Never contact the host disk service.
def simulated_action(op, token):
    import time
    time.sleep(0.25)
    if (op, token) == ("mount", "b"*64):
        (data / "test-mounted").touch()
        return "storage.mounted"
    if (op, token) == ("unmount", "a"*64):
        return "storage.busy"
    raise AssertionError("Unexpected drive action")
drive.run = simulated_action
workloads._PROC = workloads._CGROUP = data
# The helper sees one local PID namespace. The fixture forbids all signals.
(data / "self").mkdir(exist_ok=True)
(data / "self/status").write_text(f"NSpid:\\t{os.getpid()}\\n")
# Simulate a named desktop window on a headless display during graph tracking.
track = workloads.Workloads.app_leaders
def app_leaders(self, now, windows):
    return track(self, now, [dict(pid=732, app="org.example.Reader")])
workloads.Workloads.app_leaders = app_leaders
# Advance the virtual adapter between readings. This exercises the calendar
# cache while keeping real network traffic out of the test.
read_links = network._links
# Simulate one continuously increasing counter across helper restarts.
def moving_links(lines, sys):
    links = read_links(lines, sys)
    rx, *tail = links["eth0"]
    links["eth0"] = (rx + monotonic_ns() // 100000, *tail)
    return links
network._links = moving_links
# The synthetic tree has no real pidfds. Mark the lifetime of a scan so
# the workspace tests check resource release as well as inactivity.
released = data / "readers-released"
release = workloads.Workloads.release_readers
def release_readers(self):
    release(self)
    if (data / "task-scans").exists():
        released.touch()
workloads.Workloads.release_readers = release_readers
# In the one-row-page test, move the memory leader down a page after
# selection by growing the other process. Neither PID changes.
poll = workloads.Workloads.poll
def moving_processes(self, now, query):
    # TaskWindows keeps the old compositor handle alive for a scan
    # after a synthetic PID changes its start tick.
    for window in query.get("windows", []):
        if window.get("title") == "Restarted" and window["pid"] in (731, 732):
            stat = data / str(window["pid"]) / "stat"
            head, rest = stat.read_text().rsplit(") ", 1)
            fields = rest.split()
            fields[19] = "88"
            stat.write_text(head + ") " + " ".join(fields))
    # The private standalone test watches for scans and fresh rate baselines.
    if (data / "task-scans").exists():
        released.unlink(missing_ok=True)
        with (data / "task-scans").open("ab") as output:
            output.write(b"R" if self._now is None else b"T")
    if query.get("mode") == "services":
        (data / "731/cgroup").write_text("0::/system.slice/backup.service")
        (data / "732/cgroup").write_text("0::/system.slice/pipewire.service")
        path = data / "732/stat"
        path.write_text(path.read_text().replace(") R 1 ", ") R 731 "))
    reply = poll(self, now, query)
    if query.get("limit") == 1 and query.get("selected") == "732:77":
        stat = data / "731/stat"
        stat.write_text(stat.read_text().rsplit(" ", 1)[0] + " 128")
    return reply
workloads.Workloads.poll = moving_processes
def forbidden(*args):
    raise AssertionError('Signals must never be sent in UI tests')
workloads.Workloads.signal = forbidden
"""


def stage_shell(folder, scene):
    for module in ("Ui", "Commons"):
        (folder / module).symlink_to(OMARCHY / "shell" / module, target_is_directory=True)
    shutil.copyfile(SOURCE / "tests/GuiTest.qml", folder / "GuiTest.qml")
    shutil.copyfile(SOURCE / "tests" / scene, folder / "shell.qml")


def stage(folder, scene="PanelTest.qml"):
    stage_shell(folder, scene)
    support = "CloseTest.qml" if scene == "PanelTest.qml" else "WindowTest.qml"
    shutil.copyfile(SOURCE / "tests" / support, folder / support)
    plugin = folder / "plugin"
    plugin.mkdir()
    for source in ("Systems.qml", "monitor.py", "manifest.json"):
        shutil.copyfile(SOURCE / source, plugin / source)
    for source in ("engine", "i18n", "ui", "assets"):
        shutil.copytree(SOURCE / source, plugin / source, ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "engine/__init__.py").write_text(FIXTURE)
    data = plugin / "engine/sample"
    data.mkdir()
    (data / "stat").write_text("cpu 10 20 30 40\ncpu0 10 20 30 40\n")
    (data / "pressure").mkdir()
    (data / "pressure/cpu").write_text("some avg10=6.20 avg60=0.25\n")
    (data / "meminfo").write_text("MemTotal: 2048 kB\nMemAvailable: 512 kB\n"
                                  "SwapTotal: 1024 kB\nSwapFree: 768 kB\n")
    (data / "uptime").write_text("90 70\n")
    (data / "net").mkdir()
    (data / "net/dev").write_text("eth0: 1024 0 0 0 0 0 0 0 512 0 0 0 0 0 0 0\n")
    (data / "block/test/device").mkdir(parents=True)
    (data / "diskstats").write_text("8 1 test 12 0 13 7 6 0 29 25 0 3 14\n")
    (data / "build.slice").mkdir()
    (data / "build.slice/memory.pressure").write_text("some avg10=8.20 avg60=0.25\n")
    (data / "build.slice/memory.current").write_text(str(3500<<20))
    (data / "build.slice/memory.max").write_text(str(4096<<20))
    for pid, name, pages in [(731, "atlas", 32), (732, "<b>lark</b>", 64)]:
        process = data / str(pid)
        process.mkdir()
        fields = ["0"] * 22
        fields[0], fields[1], fields[17], fields[19], fields[21] = "R", "1", "2", "77", str(pages)
        (process / "stat").write_text(f"{pid} ({name}) " + " ".join(fields))
        uid = os.getuid()
        (process / "status").write_text(f"Name: sample\nUid: {uid} {uid} {uid} {uid}\n")
        (process / "smaps_rollup").write_text("Rss: 256 kB\nPss: 155 kB\n")
        (process / "cgroup").write_text("0::/build.slice\n" if pid == 731 else "0::/other.slice\n")


def main():
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if not runtime or os.environ.get("WLR_BACKENDS") != "headless" or os.environ.get("HOME") != runtime:
        raise SystemExit("Use Deck's run-gui.py with a private headless display.")
    with tempfile.TemporaryDirectory(dir=runtime) as temp:
        folder = Path(temp)
        stage(folder)
        apps = folder / "data/applications"
        apps.mkdir(parents=True)
        (apps / "starbay.systems.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Systems\nExec=/usr/bin/true\n")
        state = folder / "state"
        state.mkdir(mode=0o700)
        env = {k: os.environ[k] for k in ("WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")}
        env.update(HOME=temp, XDG_SESSION_ID="simulated", XDG_STATE_HOME=str(state), XDG_DATA_HOME=temp + "/data",
                   XDG_CONFIG_HOME=temp + "/.config", XDG_CACHE_HOME=temp + "/.cache",
                   OMARCHY_PATH=str(OMARCHY), DBUS_SYSTEM_BUS_ADDRESS="disabled:",
                   PATH="/usr/bin", LANG="C.UTF-8", TMPDIR=temp,
                   QT_QPA_PLATFORM="wayland", QT_QUICK_BACKEND="software")
        curve = "--curve" in sys.argv
        if curve:
            shutil.copyfile(SOURCE / "tests/CurveTest.qml", folder / "shell.qml")
            # Mesa's CPU-backed OpenGL path exercises the same curve shaders
            # as the bar without depending on access to the desktop GPU.
            del env["QT_QUICK_BACKEND"]
            env.update(LIBGL_ALWAYS_SOFTWARE="1", LP_NUM_THREADS="2", QSG_RHI_BACKEND="opengl",
                       QT_SCALE_FACTOR_ROUNDING_POLICY="PassThrough")
        for scale in (("1", "1.25", "1.6", "2") if curve else ("1",)):
            env["QT_SCALE_FACTOR"] = scale
            run = subprocess.run(["/usr/bin/qs", "-p", str(folder / "shell.qml")], cwd=folder,
                                 env=env, timeout=25, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace")
            output = re.sub(r"\x1b\[[0-9;]*m", "", run.stdout)
            expected = "CURVE_PASS" if curve else "PANEL_PASS"
            if (run.returncode or expected not in output or
                    re.search(r"TypeError|ReferenceError|Binding loop|Unable to assign|Cannot set activeFocusOnTab|"
                              r"Injection of parameters|PANEL_FAIL", output)):
                raise SystemExit(output[-6000:] or "Shell test exited without output.")
        if curve:
            print("Bar icon and workspace graph gap passed at 100%, 125%, 160% and 200%.")
            return
        checkpoint = state / "systems/network-history.json"
        if not checkpoint.is_file() or checkpoint.stat().st_mode & 0o077:
            raise SystemExit("Missing or non-private network history checkpoint")
        print("Panel smoke test passed.")


if __name__ == "__main__":
    main()
