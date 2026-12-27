"""Install a tested Systems package as a per-user Omarchy desktop application."""
import argparse
from contextlib import contextmanager, ExitStack
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time


DESKTOP = Path(__file__).resolve().parents[1] / "desktop"
APP = "starbay.systems"
MODULES = {name: Path("/usr/share/omarchy/shell") / name for name in ("Ui", "Commons")}
PROC = Path("/proc")
WIDGET = r"build-([0-9]+\.[0-9]+\.[0-9]+)-([0-9a-f]{16})"
BUILD = WIDGET + r"-([0-9a-f]{16}|[0-9a-f]{12})"

# Only the old 12-character suffix covered shell.qml alone. Verifying those
# builds also needs the exact, pre-packaging manifest bytes, which were never
# installed. Keep this historical layout frozen when the manifest changes.
LEGACY_MANIFEST = b'''{
  "schemaVersion": 1,
  "id": "starbay.systems",
  "name": "Systems for Deck",
  "version": "@VERSION@",
  "author": "Starbay",
  "license": "MIT",
  "description": "Check free space, network traffic, hardware activity and what is slowing down your work.",
  "kinds": ["bar-widget"],
  "entryPoints": { "barWidget": "Systems.qml" },
  "barWidget": {
    "displayName": "Systems",
    "description": "Live resource usage and running tasks",
    "category": "Tools",
    "allowMultiple": false,
    "defaultSection": "right"
  }
}
'''


def exec_path(path):
    # The template quotes this entire argument. The desktop parser unescapes
    # string values before interpreting Exec quotes and percent field codes.
    text = str(path)
    if any(ord(char) < 32 for char in text):
        raise ValueError("Desktop paths cannot contain control characters")
    return re.sub(r'(["$`\\])', r'\\\1', text).replace("\\", "\\\\").replace("%", "%%")


def _move(source, destination):
    # Linux RENAME_NOREPLACE also protects empty folders and dangling links.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if not rename:
        raise OSError("This installation needs Linux renameat2 support")
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    if rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


@contextmanager
def _locked(root):
    if root.resolve() != root:
        raise ValueError("Expected a local Systems directory without symbolic links")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or not os.path.samestat(info, root.lstat()):
            raise ValueError("The Systems directory changed or belongs to another user")
        yield
    finally:
        os.close(fd)


def _walk(path, parent=None, prefix=Path()):
    """Yield children before parents, without traversing links or empty directories."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        names = os.listdir(fd)
        if not names or len(names) > 1024 or len(prefix.parts) > 8:
            raise ValueError("Unexpected desktop directory")
        for name in names:
            relative = prefix / name
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                yield from _walk(name, fd, relative)
            yield fd, relative, info
    finally:
        os.close(fd)


def _identity(info):
    # Removing children changes directory timestamps.
    return (info.st_dev, info.st_ino, info.st_mode, None if stat.S_ISDIR(info.st_mode) else info.st_ctime_ns)


def _inventory(build):
    root = build.lstat()
    if not stat.S_ISDIR(root.st_mode) or root.st_uid != os.getuid():
        raise ValueError("Expected a local desktop build")
    files, entries = {}, {Path(): _identity(root)}
    for fd, path, info in _walk(build):
        if info.st_dev != root.st_dev or info.st_uid != root.st_uid:
            raise ValueError("Unexpected owner or filesystem")
        entries[path] = _identity(info)
        if path.as_posix() in MODULES:
            if not stat.S_ISLNK(info.st_mode) or os.readlink(path.name, dir_fd=fd) != str(MODULES[path.name]):
                raise ValueError("Unexpected Omarchy module")
        elif stat.S_ISDIR(info.st_mode):
            continue
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 ** 2:
            raise ValueError("Unexpected desktop file")
        else:
            handle = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(handle, "rb") as stream:
                if _identity(os.fstat(handle)) != entries[path]:
                    raise ValueError("Desktop file changed while opening")
                files[path] = hashlib.file_digest(stream, "sha256").digest()
    if not all(Path(name) in entries for name in MODULES):
        raise ValueError("Missing Omarchy modules")
    return files, entries


def _fingerprint(files, widget=""):
    # Cover the complete installed payload and its widget identity. A future
    # change to manifest formatting must not disable rollback of today's app.
    digest = hashlib.sha256(widget.encode())
    for path in sorted(files):
        digest.update(path.as_posix().encode() + b"\0" + files[path])
    return digest.hexdigest()[:16]


def _verified(build):
    """Return an inventory only for an intact package and its exact desktop entry."""
    match = re.fullmatch(BUILD, build.name)
    if not match:
        return None
    try:
        files, entries = _inventory(build)
        # The first two desktop builds kept their version in Systems.qml.
        product = "ui/Desk.qml" if match[1] in ("0.0.11", "0.0.12") else "ui/Product.js"
        required = {"LICENSE", "Systems.qml", "monitor.py", "assets/icon.svg", "shell.qml", product}
        if not all(Path(name) in files for name in required):
            return None
        # package.py never stages dotfiles, caches, executable files or extra
        # top-level files. Reject them even if a folder has a plausible ID.
        runtime = {"engine": {".py"}, "ui": {".qml", ".js"}, "assets": {".svg"}, "i18n": {".json"}}
        for path in files:
            if (path.as_posix() not in required and path.suffix not in runtime.get(path.parts[0], ())
                    or any(part.startswith(".") or part == "__pycache__" for part in path.parts)):
                return None
        for _, _, mode, _ in entries.values():
            if stat.S_ISREG(mode) and mode & 0o711 != 0o600:
                return None
            if stat.S_ISDIR(mode) and mode & 0o700 != 0o700:
                return None
        if len(match[3]) == 16:
            return entries if _fingerprint(files, build.name.rsplit("-", 1)[0]) == match[3] else None
        if files.pop(Path("shell.qml")).hex()[:12] != match[3]:
            return None
        manifest = LEGACY_MANIFEST.replace(b"@VERSION@", match[1].encode())
        files[Path("manifest.json")] = hashlib.sha256(manifest).digest()
        if _fingerprint(files) == match[2]:
            return entries
    except (OSError, ValueError, KeyError):
        pass
    return None


def _launcher_text(build, previous):
    template = (DESKTOP / (APP + ".desktop")).read_text()
    text = template.replace("@ENTRY@", exec_path(build / "shell.qml"))
    if previous:
        text += f"X-Starbay-Previous={previous.name}\n"
    return text.encode()


def _launcher(launcher, root):
    # Publish both pointers in one atomic replacement. Never guess from mtimes,
    # which also change when a build is copied or edited.
    if not launcher.is_symlink() and not launcher.exists():
        return None, None
    if not launcher.is_symlink() and launcher.is_file():
        text = launcher.read_bytes()
        current = re.search(rb"/(" + BUILD.encode() + rb')/shell\.qml"', text)
        old = re.search(rb"^X-Starbay-Previous=(" + BUILD.encode() + rb")$", text, re.MULTILINE)
        if current:
            build = root / current[1].decode()
            previous = root / old[1].decode() if old else None
            if build != previous and text == _launcher_text(build, previous):
                return build, previous
    raise ValueError(f"An unrelated or modified launcher exists at {launcher}")


def _command(process):
    # The command line can briefly disappear during exec or exit. Give the
    # kernel one chance to settle, then refuse cleanup if still uncertain.
    for attempt in range(2):
        if attempt:
            time.sleep(.01)
        command = (process / "cmdline").read_bytes()
        if command:
            return os.fsdecode(command)
        if re.search(rb"^State:\s+[ZX]", (process / "status").read_bytes(), re.MULTILINE):
            return None
    raise ValueError("Incomplete process information")


def _active(root, launcher):
    """Collect build names only. Never log command lines or launcher contents."""
    active = set()

    def note(text):
        active.update(match[0] for match in re.finditer(BUILD, text))

    def failed(error):
        raise error

    for path in root.iterdir():
        if path.is_symlink():
            note(str(path.readlink()))
            note(str(path.resolve()))
    for directory, folders, files in os.walk(launcher.parent, onerror=failed):
        if any((Path(directory) / folder).is_symlink() for folder in folders):
            raise ValueError("Cannot check launchers inside a linked directory")
        for name in files:
            if name.endswith(".desktop"):
                path = Path(directory) / name
                if path.is_symlink():
                    note(str(path.resolve()))
                try:
                    info = path.stat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    if info.st_size > 1024 ** 2:
                        raise ValueError("Cannot check an oversized launcher")
                    note(os.fsdecode(path.read_bytes()))
    # The helper can be paused or absent while a Quickshell window still uses
    # the QML. Check the launcher's -p argument too, including relative paths.
    if not (PROC / str(os.getpid())).is_dir():
        raise ValueError("Process information is unavailable")
    for process in PROC.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid != os.getuid():
                continue
            command = _command(process)
            if not command:
                continue
            note(command)
            args = command.rstrip("\0").split("\0")
            shell = Path(args[0]).name in ("qs", "quickshell")
            for index, arg in enumerate(args):
                if shell and arg.startswith("--path="):
                    arg = arg[7:]
                elif not (shell and index and args[index - 1] in ("-p", "--path")):
                    if not arg.endswith(("shell.qml", "monitor.py")) or "\n" in arg:
                        continue
                target = Path(arg)
                if not target.is_absolute():
                    target = (process / "cwd").readlink() / target
                note(str(target.resolve()))
        except (FileNotFoundError, ProcessLookupError):
            if process.exists():
                raise
    return active


@contextmanager
def _retiring(build):
    # Close the launch race before the final scan. Keep every move reversible
    # until we know the full set of running processes and launcher references.
    scratch = Path(tempfile.mkdtemp(prefix=".retiring-", dir=build.parent))
    moved = scratch / build.name
    try:
        _move(build, moved)
        yield moved
    finally:
        if moved.is_symlink() or moved.exists():
            _move(moved, build)
        scratch.rmdir()


def _remove(moved, entries):
    # Never recursively discard a changed or swapped tree.
    if _verified(moved) != entries:
        return False
    for fd, path, info in _walk(moved):
        if entries.get(path) != _identity(info):
            raise ValueError("A desktop file changed during cleanup")
        remove = os.rmdir if stat.S_ISDIR(info.st_mode) else os.unlink
        remove(path.name, dir_fd=fd)
    moved.rmdir()
    return True


def _cleanup(root, launcher, *, preview=False, output):
    pointers = current, previous = _launcher(launcher, root)
    for label, path in zip(("current", "previous"), pointers):
        if path:
            print("keep", label, path.name, file=output)
    if not (current and previous and _verified(current) and _verified(previous)):
        print("Skipped cleanup. Need a verified current and previous installation.", file=output)
        return
    candidates = [p for p in sorted(root.iterdir()) if p not in pointers and re.fullmatch(BUILD, p.name)]
    if not candidates:
        return
    active = _active(root, launcher)
    unused = {}
    for build in candidates:
        if build.name in active:
            action = "keep referenced"
        elif not (entries := _verified(build)):
            action = "keep unverified"
        elif preview:
            action = "would remove"
        else:
            unused[build] = entries
            continue
        print(action, build.name, file=output)
    if not unused:
        return
    # Check /proc twice per update, even with many older builds. If either
    # scan fails, every candidate remains intact under its original name.
    with ExitStack() as stack:
        moved = {build: stack.enter_context(_retiring(build)) for build in unused}
        active = _active(root, launcher)
        if _launcher(launcher, root) != pointers or not all(_verified(p) for p in pointers):
            raise ValueError("The current or previous installation changed during cleanup")
        for build, path in moved.items():
            removed = build.name not in active and _remove(path, unused[build])
            print("removed" if removed else "keep changed or active", build.name, file=output)


def _switch(launcher, icon, build, previous, pointers):
    """Validate before switching either file. Rollback uses the same artwork as install."""
    launcher.parent.mkdir(parents=True, exist_ok=True)
    icon.parent.mkdir(parents=True, exist_ok=True)
    with (tempfile.TemporaryDirectory(dir=launcher.parent) as folder,
          tempfile.TemporaryDirectory(dir=icon.parent) as images):
        entry = Path(folder) / launcher.name
        entry.write_bytes(_launcher_text(build, previous))
        subprocess.run(["/usr/bin/desktop-file-validate", entry], check=True)
        if _launcher(launcher, build.parent) != pointers:
            raise ValueError("The desktop launcher changed during installation")
        if icon.is_symlink() or (icon.exists() and not icon.is_file()):
            raise ValueError(f"An unrelated icon exists at {icon}")
        mark = (build / "assets/icon.svg").read_bytes()
        old = icon.read_bytes() if icon.exists() else None
        if old == mark:
            os.replace(entry, launcher)
            return
        if old is not None and (not pointers[0] or old != (pointers[0] / "assets/icon.svg").read_bytes()):
            raise ValueError(f"An unrelated icon exists at {icon}")
        temp = Path(images) / icon.name
        temp.write_bytes(mark)
        os.replace(temp, icon)
        try:
            os.replace(entry, launcher)
        except OSError:
            if old is None:
                icon.unlink()
            else:
                temp.write_bytes(old)
                os.replace(temp, icon)
            raise


def _paths(data):
    if not data.is_absolute():
        raise ValueError("Use an absolute XDG data path")
    root = data / "starbay/systems"
    launcher = data / "applications" / (APP + ".desktop")
    icon = data / "icons/hicolor/scalable/apps" / (APP + ".svg")
    if root.resolve() != root:
        raise ValueError("Expected a local Systems directory without symbolic links")
    return root, launcher, icon


def install(package, data, *, keep_all=False):
    root, launcher, icon = _paths(data)
    manifest = json.loads((package / "manifest.json").read_bytes())
    entry = manifest["entryPoints"]["barWidget"]
    if manifest["id"] != APP or not re.fullmatch(WIDGET + r"/Systems\.qml", entry):
        raise ValueError("Use the widget produced by tools/package.py")
    source = (package / entry).parent
    code = (DESKTOP / "shell.qml").read_bytes()
    _launcher(launcher, root)
    mark = (source / "assets/icon.svg").read_bytes()
    if icon.is_symlink() or (icon.exists() and (not icon.is_file() or
            (not launcher.exists() and icon.read_bytes() != mark))):
        raise ValueError(f"An unrelated icon exists at {icon}")

    root.mkdir(parents=True, exist_ok=True)
    with _locked(root):
        pointers = current, previous = _launcher(launcher, root)
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            stage = Path(scratch) / "app"
            shutil.copytree(source, stage, symlinks=True)
            for name, contents in (("LICENSE", (package / "LICENSE").read_bytes()), ("shell.qml", code)):
                with (stage / name).open("xb") as stream:
                    stream.write(contents)
            for name, module in MODULES.items():
                if not module.is_dir():
                    raise ValueError("The installed Omarchy shell modules are required")
                (stage / name).symlink_to(module, target_is_directory=True)
            files, _ = _inventory(stage)
            build = root / (source.name + "-" + _fingerprint(files, source.name))
            if build.exists() or build.is_symlink():
                if _inventory(build)[0] != files:
                    raise ValueError("The existing desktop build has been modified")
            else:
                _move(stage, build)
        if current and current != build and _verified(current):
            previous = current
        if previous == build:
            previous = None
        _switch(launcher, icon, build, previous, pointers)
        if not keep_all and previous:
            try:
                _cleanup(root, launcher, output=sys.stderr)
            except (OSError, ValueError) as error:
                print(f"Desktop installed. Stopped cleanup. {error}", file=sys.stderr)
    return launcher


def maintain(data, *, preview=False, rollback=False):
    root, launcher, icon = _paths(data)
    with _locked(root):
        if not rollback:
            _cleanup(root, launcher, preview=preview, output=sys.stdout)
            return
        pointers = current, previous = _launcher(launcher, root)
        if not (previous and _verified(previous)):
            raise ValueError("No verified desktop rollback is available")
        _switch(launcher, icon, previous, current if _verified(current) else None, pointers)
        print("Restored", previous.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep-all", action="store_true", help="Install without removing older builds")
    mode.add_argument("--dry-run", action="store_true", help="Preview cleanup of installed desktop builds")
    mode.add_argument("--cleanup", action="store_true", help="Remove verified, unused older desktop builds")
    mode.add_argument("--rollback", action="store_true", help="Switch to the previous verified desktop build")
    args = parser.parse_args()
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    try:
        if args.dry_run or args.cleanup or args.rollback:
            if args.package:
                parser.error("Use a maintenance option without a package")
            maintain(data, preview=args.dry_run, rollback=args.rollback)
        elif args.package:
            print(install(args.package, data, keep_all=args.keep_all))
        else:
            parser.error("Supply a package or a maintenance option")
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
