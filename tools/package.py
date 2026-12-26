"""Stage a Systems widget with a fresh QML URL whenever its contents change."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil


SOURCE = Path(__file__).resolve().parents[1]
RUNTIME = {"engine": {".py"}, "ui": {".qml", ".js"}, "assets": {".svg"}, "i18n": {".json"}}


def package(source, output):
    if not output.is_absolute():
        raise ValueError("Use an absolute output path")

    # Snapshot the small widget once so its cache key describes the bytes written.
    paths = [source / name for name in ("LICENSE", "manifest.json", "Systems.qml", "monitor.py")]
    for folder, suffixes in RUNTIME.items():
        root = source / folder
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f"Expected a runtime directory at {root}")
        for path in root.rglob("*"):
            if any(p.startswith(".") or p == "__pycache__" for p in path.relative_to(root).parts):
                continue
            if path.is_symlink():
                raise ValueError(f"Unexpected symbolic link at {path}")
            if path.suffix in suffixes and path.is_file():
                paths.append(path)
    files = {}
    digest = hashlib.sha256()
    for path in sorted(paths):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file at {path}")
        name = path.relative_to(source).as_posix()
        files[name] = path.read_bytes()
        digest.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())

    manifest = json.loads(files.pop("manifest.json"))
    version = manifest["version"]
    product = files["ui/Product.js"].decode()
    releases = re.findall(r'^const release = "([^"]+)"$', product, re.MULTILINE)
    if re.findall(r'^const desktopId = "([^"]+)"$', product, re.MULTILINE) != [manifest["id"]]:
        raise ValueError("Check that the desktop ID matches the manifest")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.-]+)?", version) or releases != [version]:
        raise ValueError("Check that the Product.js release matches the manifest version")
    build = f"build-{version}-{digest.hexdigest()[:16]}"
    entry = f"{build}/Systems.qml"
    manifest["entryPoints"]["barWidget"] = entry

    # Only clean up an output directory we successfully created ourselves.
    output.mkdir(mode=0o700)
    try:
        (output / "LICENSE").write_bytes(files.pop("LICENSE"))
        for name, data in files.items():
            target = output / build / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(output)
        raise
    return entry


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, metavar="OUTPUT_PATH")
    args = parser.parse_args()
    try:
        print(package(SOURCE, args.output))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
