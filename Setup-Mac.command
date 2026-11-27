#!/bin/bash
folder="$(cd "$(dirname "$0")" && pwd)" || exit 1
exec /bin/sh "$folder/install.sh" "$@"
