#!/bin/sh
set -eu
base=$(CDPATH='' cd "$(dirname "$0")" && pwd -P)
if [ ! -x "$base/.venv/bin/python" ]; then "$base/install.sh"; fi
export PYTHONUTF8=1
exec "$base/.venv/bin/python" "$base/launch.py" "$@"
