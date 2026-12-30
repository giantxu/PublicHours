#!/bin/sh
base=$(CDPATH='' cd "$(dirname "$0")" && pwd -P)
"$base/run.sh" --verify "$@"
status=$?
if [ -t 0 ] && [ "$#" -eq 0 ]; then printf '按回车退出'; read -r answer; fi
exit "$status"
