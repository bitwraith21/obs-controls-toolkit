"""Run the Linux media picker in its own GUI process."""

import argparse
import json
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title")
    parser.add_argument("kind", choices=("folder", "video", "backup"))
    parser.add_argument("multiple", choices=("true", "false"))
    parser.add_argument("directory")
    parser.add_argument("extensions", nargs="*")
    args = parser.parse_args()
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        print("Install your distribution's Python Tk package, such as python3-tk on Ubuntu or Debian.", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
        root.withdraw()
        options = dict(parent=root, title=args.title)
        if args.directory:
            options["initialdir"] = args.directory
        try:
            if args.kind == "folder":
                selection = [filedialog.askdirectory(mustexist=True, **options)]
            else:
                patterns = tuple("*" + extension for extension in args.extensions)
                if patterns:
                    options["filetypes"] = [("Supported files", patterns), ("All files", "*")]
                selection = (filedialog.askopenfilenames(**options) if args.multiple == "true"
                             else [filedialog.askopenfilename(**options)])
        finally:
            root.destroy()
    except tk.TclError:
        print("Could not open the file picker. Launch OBS from your Linux desktop session.", file=sys.stderr)
        return 1
    print(json.dumps([path for path in selection if path]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
