"""Build Debian packages and type 2 AppImages on Linux without root or a target CPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VERSION = (ROOT / "video-rundown/toolkit-version.txt").read_text().strip()
TARGETS = {"amd64": "x86_64", "arm64": "aarch64"}
NAME = "obs-control-toolkit"
COMMAND = NAME + "-setup"
FILES = """setup_toolkit.py outputs/obs-hotkey-toggle.lua outputs/fomako-tracking.lua
tracking-runtime/hotkey-dock.py tracking-runtime/toolkit_host.py""".split()
RUNDOWN = """clock.html dock.html graphics.css graphics.html graphics.js graphics.py
graphics_overlay.html graphics_receiver.js graphics_render.js graphics_schedule.py
lan_monitor.html on_air.js preview.html support.css support.js toolkit-version.txt
toolkit_updates.py video_rundown.py pick_media_linux.py""".split()
DESKTOP = f"""[Desktop Entry]
Type=Application
Name=OBS Control Toolkit Setup
Comment=Install, update or remove the Toolkit for your OBS profile
Exec={COMMAND} --gui
Icon={NAME}
Terminal=false
Categories=AudioVideo;Video;
"""
LAUNCH = """#!/bin/sh
set -eu
root=$(dirname "$(readlink -f "$0")")
exec "$root/.venv/bin/python" -I -B "$root/linux_setup.py" "$@"
"""


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def fetch(cache, record):
    path = cache / record["file"]
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with urlopen(record["url"], timeout=120) as response, path.open("wb") as output:
            shutil.copyfileobj(response, output)
    if sha(path) != record["sha256"]:
        raise ValueError(f"Checksum mismatch for {path}. Check upstream release before rebuilding.")
    return path


def write(path, content, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def populate(folder, cache, cpu):
    inputs = [fetch(cache, row) for row in json.loads((HERE / "dependencies.json").read_text())
              if cpu in row["file"] or row["file"].endswith("-any.whl")]
    with tarfile.open(next(p for p in inputs if p.suffix == ".gz")) as archive:
        # Keep Tcl/Tk, native modules, runtime libraries and their licenses.
        members = [m for m in archive if (m.name.startswith("python/lib/") or
                   m.name in ("python/bin/python", "python/bin/python3", "python/bin/python3.12"))
                   and "/site-packages/pip" not in m.name and "/ensurepip/" not in m.name]
        archive.extractall(folder, members=members, filter="data")
    (folder / "python").rename(folder / ".venv")
    site = folder / ".venv/lib/python3.12/site-packages"
    for wheel in inputs:
        if wheel.suffix == ".whl":
            with zipfile.ZipFile(wheel) as package:
                if any(".data/" in name for name in package.namelist()):
                    raise ValueError(f"Wheel requires additional installation steps: {wheel.name}")
                package.extractall(site)
    write(site / "sitecustomize.py", 'import os, certifi\nos.environ.setdefault("SSL_CERT_FILE", certifi.where())\n')
    for file in FILES + ["video-rundown/" + name for name in RUNDOWN]:
        write(folder / file, (ROOT / file).read_text(encoding="utf-8"))
    write(folder / ".obs-control-toolkit-linux", VERSION)
    write(folder / "linux_setup.py", (HERE / "linux_setup.py").read_text(encoding="utf-8"))
    write(folder / COMMAND, LAUNCH, 0o755)
    shutil.copyfile(HERE / "dependencies.json", folder / "dependencies.json")
    return next(p for p in inputs if p.name == "runtime-" + cpu)


def build(arch, cache, out, work):
    cpu = TARGETS[arch]
    package = work / "package"
    usr = package / "usr"
    folder = usr / "lib" / NAME
    runtime = populate(folder, cache, cpu)
    (usr / "bin").mkdir()
    (usr / "bin" / COMMAND).symlink_to("../lib/" + NAME + "/" + COMMAND)
    desktop = usr / "share/applications" / (NAME + ".desktop")
    icon = usr / "share/icons/hicolor/scalable/apps" / (NAME + ".svg")
    write(desktop, DESKTOP)
    write(icon, (HERE / "toolkit.svg").read_text())
    size = sum((p.stat().st_size + 1023) // 1024 for p in usr.rglob("*") if p.is_file())
    write(package / "DEBIAN/control", f"""Package: {NAME}
Version: {VERSION}
Architecture: {arch}
Section: video
Priority: optional
Maintainer: Bitwraith21 <bitwraith21@users.noreply.github.com>
Installed-Size: {size}
Depends: libc6 (>= 2.28), libgcc-s1, libstdc++6, zlib1g, libx11-6, libxft2, libxss1, libfontconfig1, procps, coreutils
Recommends: xdg-utils, fontconfig, libnotify-bin
Suggests: obs-studio (>= 31)
Homepage: https://github.com/bitwraith21/obs-controls-toolkit
Description: Per-user setup for OBS Control Toolkit
 Run OBS Control Toolkit Setup as your normal desktop user after installation.
 Use it to add or remove the Video Rundown and Broadcast Graphics docks.
""")
    deb = out / f"{NAME}_{VERSION}_{arch}.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "-z3", "--build", package, deb], check=True)

    # AppImage mounts disappear at exit. The installer always registers the persistent copy.
    (package / "DEBIAN").rename(work / "control-metadata")
    write(package / "AppRun", '#!/bin/sh\nexec "$(dirname "$0")/usr/bin/' + COMMAND + '" "$@"\n', 0o755)
    shutil.copyfile(desktop, package / desktop.name)
    shutil.copyfile(icon, package / icon.name)
    (package / ".DirIcon").symlink_to(icon.name)
    image = out / f"OBS-Control-Toolkit-{VERSION}-{cpu}.AppImage"
    subprocess.run(["mksquashfs", package, work / "fs", "-noappend", "-all-root", "-no-progress",
                    "-comp", "zstd", "-processors", "4"], check=True, stdout=subprocess.DEVNULL)
    with image.open("wb") as output:
        for path in (runtime, work / "fs"):
            with path.open("rb") as part:
                shutil.copyfileobj(part, output)
    image.chmod(0o755)
    return [deb, image]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o022)
    args.out.mkdir(parents=True, exist_ok=True)
    outputs = []
    for arch in TARGETS:
        with tempfile.TemporaryDirectory() as tmp:
            outputs.extend(build(arch, args.cache, args.out, Path(tmp)))
    write(args.out / f"OBS-Control-Toolkit-{VERSION}-Linux-SHA256.txt",
          "".join(f"{sha(path)}  {path.name}\n" for path in outputs))
