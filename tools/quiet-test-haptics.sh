#!/bin/bash
# Keep Android user 0 quiet after installing a ROM on an A52s lab phone.
set -euo pipefail
serial=${1:?pass the test handset serial}
case "$serial" in
	PHONE2|PHONE1) ;;
	*) echo "Unknown lab handset: $serial" >&2; exit 2 ;;
esac
adb -s "$serial" shell sh -s <<'ANDROID'
set -eu
keys="vibrate_on vibrate_when_ringing keyboard_vibration_enabled haptic_feedback_enabled
alarm_vibration_intensity haptic_feedback_intensity hardware_haptic_feedback_intensity
media_vibration_intensity notification_vibration_intensity ring_vibration_intensity"
if [ -n "$(getprop ro.build.version.oneui)" ]; then
	keys="$keys SEM_VIBRATION_FORCE_TOUCH_INTENSITY SEM_VIBRATION_NOTIFICATION_INTENSITY
	VIB_RECVCALL_MAGNITUDE VIB_FEEDBACK_MAGNITUDE dialing_keypad_vibrate navigation_gestures_vibrate"
fi
for k in $keys; do
	if [ "$(settings --user 0 get system "$k")" != 0 ]; then
		settings --user 0 put system "$k" 0
		[ "$(settings --user 0 get system "$k")" = 0 ] || exit 1
	fi
done
cmd vibrator_manager cancel
dumpsys vibrator_manager | grep -F 'vibrateOn = false'
ANDROID
