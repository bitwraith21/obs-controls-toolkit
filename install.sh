#!/bin/sh
set -eu

folder=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
system=$(uname -s)

try_python() {
    candidate=$1
    [ -n "$candidate" ] && [ -x "$candidate" ] || return 0
    # macOS can offer to install Xcode when its stub python3 is invoked.
    if [ "$system" = Darwin ] && [ "$candidate" = /usr/bin/python3 ] &&
        ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
        return 0
    fi
    if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
        shift
        exec "$candidate" -B "$folder/setup_toolkit.py" "$@"
    fi
}

case "$system" in
    Linux|Darwin) ;;
    *) echo "Run this script on Linux or macOS. On Windows, use Setup-Windows.cmd or the MSI." >&2; exit 1 ;;
esac

try_python "$folder/.venv/bin/python" "$@"
if [ "$system" = Darwin ]; then
    try_python /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$@"
    try_python /opt/homebrew/bin/python3 "$@"
    try_python /usr/local/bin/python3 "$@"
fi
try_python "$(command -v python3 || true)" "$@"

echo "Install Python 3.10 or newer, then run this script again." >&2
if [ "$system" = Linux ]; then
    echo "Install your distribution's Python venv package if it is separate." >&2
else
    echo "macOS Python downloads are available at https://www.python.org/downloads/macos/." >&2
fi
exit 1
