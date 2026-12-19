"""Per-user Mac installer. Run inside the private extracted payload."""
import ipaddress
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

PAYLOAD = Path(__file__).resolve().parent
sys.path.insert(0, str(PAYLOAD))
import setup_toolkit as setup

MARKER = ".obs-toolkit-mac"
DIALOG = '''
on run argv
    activate
    set prompt to item 1 of argv
    set choices to items 2 thru -1 of argv
    if item 1 of choices is "IP" then
        return text returned of (display dialog prompt default answer "" with title "OBS Control Toolkit")
    end if
    return button returned of (display dialog prompt buttons choices default button (last item of choices) with title "OBS Control Toolkit")
end run
'''


def ask(message, *buttons):
    result = subprocess.run(["/usr/bin/osascript", "-e", DIALOG, message, *buttons],
                            text=True, capture_output=True)
    if result.returncode:
        if "(-128)" in result.stderr:
            raise SystemExit(0)
        raise RuntimeError(result.stderr)
    answer = result.stdout.strip()
    if answer == "Cancel":
        raise SystemExit(0)
    return answer


def check_runtime(folder):
    # Test the relocated interpreter, including the native video libraries, before touching OBS.
    subprocess.run([str(folder / ".venv/bin/python"), "-I", "-B", "-c",
                    "import sys, ssl, sqlite3, av, obsws_python, send2trash; "
                    "sys.path.insert(0, sys.argv[1]); import video_rundown; "
                    "assert ssl.create_default_context().get_ca_certs()",
                    str(folder / "video-rundown")], check=True)


def apply(base, config, changes, uninstall):
    app = base / "App"
    saved = base / ("Previous-" + uuid.uuid4().hex)
    if app.is_symlink() or (app.exists() and not (app / MARKER).is_file()):
        raise ValueError(f"Cannot replace an unrecognized installation at {app}.")
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        new = Path(tmp) / "App"
        if not uninstall:
            shutil.copytree(PAYLOAD, new, symlinks=True)
            check_runtime(new)
        setup.require_obs_closed()
        if app.exists():
            app.rename(saved)
        try:
            if not uninstall:
                new.rename(app)
            backup = setup.apply_changes(config, changes)
        except BaseException:
            if not uninstall and not new.exists():
                app.rename(new)
            if saved.exists():
                saved.rename(app)
            raise

    note = f"\n\nOBS settings backup\n{backup}" if backup else ""
    if saved.exists():
        try:
            from send2trash import send2trash
            send2trash(str(saved))
        except Exception:
            note += f"\n\nPrevious app files kept at {saved}"
    return note


def install(base, config):
    setup.require_obs_closed()
    app = base / "App"
    setup.ROOT = app
    if not (config / "user.ini").is_file():
        raise ValueError("Open OBS once, create a scene collection and quit OBS before running Setup.")
    if app.is_symlink() or (app.exists() and not (app / MARKER).is_file()):
        raise ValueError(f"An unrelated folder already exists at {app}.")
    version = (PAYLOAD / MARKER).read_text().strip()
    choices = ("Cancel", "Uninstall", "Install / Update") if app.exists() else ("Cancel", "Install")
    action = ask(f"OBS Control Toolkit {version}\n\nKeep OBS closed during setup. "
                 "This manages the Toolkit scripts and docks for your OBS scene collections. "
                 "Changed OBS settings are backed up.\n\n" + str(app), *choices)
    uninstall = action == "Uninstall"
    camera = None
    if not uninstall:
        if not Path("/Applications/OBS.app/Contents/Frameworks/libobs.framework/Versions/A/libobs").is_file():
            raise ValueError("Install OBS Studio in Applications as OBS.app, then try again.")
        address = ask("Optional FoMaKo camera IPv4 address\n\nLeave blank to skip or keep your settings.", "IP")
        if address:
            camera = str(ipaddress.IPv4Address(address))

    options = dict(uninstall=uninstall, camera=camera, rundown_data=base / "Rundown")
    changes, count, docks, ws = setup.plan(config, **options)
    if ws == "disabled" and ask("OBS WebSocket is disabled. Enable it with password protection for playback "
                                "and graphics?", "Cancel", "Keep disabled", "Enable") == "Enable":
        changes, count, docks, ws = setup.plan(config, enable_websocket=True, **options)
    details = f"{count} scene collection(s) to update\n{docks} dock(s) to {'remove' if uninstall else 'add'}"
    if ws == "enabled":
        details += "\nEnable password-protected OBS WebSocket"
    if uninstall:
        details += "\nMove the installed app files to Trash. Keep saved data and media."
    ask(details, "Cancel", action)
    note = apply(base, config, changes, uninstall)
    result = ("Toolkit removed. Saved data and media were kept." if uninstall else
              "Setup complete. Reopen OBS and choose Docks → Video Rundown.")
    if ws == "disabled":
        result += "\nEnable the server under Tools → WebSocket Server Settings before playback."
    ask(result + note, "OK")


def main():
    import fcntl
    if sys.platform != "darwin" or os.geteuid() == 0:
        raise ValueError("Run this app as the Mac user who opens OBS.")
    base = Path.home() / "Library/Application Support/OBS Control Toolkit"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink():
        raise ValueError("Setup needs a local installation folder.")
    with (base / ".setup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another copy of Setup is already open.") from None
        install(base, setup.default_config().resolve())


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(str(error))
