"""Build shareable source and Omarchy archives from a single local commit."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package


def archive(folder, output, name):
    """Write one sorted, reproducible tree without host names, IDs or timestamps."""
    with output.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w|") as tar:
            for path in sorted(folder.rglob("*")):
                if path.is_symlink():
                    raise ValueError("Unexpected symlink in release")
                if path.is_dir():
                    continue
                if not path.is_file():
                    raise ValueError("Unexpected file type in release")
                info = tarfile.TarInfo((Path(name) / path.relative_to(folder)).as_posix())
                info.size = path.stat().st_size
                info.mode = 0o644
                with path.open("rb") as source:
                    tar.addfile(info, source)


def build(source, output):
    package.package(source, source.parent / "starbay.systems")
    manifest = json.loads((source / "manifest.json").read_text())
    version = manifest["version"]
    if manifest["id"] != "starbay.systems" or manifest.get("license") != "MIT":
        raise ValueError("Unexpected product or license")
    mark = (source / "assets/logo-dark.svg").read_bytes()
    for alias in ("icon.svg", "starbay.systems.svg"):
        if (source / "assets" / alias).read_bytes() != mark:
            raise ValueError(f"{alias} must match the Systems header artwork in logo-dark.svg")
    if f"## {version} " not in (source / "CHANGELOG.md").read_text():
        raise ValueError("Add release notes before packaging")

    base = f"systems-{version}"
    bundle = source.parent / (base + "-omarchy")
    bundle.mkdir()
    (source.parent / "starbay.systems").rename(bundle / "starbay.systems")
    for name in ("desktop/shell.qml", "desktop/starbay.systems.desktop", "tools/desktop.py",
                 "tools/widget.py", "INSTALL.md", "LICENSE"):
        target = bundle / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source / name, target)
    checksums = []
    for directory, name in ((source, base), (bundle, bundle.name)):
        target = output / (name + ".tar.gz")
        archive(directory, target, name)
        checksums.append(hashlib.sha256(target.read_bytes()).hexdigest() + "  " + target.name)
    (output / "SHA256SUMS").write_text("\n".join(checksums) + "\n")


def release(output):
    root = package.SOURCE
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a new output directory")
    top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=root, text=True).strip()
    if Path(top).resolve() != root:
        raise ValueError("Build releases at the root of the Systems repository")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=root):
        raise ValueError("Commit the intended release in a clean checkout first")
    snapshot = subprocess.check_output(["git", "archive", "--format=tar", head], cwd=root)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        source = Path(scratch) / "source"
        with tarfile.open(fileobj=io.BytesIO(snapshot)) as tar:
            if not all(item.isdir() or item.isfile() for item in tar):
                raise ValueError("Expected regular files and directories in the source tree")
            tar.extractall(source, filter="data")
        stage = Path(scratch) / "archives"
        stage.mkdir(mode=0o700)
        build(source, stage)
        stage.rename(output)
    print(f"Built {head} in {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    try:
        release(parser.parse_args().output.absolute())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
