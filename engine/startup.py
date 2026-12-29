"""Read configured login items. No shell, service manager calls or command lines in the result."""

import os
from pathlib import Path
import re
import stat

_LIMIT = 64
_BYTES = 65536
_TARGETS = ("default", "basic", "graphical-session", "graphical-session-pre", "xdg-desktop-autostart")
_LAUNCH = re.compile(r"""o\.(?:launch|exec)_on_start\s*\(\s*(["'])([^"'\\]+)\1\s*\)\s*(?:;\s*)?(?:--.*)?""")


def _paths(value):
    return list(dict.fromkeys(Path(s) for s in value.split(":") if s.startswith("/")))


def _read(path):
    # Even a FIFO with a plausible filename must not stall the monitor.
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > _BYTES:
        raise ValueError
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError
        data = os.read(fd, _BYTES + 1)
        if len(data) > _BYTES or b"\0" in data:
            raise ValueError
        return data.decode("utf-8")
    finally:
        os.close(fd)


def _section(text, section):
    fields = {}
    active = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            active = line == section
        elif active and line and line[0] not in "#;":
            key, equal, value = line.partition("=")
            if equal:
                fields[key.strip()] = value.strip()
    return fields


def _label(value):
    value = value.replace(r"\s", " ").strip()
    if (not value or len(value) > 100 or not value.isprintable()
            or re.search(r"[/\\<>]|(?:^|\s)--", value)):
        raise ValueError
    return value


def _friendly(stem):
    name = re.sub(r"[-_]+", " ", stem).strip()
    return _label(name[:1].upper() + name[1:])


def _units(config, home, env):
    data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    bases = [*config, Path("/etc")]
    runtime = Path(env.get("XDG_RUNTIME_DIR", ""))
    if runtime.is_absolute():
        bases.append(runtime)
    bases.extend((Path("/run"), data if data.is_absolute() else home / ".local/share"))
    bases.extend(_paths(env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"))
    bases.extend((Path("/usr/local/lib"), Path("/usr/lib")))
    return tuple(dict.fromkeys(base / "systemd/user" for base in bases))


class Startup:
    """Static startup declarations, cached for one minute while Startup is open."""

    def __init__(self, env=None, unit_dirs=None):
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home())
        config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
        self._config = [config if config.is_absolute() else home / ".config"]
        config_dirs = _paths(env.get("XDG_CONFIG_DIRS") or "/etc/xdg")
        self._config.extend(config_dirs[:32])
        units = _units(self._config, home, env) if unit_dirs is None else tuple(map(Path, unit_dirs))
        self._units = units[:64]
        self._clipped = len(config_dirs) > 32 or len(units) > 64
        self._desktops = set(filter(None, env.get("XDG_CURRENT_DESKTOP", "").split(":")))
        self._path = _paths(env.get("PATH", os.defpath))
        language = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG", "")
        self._locale = language.split(".")[0]
        self._cached = None

    def _files(self, directories, suffix):
        # Apply precedence before parsing, even for hidden or broken overrides.
        # Stop on incomplete enumeration rather than reintroducing masked files.
        seen = set()
        budget = 256
        for directory in directories:
            try:
                with os.scandir(directory) as files:
                    for entry in files:
                        if budget <= 0:
                            self._partial = True
                            return
                        budget -= 1
                        if entry.name.endswith(suffix) and entry.name not in seen:
                            seen.add(entry.name)
                            yield Path(entry.path)
            except FileNotFoundError:
                continue
            except OSError:
                self._partial = True
                return

    def _executable(self, value):
        path = Path(value.replace(r"\s", " "))
        if not path.is_absolute() and "/" in value:
            return False
        candidates = [path] if path.is_absolute() else (d / path for d in self._path[:64])
        if any(p.is_file() and os.access(p, os.X_OK) for p in candidates):
            return True
        if not path.is_absolute() and len(self._path) > 64:
            self._partial = True
        return False

    def _desktop(self, path):
        if path.is_symlink() and path.resolve() == Path("/dev/null"):
            return
        data = _section(_read(path), "[Desktop Entry]")
        if (data.get("Hidden", "").lower() == "true" or data.get("X-systemd-skip", "").lower() == "true"
                or data.get("X-GNOME-Autostart-enabled", "").lower() == "false"
                or data.get("Type") != "Application" or not data.get("Exec")):
            return
        if "OnlyShowIn" in data and not self._desktops.intersection(data["OnlyShowIn"].split(";")):
            return
        if self._desktops.intersection(data.get("NotShowIn", "").split(";")):
            return
        if "TryExec" in data and not self._executable(data["TryExec"]):
            return
        if any(data.get(k) for k in ("AutostartCondition", "X-KDE-autostart-condition", "X-GNOME-Autostart-Phase")):
            raise ValueError  # A desktop-specific condition would need evaluation.
        localized = data.get(f"Name[{self._locale}]") or data.get(f"Name[{self._locale.split('_')[0]}]")
        return _label(localized or data.get("Name", ""))

    def _service(self, link):
        # Only explicit dependencies of login targets. A timer, socket or
        # arbitrary installed unit isn't evidence of starting at sign-in.
        if not link.is_symlink() or not link.is_file():
            return
        name = link.name
        if not re.fullmatch(r"[\w.:-]+(?:@[^/]+)?\.service", name):
            raise ValueError
        definition = link
        for directory in self._units:
            candidate = directory / name
            if candidate.is_symlink() or candidate.exists():
                definition = candidate
                break
        # /dev/null and empty unit files mask vendor services.
        if definition.is_symlink() and definition.resolve() == Path("/dev/null"):
            return
        text = _read(definition)
        if not text:
            return
        description = _section(text, "[Unit]").get("Description", "")
        if description and "%" not in description:
            try:
                return _label(description)
            except ValueError:
                pass
        # Instance IDs may contain a personal path, address or account name.
        return _friendly(link.stem.partition("@")[0])

    def _omarchy(self):
        try:
            text = _read(self._config[0] / "hypr/autostart.lua")
        except FileNotFoundError:
            return []
        # Only the simple, top-level form from Omarchy's user template.
        # Do not guess what runs inside Lua functions, strings or conditions.
        names = []
        for line in text.splitlines():
            line = line.strip()
            if re.search(r"--\[=*\[", line):
                raise ValueError
            if not line or line.startswith("--"):
                continue
            literal = _LAUNCH.fullmatch(line)
            if not literal:
                raise ValueError
            if len(names) >= _LIMIT:
                self._partial = True
                break
            command = literal[2].strip().partition(" ")[0]
            if re.search(r"[$|&;<>]", literal[2]) or not re.fullmatch(r"(?:/(?:[\w.+-]+/)*)?[\w.+-]+", command):
                self._partial = True
                continue
            executable = Path(command).name
            if executable in {"env", "bash", "sh", "zsh", "fish", "uwsm", "flatpak", "systemctl"}:
                self._partial = True
                continue
            names.append(_friendly(executable))
        return names

    def _scan(self):
        self._partial = self._clipped
        entries = []
        desktop = (d / "autostart" for d in self._config)
        units = (d / f"{target}.target.{kind}" for d in self._units
                 for target in _TARGETS for kind in ("wants", "requires"))
        for source, paths, read in (("xdg", self._files(desktop, ".desktop"), self._desktop),
                                    ("systemd", self._files(units, ".service"), self._service)):
            for path in paths:
                try:
                    name = read(path)
                    if name:
                        entries.append(dict(name=name, source=source))
                except (OSError, ValueError, RuntimeError):
                    self._partial = True
        try:
            entries.extend(dict(name=name, source="omarchy") for name in self._omarchy())
        except (OSError, ValueError):
            self._partial = True
        order = ("xdg", "systemd", "omarchy")
        entries.sort(key=lambda item: (order.index(item["source"]), item["name"].casefold(), item["name"]))
        return dict(entries=entries, partial=self._partial)

    def sample(self, now):
        if self._cached is None or not 0 <= now - self._at < 60:
            self._cached = self._scan()
            self._at = now
        return self.view()

    def view(self, search="", sources=None):
        # Search the bounded inventory before clipping the reply. The UI
        # also supplies source IDs whose translated labels matched.
        entries = self._cached["entries"]
        if search:
            term = search.casefold()
            sources = sources if isinstance(sources, list) else []
            entries = [item for item in entries if item["source"] in sources
                       or term in item["source"] or term in item["name"].casefold()]
        elif len(entries) <= _LIMIT:
            return self._cached
        report = dict(entries=entries[:_LIMIT], partial=self._cached["partial"])
        if len(entries) > _LIMIT:
            report["total"] = len(entries)
        return report
