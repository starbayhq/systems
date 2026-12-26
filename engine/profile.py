"""Small system profile from public OS, firmware and CPU policy fields."""

import os
from pathlib import Path
import shlex


def _read(path):
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _distribution(etc):
    fields = {}
    for line in _read(etc / "os-release").splitlines():
        key, _, raw = line.partition("=")
        if key not in ("PRETTY_NAME", "NAME", "VERSION", "VERSION_ID"):
            continue
        try:
            fields[key] = " ".join(shlex.split(raw, comments=True))
        except ValueError:
            continue
    name = fields.get("PRETTY_NAME") or fields.get("NAME")
    if not name:
        return ""
    version = fields.get("VERSION_ID") or fields.get("VERSION")
    if version and version not in name and (fields.get("VERSION_ID") or not fields.get("PRETTY_NAME")):
        return f"{name} {version}"
    return name


def _firmware(path):
    value = " ".join(_read(path).split())
    if value.casefold().replace(".", "") in {
        "system product name", "base board product name", "to be filled by oem",
        "default string", "unknown", "not specified", "not applicable", "none", "n/a", "oem",
    }:
        return ""
    return value


def _boot_time(proc):
    """Use the local kernel's wall-clock boot time when it is available."""
    for line in _read(proc / "stat").splitlines():
        if line.startswith("btime "):
            stamp = line[6:].strip()
            if stamp.isascii() and stamp.isdecimal() and len(stamp) <= 12 and int(stamp) > 0:
                return stamp
    return ""


def profile(proc=Path("/proc"), sys=Path("/sys"), etc=Path("/etc")):
    """Return display facts, omitting absent data and personal identifiers."""
    dmi = sys / "class/dmi/id"
    model = _firmware(dmi / "product_name")
    board = _firmware(dmi / "board_name")
    # Desktop firmware may report only the board code as the computer model.
    if model and f"({model})" in board:
        model = ""
    cpu = sys / "devices/system/cpu"
    policies = list((cpu / "cpufreq").glob("policy[0-9]*")) or [cpu / "cpu0/cpufreq"]
    try:
        architecture = os.uname().machine
    except OSError:
        architecture = ""

    def settings(key):
        values = {_read(policy / key) for policy in policies}
        return ", ".join(sorted(values - {""}))

    fields = [
        ("Distribution", _distribution(etc)),
        ("Boot time", _boot_time(proc)),
        ("Kernel", _read(proc / "sys/kernel/osrelease")),
        ("Architecture", architecture),
        ("Model", model) if model else ("Motherboard", board),
        ("BIOS version", _firmware(dmi / "bios_version")),
        ("BIOS date", _firmware(dmi / "bios_date")),
        ("CPU governor", settings("scaling_governor")),
        ("Scaling driver", settings("scaling_driver")),
    ]
    return [[label, value, ""] for label, value in fields if value and value.isprintable()]
