#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
s=$1
case ${3:-basic} in basic|query) ;; *) exit 2;; esac
[[ ${2:-20} =~ ^[1-9][0-9]{0,2}$ ]] && (( ${2:-20} <= 300 )) || exit 2
case "$s" in DAILYPHONE|PHONE1|PHONE2) ;; *) exit 2;; esac
PYTHONPATH="$HOME/agents/hub:../hotspot" python3 -B -c 'from probe import lease;import sys;lease(sys.argv[1],int(sys.argv[2])+30)' "$s" "${2:-20}"
~/agents/claude-handoff/.agents/skills/adb-access/scripts/check "$s" >&2
adb -H 127.0.0.1 -P 5037 -s "$s" shell sh -s -- "${2:-20}" "${3:-basic}" <sample.sh
