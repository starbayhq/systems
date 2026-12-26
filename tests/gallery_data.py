"""An invented workstation for the screenshot tool. This does no sampling or control."""

import json
import math
import os
import sys

NOW = 1797864300  # 21 December 2026, 14:45 UTC
UPTIME = 30600
GB = 10**9


def activity():
    rows = []
    start = NOW - 95 * 900
    for i in range(96):
        # Leave a gap overnight and vary the workload through the morning.
        measured = not 31 <= i < 59
        base = 18 if i < 68 else 39
        value = base + 8 * math.sin(i / 5) + 6 * math.cos(i / 2) + 5 * math.sin(3 * i)
        if 12 < i < 20 or 76 < i < 83:
            value += 28
        heat = 39 + value * .46
        n = (1 if i == 95 else 450) if measured else 0
        rows.append(dict(at=start + 900 * i, count=n, tempCount=n, average=value if n else None,
                         peak=value + 14 if n else None, tempAverage=heat if n else None,
                         tempPeak=heat + 6 if n else None))
    return dict(key="cpu", span=86400, step=900, start=start, sampledAt=NOW, buckets=len(rows), rows=rows)


def storage():
    volumes = [dict(path=path, fs=fs, home=root, root=root, readOnly=False, total=size * GB,
                    used=used * GB, available=(size - used) * GB, percent=100 * used / size)
               for path, fs, root, size, used in (("/", "btrfs", True, 1000, 580),
                                                  ("/media/Studio", "ext4", False, 2000, 860))]
    devices = [
        dict(name="nvme0n1", model="Orbit SSD", size=1000 * GB, state="mounted", usb=False, volumes=[0],
             health=dict(temperature=39, protocol="nvme", status="ok", hours=2180, wear=8,
                         mediaErrors=0, unsafeShutdowns=0, updated=NOW - 360)),
        dict(name="sda", model="Studio Archive", size=2000 * GB, state="mounted", usb=False, volumes=[1],
             health=dict(temperature=34, protocol="ata", status="ok", hours=1350, updated=NOW - 300)),
        dict(name="sdb", model="Portable SSD", size=500 * GB, state="unmounted", usb=True, volumes=[],
             actions=[dict(op="mount", name="sdb1", fs="exfat", size=500 * GB, token="a" * 64, volume=None)]),
    ]
    return dict(key="disk", kind="disk", name="", value=14e6, volumes=volumes, devices=devices,
                drives=[dict(name="nvme0n1", read=10e6, write=4e6, busy=8, latency=.63, queue=.08, pending=0)],
                facts=[["Read", 10e6, "B/s"], ["Write", 4e6, "B/s"]])


def meters():
    return [
        dict(key="cpu", kind="cpu", name="AMD Ryzen 7 9700X 8-Core Processor", value=43,
             cores=[25 + i * 17 % 41 for i in range(16)],
             facts=[["Temperature", 58, "°C"], ["Logical CPUs", 16, ""], ["Physical cores", 8, ""],
                    ["Pressure (10s)", 8.7, "%"]]),
        dict(key="memory", kind="memory", name="", value=56.25,
             facts=[["Used", 18 << 30, "B"], ["Available", 14 << 30, "B"], ["Total", 32 << 30, "B"]]),
        dict(key="gpu:0000:01:00.0", kind="gpu", name="NVIDIA GeForce RTX 4070", value=65, displays=1,
             facts=[["Temperature", 63, "°C"], ["VRAM used", 7 << 30, "B"], ["VRAM total", 12 << 30, "B"]]),
        dict(key="gpu:0000:02:00.0", kind="gpu", name="AMD Radeon Graphics", value=1, displays=0, facts=[]),
        storage(),
        dict(key="network", kind="network", name="", value=3.4e6, recording=True,
             session=dict(started=NOW - UPTIME, download=6.1e9, upload=910e6, persisted=True),
             history=dict(started=NOW - 75 * 86400, day="2026-12-21", days=[], months=[], partial=False,
                          today=[7.2e9, 1.2e9], month=[106e9, 24e9], total=[313e9, 88e9]),
             facts=[["Download", 3.3e6, "B/s"], ["Upload", 1e5, "B/s"]]),
    ]


def jobs(query):
    result = dict(rows=[], count=0, offset=0)
    if query["mode"] == "startup":
        items = [("Calendar reminders", "xdg"), ("File sync", "xdg"), ("Notes", "xdg"),
                 ("Screen reader", "xdg"), ("Desktop notifications", "omarchy"), ("Clipboard", "omarchy"),
                 ("PipeWire", "systemd"), ("Printing", "systemd"), ("WirePlumber", "systemd")]
        result["startup"] = dict(entries=[dict(name=n, source=s) for n, s in items], partial=False)
    elif query["mode"] == "services":
        items = [("File sync", "sync"), ("PipeWire", "pipewire"), ("System journal", "systemd-journald"),
                 ("Login manager", "systemd-logind"), ("D-Bus Broker", "dbus-broker"), ("Printing", "cups"),
                 ("Network Manager", "NetworkManager"), ("WirePlumber", "wireplumber")]
        rows = [dict(name=name, unit=unit + ".service", members=i % 3 + 1, partial=False,
                     memory=int(180e6 / i), cpu=3 / i, io=11e5 / i, key=f"{1410 + i}:88")
                for i, (name, unit) in enumerate(items, 1)]
        result["services"] = dict(rows=rows, total=len(rows), partial=False)
    else:
        names = ["Video Editor", "Editor renderer", "Editor audio", "Browser", "File sync", "Music",
                 "Terminal", "Files", "Notes", "Calendar", "Text Editor", "Settings"]
        for i, name in enumerate(names):
            child = i in (1, 2)
            key = "app:studio" if not i else f"{1220 + i}:88"
            result["rows"].append(dict(key=key, pid=1220 + i, name=name, user="pilot", child=child,
                                       group=not child, members=1 if child else 2 + i % 4, background=False,
                                       memory=int(4e9 / (i + 1)), cpu=23.4 / (i + 1), io=6e6 / (i + 1),
                                       workspace=str(1 + i % 3)))
        result["rows"][1]["cpu"] = 14.2
        for field in ("cpu", "memory", "io"):
            result["rows"][2][field] = result["rows"][0][field] - result["rows"][1][field]
        result["count"] = len(result["rows"])
    return result


def reply(request):
    issue = dict(reason="waitCpu", target="cpu", value=8.7, unit="%", name="",
                 task=dict(name="Editor renderer", key="1221:88", value=14.2))
    waiting = request.get("insights") or request.get("detail") in (None, "", "cpu")
    result = dict(seq=request["seq"], at=120 + request["seq"] * .1, uptime=UPTIME, meters=meters(),
                  health=dict(status="attention" if waiting else "clear", issues=[issue] if waiting else [], missing=[]),
                  trends=dict(available=True, recording=True, revision="example", history=activity()))
    if request.get("query"):
        result["jobs"] = jobs(request["query"])
    if request.get("networkApps"):
        rows = [dict(name=n, download=d, upload=u) for n, d, u in (
            ("Browser", 2.3e6, 15e3), ("File sync", 860e3, 80e3), ("Music", 140e3, 5e3))]
        result["networkApps"] = dict(available=True, partial=False, warming=False, flows=5, total=3, rows=rows)
    if request.get("insights"):
        values = {"cpu": [("Editor renderer", 14.2), ("Browser", 5.85), ("File sync", 4.68)],
                  "memory": [("Editor renderer", 2e9), ("Browser", 1e9), ("File sync", 8e8)],
                  "io": [("Editor renderer", 3e6), ("File sync", 1.2e6), ("Music", 1e6)]}
        pids = {"Editor renderer": 1221, "Browser": 1223, "File sync": 1224, "Music": 1225}
        busiest = {field: [dict(name=n, value=v, key=f"{pids[n]}:88", pid=pids[n]) for n, v in rows]
                   for field, rows in values.items()}
        profile = [["Distribution", "Omarchy 4.6", ""], ["Boot time", NOW - UPTIME, ""],
                   ["Model", "Studio Desktop", ""], ["Motherboard", "B650", ""]]
        result["insights"] = dict(count=412, observed=120, partial=False, constraints=[], profile=profile,
                                  busiest=busiest, leaders={k: v[0] for k, v in busiest.items()})
    return result


if __name__ == "__main__":
    if sys.argv[1:] != ["--bar"] or not os.getenv("SYSTEMS_GALLERY"):
        raise SystemExit("Run through tools/screenshots.py")
    for line in sys.stdin:
        print(json.dumps(reply(json.loads(line)), allow_nan=False), flush=True)
