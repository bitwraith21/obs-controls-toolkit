"""Discover published releases without blocking the OBS or rundown workers."""

import json
from pathlib import Path
import re
import sys
import sysconfig
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


REPOSITORY = "bitwraith21/obs-controls-toolkit"
PROJECT_URL = f"https://github.com/{REPOSITORY}"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
VERSION_FILE = Path(__file__).with_name("toolkit-version.txt")
AUTO_INTERVAL = 24 * 60 * 60
# Match the installed Python runtime, including when x64 runs under emulation.
MSI_ARCH = "arm64" if sysconfig.get_platform() == "win-arm64" else "x64"


def version_parts(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,5}(?:\.[0-9]{1,5}){2}", tag):
        raise ValueError("GitHub returned an unsupported release tag. Expected a version like v1.7.0.")
    return tuple(map(int, tag.removeprefix("v").split(".")))


def installer_url(tag):
    version = tag.removeprefix("v")
    return f"{PROJECT_URL}/releases/download/{tag}/OBS-Control-Toolkit-{version}-{MSI_ARCH}.msi"


def fetch_latest():
    request = Request(RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "OBS-Control-Toolkit",
        "X-GitHub-Api-Version": "2026-03-10",
    })
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read(1_048_577))
    except HTTPError as error:
        if error.code == 404:
            raise ValueError("There is no published release available on GitHub.") from error
        if error.code in (403, 429):
            raise ValueError("GitHub rejected or rate-limited the update check. Try again later.") from error
        raise ValueError("GitHub could not provide the latest release. Try again later.") from error
    except OSError as error:
        raise ValueError("Could not reach GitHub. Check your connection and try again.") from error
    except ValueError as error:
        raise ValueError("GitHub returned unreadable release information.") from error
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        raise ValueError("There is no published stable release available on GitHub.")
    tag = payload.get("tag_name")
    version_parts(tag)
    assets = payload.get("assets")
    installer = isinstance(assets, list) and any(
        isinstance(asset, dict) and asset.get("state") == "uploaded"
        and asset.get("browser_download_url") == installer_url(tag) for asset in assets
    )
    return tag, installer


class Updates:
    def __init__(self, path, save, *, fetch=fetch_latest, clock=time.time):
        self.path = path
        self.save = save
        self.fetch = fetch
        self.clock = clock
        self.version = VERSION_FILE.read_text(encoding="utf-8").strip()
        self.current = version_parts(self.version)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.checking = False
        self.state = None

    def _load(self):
        if self.state is None:
            try:
                raw = json.loads(self.path.read_bytes())
            except (OSError, ValueError):
                raw = {}
            if not isinstance(raw, dict):
                raw = {}
            saved_tag = raw.get("tag")
            try:
                version_parts(saved_tag)
            except ValueError:
                saved_tag = None
            checked = raw.get("checked")
            self.state = dict(automatic=raw.get("automatic") is True, tag=saved_tag,
                              installer=bool(saved_tag and raw.get("installer") is True
                                             and raw.get("installer_arch", "x64") == MSI_ARCH),
                              installer_arch=MSI_ARCH,
                              checked=checked if type(checked) is int and 0 < checked <= 9_999_999_999 else None,
                              error=raw["error"][:240] if isinstance(raw.get("error"), str) else "")
        return self.state

    def _store(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.save(self.path, state)
        self.state = state

    def _view(self):
        state = self._load()
        tag = state["tag"]
        available = tag is not None and version_parts(tag) > self.current
        return dict(version=self.version, automatic=state["automatic"], last_checked=state["checked"],
                    checking=self.checking, latest=tag, available=available, error=state["error"],
                    windows=sys.platform == "win32", installer_arch=MSI_ARCH,
                    installer=bool(available and state["installer"] and sys.platform == "win32"))

    def view(self):
        with self.lock:
            return self._view()

    def configure(self, automatic):
        if type(automatic) is not bool:
            raise ValueError("Choose whether to check for updates automatically.")
        with self.lock:
            self._store(dict(self._load(), automatic=automatic))
            self.wake.set()
            return self._view()

    def check(self, *, automatic=False):
        with self.lock:
            state = self._load()
            now = self.clock()
            checked = state["checked"]
            if self.checking or (automatic and (not state["automatic"] or
                    (checked is not None and 0 <= now - checked < AUTO_INTERVAL))):
                return self._view()
            self.checking = True
        result = None
        try:
            tag, installer = self.fetch()
            result = dict(tag=tag, installer=installer, error="")
        except (ValueError, OSError) as error:
            result = dict(error=str(error))
        finally:
            with self.lock:
                self.checking = False
                if result is not None:
                    self._store(dict(self._load(), **result, checked=int(self.clock())))
        return self.view()

    def link(self, action):
        with self.lock:
            status = self._view()
            if action == "download" and status["installer"]:
                return installer_url(status["latest"])
            if action == "release":
                return f'{PROJECT_URL}/releases/tag/{status["latest"]}' if status["available"] else f"{PROJECT_URL}/releases/latest"
        raise ValueError("A Windows installer is not available for this update.")

    def run(self, stop):
        while stop is None or not stop.is_set():
            self.wake.clear()
            try:
                self.check(automatic=True)
            except OSError:
                pass
            self.wake.wait(30)
