#!/bin/sh
case "$1" in
    ON|OFF) title="FoMaKo tracking" ;;
    PAUSED|RESUMED) title="OBS shortcuts" ;;
    REMINDER) title="OBS shortcuts"; set -- "Shortcuts paused" ;;
    MANUAL_LOCKED) title="FoMaKo tracking"; set -- "Disable tracking before moving the camera" ;;
    *) exit 1 ;;
esac
exec /usr/bin/osascript -e 'on run argv
    display notification (item 1 of argv) with title (item 2 of argv)
end run' "$1" "$title"
