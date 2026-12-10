#!/usr/bin/env sh
# mc-shorts installer wrapper (macOS / Linux). Passes every option to install.py.
#
#   ./setup.sh                                    interactive menu
#   ./setup.sh --folder                           copy into ./mc-shorts of the folder you run it from
#   ./setup.sh --dir ~/videos                     copy into ~/videos/mc-shorts
#   ./setup.sh --global --targets claude,gemini   install into those AI agents
#   ./setup.sh --global --all --cleanup           ...then delete this downloaded folder
#   ./setup.sh --help                             every option
#
# It never changes the working directory (folder installs go into the folder you run it from),
# and it `exec`s Python, so nothing here runs after install.py may have deleted this folder.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "Error: Python 3.9+ is required. Install Python 3 and re-run setup.sh." >&2
    exit 1
fi

exec "$PY" "$SCRIPT_DIR/install.py" "$@"
