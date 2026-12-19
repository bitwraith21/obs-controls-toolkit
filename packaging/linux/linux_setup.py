"""Install from a Linux package into a persistent per-user location."""
import argparse
import fcntl
from ipaddress import IPv4Address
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

MARKER = ".obs-control-toolkit-linux"
TITLE = "OBS Control Toolkit " + (PAYLOAD / MARKER).read_text().strip()


def location():
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = Path.home() / ".local/share"
    return data.resolve() / "obs-control-toolkit"


def check_destination(app):
    if app.is_symlink() or (app.exists() and not (app / MARKER).is_file()):
        raise ValueError(f"Setup cannot replace an unrelated folder at {app}.")


def apply(base, config, changes, remove):
    app = base / "App"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    previous = base / ("Previous-" + uuid.uuid4().hex)
    with (base / ".setup.lock").open("a") as lock, tempfile.TemporaryDirectory(dir=base) as tmp:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another copy of Setup is running.") from None
        check_destination(app)
        staged = Path(tmp) / "App"
        if not remove:
            shutil.copytree(PAYLOAD, staged, symlinks=True)
            # Also catch non-executable home mounts before changing any OBS files.
            probe = subprocess.run([str(staged / ".venv/bin/python"), "-I", "-B", "-c",
                                    "import sys, ssl, sqlite3, av, obsws_python, send2trash, tkinter; "
                                    "sys.path.insert(0, sys.argv[1]); import video_rundown",
                                    str(staged / "video-rundown")], text=True, capture_output=True)
            if probe.returncode:
                raise ValueError("The bundled runtime could not start.\n" + probe.stderr)
        setup.require_obs_closed()
        if app.exists():
            app.rename(previous)
        try:
            if not remove:
                staged.rename(app)
            backup = setup.apply_changes(config, changes)
        except BaseException:
            if not remove and not staged.exists():
                app.rename(staged)
            if previous.exists():
                previous.rename(app)
            raise
    note = f"\n\nOBS settings backup\n{backup}" if backup else ""
    if previous.exists():
        try:
            from send2trash import send2trash
            send2trash(str(previous))
        except Exception:
            note += f"\nPrevious app files kept at {previous}"
    return note


def choose_action():
    import tkinter as tk
    from tkinter import ttk
    dialog = tk.Toplevel()
    dialog.title(TITLE)
    dialog.resizable(False, False)
    panel = ttk.Frame(dialog, padding=20)
    panel.pack()
    ttk.Label(panel, text="The Toolkit is already installed for this user.").grid(
        row=0, column=0, columnspan=3, pady=(0, 15), sticky="w")
    selected = None

    def choose(action):
        nonlocal selected
        selected = action
        dialog.destroy()

    for index, label in enumerate(("Cancel", "Uninstall", "Update or repair")):
        ttk.Button(panel, text=label, command=lambda option=label: choose(option)).grid(row=1, column=index, padx=4)
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    dialog.wait_window()
    return selected


def run(args, ui):
    if os.geteuid() == 0:
        raise ValueError("Run Setup as the desktop user who opens OBS, without sudo.")
    base = location()
    app = base / "App"
    config = setup.default_config().resolve()
    if base.is_symlink() or (base / "Rundown").is_symlink():
        raise ValueError("Setup needs a local Toolkit data directory.")
    check_destination(app)
    if config.is_relative_to((Path.home() / ".var/app/com.obsproject.Studio").resolve()):
        raise ValueError("Flatpak OBS is unsupported. Use a native OBS Studio installation.")
    if not (config / "user.ini").is_file():
        raise ValueError(f"Open native OBS Studio once, then quit and retry. Flatpak is unsupported.\nMissing {config / 'user.ini'}")
    if not args.dry_run:
        setup.require_obs_closed()
    setup.ROOT = app
    camera = str(args.camera_ip) if args.camera_ip else None
    if ui and app.exists() and not args.uninstall:
        action = choose_action()
        if action in (None, "Cancel"):
            return
        args.uninstall = action == "Uninstall"
    if not args.uninstall and not camera and not (args.dry_run or args.yes):
        prompt = "Optional FoMaKo camera IPv4 address (leave blank to skip or keep existing settings)"
        if ui:
            from tkinter.simpledialog import askstring
            address = askstring(TITLE, prompt)
            if address is None:
                return
        else:
            address = input(prompt + "  ")
        if address.strip():
            camera = str(IPv4Address(address.strip()))
    options = dict(camera=camera, uninstall=args.uninstall, rundown_data=base / "Rundown",
                   enable_websocket=args.enable_websocket)
    changes, count, docks, websocket = setup.plan(config, **options)
    if websocket == "disabled" and not (args.dry_run or args.yes):
        prompt = "Enable password-protected OBS WebSocket for graphics and playback?"
        enable = ui.askyesno(TITLE, prompt) if ui else input(prompt + " [y/N] ").lower() in ("y", "yes")
        if enable:
            options["enable_websocket"] = True
            changes, count, docks, websocket = setup.plan(config, **options)
    action = "Uninstall" if args.uninstall else "Install or update"
    summary = (f"{action} {TITLE}?\n\n{app}\n{count} scene collection(s) to update\n"
               f"{docks} dock(s) to {'remove' if args.uninstall else 'add'}")
    if args.uninstall:
        summary += "\nMove installed app files to Trash. Keep the library, graphics and media."
    if websocket == "enabled":
        summary += "\nEnable password-protected OBS WebSocket."
    if args.dry_run:
        print(summary, *changes, "Preview only. No changes applied.", sep="\n")
        return
    if not args.yes:
        ok = ui.askokcancel(TITLE, summary) if ui else input(summary + "\nContinue? [y/N] ").lower() in ("y", "yes")
        if not ok:
            return
    note = apply(base, config, changes, args.uninstall)
    result = ("Toolkit removed from OBS. Saved data kept." if args.uninstall else
              "Setup complete. Reopen OBS and choose Docks → Video Rundown.")
    if websocket == "disabled":
        result += "\nEnable WebSocket under Tools → WebSocket Server Settings before playback."
    if ui:
        ui.showinfo(TITLE, result + note)
    else:
        print(result + note)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true", help="accept changes without prompting")
    parser.add_argument("--enable-websocket", action="store_true")
    parser.add_argument("--camera-ip", type=IPv4Address)
    parser.add_argument("--gui", action="store_true")
    args = parser.parse_args()
    if args.uninstall and (args.camera_ip or args.enable_websocket):
        parser.error("Camera and WebSocket settings are only available during installation.")
    ui = None
    if not (args.dry_run or args.yes) and (args.gui or not sys.stdin.isatty()):
        import tkinter as tk
        from tkinter import messagebox
        try:
            root = tk.Tk()
            root.withdraw()
            ui = messagebox
        except tk.TclError:
            sys.exit("Open Setup from your desktop session or use an interactive terminal.")
    try:
        run(args, ui)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, setup.configparser.Error, EOFError) as error:
        if ui:
            ui.showerror(TITLE, str(error))
            return 1
        sys.exit(f"Setup could not finish. {error}")


if __name__ == "__main__":
    sys.exit(main())
