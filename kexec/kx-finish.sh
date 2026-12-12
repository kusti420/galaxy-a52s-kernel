#!/bin/bash
# Ends a held kexec session (KX_HOLD=1) or cleans up after the held kernel died: tells whatever
# answers on the phone to leave, collects the previous kernel's console when the harness is
# back, exits Download mode and waits for Android. Usage: PHONE=1 kexec/kx-finish.sh [label]
cd "$(dirname "$0")/.."
source kexec/usb-port.sh
case "${PHONE:-1}" in 1) S=PHONE1; export TSH_IP=172.16.42.1;; 2) S=PHONE2; export TSH_IP=172.16.43.1;; *) exit 1;; esac
port=$(kx_usb_port "$S" "${KX_PORT:-${TSH_USB_PORT:-}}") || {
    echo "Cannot identify $S. For a held harness set KX_PORT to its verified Android USB port." >&2
    exit 1
}
export TSH_USB_PORT=$port
PORT=/sys/bus/usb/devices/$port
T=tools/tsh.py
L=logs/kxfin-${1:-held}-p${PHONE:-1}-$(date +%H%M%S); mkdir -p $L
source kexec/android-return.sh
say() { echo "[$(date +%T)] $*"; }
T0=$(date +%s); GOT=0
while [ $(( $(date +%s) - T0 )) -lt 420 ]; do
  # 6.12 with sec_core loaded restarts with PON reason 0x14, and the bootloader then boots
  # Android directly (seen 2026-11-12): no harness, no Download mode in between.
  # back home = adb answers AND it is the installed 5.4 Android, not the 6.12 test Android
  if state=$(kx_android_state); then
    case "$state" in
      HOME) say "back in boot-completed Android; logs in $L"; exit 0 ;;
      "TEST "*)
        read -r _ label boot_id <<< "$state"
        kx_restart_test "$boot_id" ;;
    esac
  fi
  if [ "$(cat "$PORT/idProduct" 2>/dev/null)" = 685d ]; then
    tools/dlexit.sh "$PORT" && sleep 2
  fi
  if O=$(python3 $T -t 4 'uname -r; [ -e /tmp/crashed ] && echo A52_SAFE_MODE; [ -e /tmp/prev-console.txt ] && echo A52_HAS_PREV' 2>/dev/null); then
    if echo "$O" | grep -q "^6\.18\." && [ $GOT = 0 ] && echo "$O" | grep -q A52_HAS_PREV; then
      python3 $T -t 25 'cat /tmp/prev-console.txt' > $L/prev-console.txt 2>&1; GOT=1
      say "harness is back ($(echo "$O" | grep -c A52_SAFE_MODE) = safe mode); previous kernel's console: $L/prev-console.txt ($(wc -l < $L/prev-console.txt) lines)"
      grep -a -E "Kernel panic|Internal error|Unable to handle|CFI failure|BUG:" $L/prev-console.txt | tail -4 | cut -c1-200
    fi
    python3 $T -t 3 /leave >/dev/null 2>&1
  fi
  python3 -c 'import time; time.sleep(2)'
done
say "did NOT get back to Android (needs the keys)"; exit 21
