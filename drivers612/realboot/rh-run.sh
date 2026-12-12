#!/bin/bash
# One complete key-free kexec rehearsal of a realboot build on white cable (PHONE2 only):
# rehearse.sh (offline) -> kx-cycle (KX_HOLD) -> wait for the helper's "a52rh: SUMMARY" -> save dmesg/logcat
# -> optional EXTRA commands -> kx-finish (back to the flashed system) -> mute.
#   drivers612/realboot/rh-run.sh <rb name> <rehearsal name> [extra shell command run on the phone before leaving]
# Env: DEADMAN=<s> (rehearse.sh; default 480: raise it for a long HOST_CMD), HOST_CMD (below),
#      RH_WORDS="word ..." extra kernel words for the test boot (appended to the kx-cycle cmdline as "+words"),
#      BASE=<dmesg of an accepted rehearsal> (default logs/rh612p2a50-dmesg.txt): FAIL lines are compared with it.
# Output: logs/<rh name>-dmesg.txt, -logcat.txt, -extra.txt; exit 0 = booted to boot_completed with no FAIL
# line beyond the baseline, complete evidence, a successful HOST_CMD if supplied, and return to the original installed Android.
# Exit 2 = the test kernel never answered (read logs/kx-<rh name>-p2-*/).
set -u
cd "$(dirname "$0")/../.."
RBN=${1:?rb name}; RH=${2:?rehearsal name}; EXTRA=${3:-}
S=PHONE2; BASE=${BASE:-logs/rh612p2a50-dmesg.txt}
source kexec/usb-port.sh
port=$(kx_usb_port "$S" "${KX_PORT:-}") || { echo "Cannot identify white cable on USB" >&2; exit 1; }
export TSH_USB_PORT=$port
A() { adb -s $S "$@"; }
mute() { A shell 'for n in 0 1 2 3 4 5 6 7 8 9 10 11; do cmd media_session volume --stream $n --set 0 >/dev/null 2>&1; done' >/dev/null 2>&1; }
# 5.4 stock builds may have no realboot marker. A ported kernel must identify itself.
read_home() {
	local remote
	remote=$(cat <<'HOME_PROBE'
[ "$(getprop sys.boot_completed)" = 1 ] || exit 1
awk '$2 == "/data" && $1 ~ /^\/dev\/block\// && $1 !~ /zram/ && ($3 == "f2fs" || $3 == "ext4"){found=1} END{exit !found}' /proc/mounts || exit 1
release=$(uname -r) && build=$(getprop ro.build.fingerprint) || exit 1
[ -n "$release" ] && [ -n "$build" ] || exit 1
node=/proc/device-tree/soc/a52sxq,realboot
marker=
if [ -r "$node" ]; then marker=$(tr -d '\000' < "$node") || exit 1; fi
case "$release/$marker" in 5.4.*/*) ;; */) exit 1;; esac
printf '%s %s %s\n' "$release" "${marker:-stock}" "$build"
HOME_PROBE
)
	A shell -T sh -s <<< "$remote" 2>/dev/null ||
		A shell -T 'su -c "sh -s"' <<< "$remote" 2>/dev/null
}
verdict=drivers612/realboot/rehearsal/rh-verdict.py
python3 "$verdict" "$BASE" || exit 1
if ! original_home=$(read_home); then
	A root >/dev/null 2>&1
	timeout 60 adb -s "$S" wait-for-device >/dev/null && original_home=$(read_home) ||
		{ echo "Cannot identify the boot-completed installed Android before rehearsal"; exit 1; }
fi
RB=$PWD/drivers612/realboot/out/$RBN PHONE=2 drivers612/realboot/rehearse.sh 612 "$RH" > "drivers612/realboot/out/rh-$RH.prep.log" 2>&1 || { tail -5 "drivers612/realboot/out/rh-$RH.prep.log"; echo "rehearse.sh failed"; exit 1; }
D=drivers612/realboot/out/rh-$RH
KXCMD=-; [ -n "${RH_WORDS:-}" ] && KXCMD="+$RH_WORDS"
PHONE=2 HARNESS_IMG=images/a52sxq-ack618-kexec9-p2-recovery.img KEXEC_BASE=$D/rh-base.dtb KEXEC_OVERLAY=none KX_PACK=$D/pack.tgz \
	HARNESS_EXTRA="$(cat $D/harness-extra.sh)" KX_HOLD=1 KX_WAIT=300 kexec/kx-cycle.sh "$RH" $D/Image $D/rd.cpio.gz gen "$KXCMD" 2>&1 | tail -12 | cut -c1-240
cycle_rc=${PIPESTATUS[0]}
UP=0
capture_ok=1
host_rc=0
end_log=()
if [ "$(A get-state 2>/dev/null)" = device ] && A shell 'awk '"'"'$2=="/data"{print $1}'"'"' /proc/mounts' 2>/dev/null | grep -q zram; then
	UP=1
	# Rehearsal Android has a fresh /data. Set the user's lab preference
	# again once Android services are available on this boot.
	haptics_off=0
	if timeout 12 tools/quiet-test-haptics.sh "$S" >/dev/null 2>&1; then haptics_off=1; fi
	for i in $(seq 60); do A shell dmesg 2>/dev/null | grep -q 'a52rh: SUMMARY' && break; sleep 5; done
	if [ "$haptics_off" = 0 ]; then
		timeout 12 tools/quiet-test-haptics.sh "$S" >/dev/null || echo "Rehearsal Android vibration settings unverified" >&2
	fi
	mute
	A shell dmesg > "logs/$RH-dmesg.txt" 2>/dev/null || capture_ok=0
	A logcat -d > "logs/$RH-logcat.txt" 2>/dev/null
	[ -n "$EXTRA" ] && A shell "$EXTRA" > "logs/$RH-extra.txt" 2>&1
	# HOST_CMD: a PC-side command run while the test Android is held (e.g. the bench app: its /data is empty, no keyguard)
	if [ -n "${HOST_CMD:-}" ]; then
		( eval "$HOST_CMD" ) > "logs/$RH-host.txt" 2>&1
		host_rc=$?
	fi
	if [ -n "$EXTRA${HOST_CMD:-}" ]; then
		end_log=(--end-log "logs/$RH-dmesg-end.txt")
		A shell dmesg > "logs/$RH-dmesg-end.txt" 2>/dev/null || capture_ok=0
	fi
	# A crash during optional work can leave ADB serving the flashed Android.
	A shell cat /proc/cmdline 2>/dev/null | tr ' ' '\n' | tr -d '\r' | grep -Fxq "a52.kexeced=$RH" || capture_ok=0
fi
( TSH_IP=172.16.43.1 timeout 15 tools/tsh.py -t 5 /leave >/dev/null 2>&1 )
PHONE=2 kexec/kx-finish.sh "$RH" 2>&1 | tail -3
finish_rc=${PIPESTATUS[0]}
timeout 120 adb -s $S wait-for-device; A root >/dev/null 2>&1; sleep 3; timeout 60 adb -s $S wait-for-device
for i in $(seq 60); do [ "$(A shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break; sleep 2; done
home=$(read_home) && [ "$home" = "$original_home" ] && [ "$finish_rc" = 0 ] || {
	echo "RESULT $RH: return to original home Android unverified (finish=$finish_rc, expected '$original_home', got '$home')"
	exit 1
}
mute
timeout 15 tools/quiet-test-haptics.sh "$S" >/dev/null || { echo "Home Android vibration settings unverified" >&2; exit 1; }
echo "home: $home"
[ "$UP" = 1 ] || { echo "RESULT $RH: the test kernel never answered (crash?) -> logs/kx-$RH-p2-*"; exit 2; }
[ "$cycle_rc" = 0 ] && [ "$capture_ok" = 1 ] || { echo "RESULT $RH: incomplete candidate capture (cycle=$cycle_rc)"; exit 1; }
grep -E 'a52rh: (FAIL|SUMMARY)' "logs/$RH-dmesg.txt" | sed 's/^\[[^]]*\] *//' | cut -c1-200
python3 "$verdict" "$BASE" --candidate "logs/$RH-dmesg.txt" --expected "$RBN" "${end_log[@]}" || exit 1
[ "$host_rc" = 0 ] || { echo "RESULT $RH: host check failed (exit $host_rc, logs/$RH-host.txt)"; exit 1; }
echo "RESULT $RH: OK (no FAIL beyond the base)"
