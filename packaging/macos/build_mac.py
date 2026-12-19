"""Build offline macOS setup apps with Python 3.12+ and Go. No Apple SDK needed."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VERSION = (ROOT / "video-rundown/toolkit-version.txt").read_text().strip()
NAME = "OBS Control Toolkit Setup"
SITE = ".venv/lib/python3.12/site-packages/"
TARGETS = {
    "arm64": ("aarch64", "arm64", "14.0", "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"),
    "x86_64": ("x86_64", "amd64", "13.0", "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"),
}
FILES = """setup_toolkit.py outputs/obs-hotkey-toggle.lua outputs/fomako-tracking.lua
tracking-runtime/hotkey-dock.py tracking-runtime/toolkit_host.py""".split()
RUNDOWN = """clock.html dock.html graphics.css graphics.html graphics.js graphics.py
graphics_overlay.html graphics_receiver.js graphics_render.js graphics_schedule.py
lan_monitor.html on_air.js preview.html support.css support.js toolkit-version.txt
toolkit_updates.py video_rundown.py""".split()


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(path, digest, url=None):
    if not path.exists():
        if not url:
            project, version, *_ = path.name.split("-")
            with urlopen(f"https://pypi.org/pypi/{project}/{version}/json", timeout=45) as response:
                url = next(row["url"] for row in json.load(response)["urls"] if row["filename"] == path.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=90) as response, path.open("wb") as target:
            shutil.copyfileobj(response, target)
    if checksum(path) != digest:
        raise ValueError(f"Invalid SHA-256 for {path}. Remove the cached file and retry.")
    return path


def add(tar, name, data, mode=0o644):
    info = tarfile.TarInfo(name)
    info.mode, info.size = mode, len(data)
    tar.addfile(info, io.BytesIO(data))


def payload(path, arch, cache):
    cpu, _, _, digest = TARGETS[arch]
    name = f"cpython-3.12.16+20261215-{cpu}-apple-darwin-install_only_stripped.tar.gz"
    runtime = fetch(cache / name, digest, "https://github.com/astral-sh/python-build-standalone/"
                    "releases/download/20261215/" + name.replace("+", "%2B"))
    with tarfile.open(path, "w:gz", compresslevel=5) as tar:
        with tarfile.open(runtime, "r:gz") as py:
            for member in py:
                target = member.name.replace("python/", ".venv/", 1)
                if target.startswith((".venv/include/", ".venv/share/", SITE + "pip", ".venv/lib/python3.12/ensurepip/")):
                    continue
                if target.startswith(".venv/bin/") and not target.startswith(".venv/bin/python"):
                    continue
                data = py.extractfile(member) if member.isfile() else None
                member.name = target
                member.mode &= 0o755
                tar.addfile(member, data)
        for filename, sha in json.loads((HERE / "wheels.json").read_text()).items():
            if not filename.endswith(("-any.whl", "_" + arch + ".whl")):
                continue
            with zipfile.ZipFile(fetch(cache / arch / filename, sha)) as wheel:
                for item in wheel.infolist():
                    if item.is_dir():
                        continue
                    key = PurePosixPath(item.filename)
                    if key.is_absolute() or ".." in key.parts or ".data/" in item.filename:
                        raise ValueError(item.filename)
                    add(tar, SITE + item.filename, wheel.read(item), 0o755 if key.suffix in (".so", ".dylib") else 0o644)
        # The standalone interpreter has no system CA path on some Macs.
        add(tar, SITE + "sitecustomize.py", b'import os, certifi\nos.environ.setdefault("SSL_CERT_FILE", certifi.where())\n')
        for file in FILES + ["video-rundown/" + n for n in RUNDOWN]:
            add(tar, file, (ROOT / file).read_bytes())
        add(tar, "mac_setup.py", (HERE / "mac_setup.py").read_bytes())
        add(tar, ".obs-toolkit-mac", VERSION.encode())
        add(tar, "tracking-runtime/tracking-toast", (HERE / "notify.sh").read_bytes().replace(b"\r\n", b"\n"), 0o755)


def build(arch, args, scratch):
    _, goarch, minimum, _ = TARGETS[arch]
    archive = scratch / "Toolkit.tar.gz"
    payload(archive, arch, args.cache)
    launcher = scratch / "Setup"
    env = dict(os.environ, GOOS="darwin", GOARCH=goarch, CGO_ENABLED="0")
    subprocess.run([args.go, "build", "-trimpath", "-buildvcs=false",
                    "-ldflags", "-s -w -X main.digest=" + checksum(archive),
                    "-o", launcher, HERE / "launcher.go"], env=env, check=True)
    goroot = Path(subprocess.check_output([args.go, "env", "GOROOT"], text=True).strip())
    plist = dict(CFBundleExecutable="Setup", CFBundleIdentifier="com.bitwraith21.obs-control-toolkit.setup",
                 CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundlePackageType="APPL",
                 CFBundleVersion=VERSION, CFBundleShortVersionString=VERSION,
                 LSMinimumSystemVersion=minimum, LSUIElement=True, CFBundleInfoDictionaryVersion="6.0")
    output = args.out / f"OBS-Control-Toolkit-{VERSION}-macOS-{arch}.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w") as z:
        for name, data in [("Info.plist", plistlib.dumps(plist)), ("MacOS/Setup", launcher.read_bytes()),
                           ("Resources/Toolkit.tar.gz", archive.read_bytes()),
                           ("Resources/Go-LICENSE.txt", (goroot / "LICENSE").read_bytes())]:
            entry = zipfile.ZipInfo(f"{NAME}.app/Contents/{name}")
            entry.create_system = 3
            entry.external_attr = (0o100755 if name == "MacOS/Setup" else 0o100644) << 16
            z.writestr(entry, data, compress_type=zipfile.ZIP_STORED if name.endswith(".gz") else zipfile.ZIP_DEFLATED)
        z.writestr("Read Me.txt", (HERE / "Read Me.txt").read_bytes())
    print(output, checksum(output), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--go", default="go")
    parser.add_argument("--arch", choices=TARGETS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        for target in ([args.arch] if args.arch else TARGETS):
            build(target, args, Path(tmp))
