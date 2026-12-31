#!/bin/bash
# test-dt-bcl-modem.sh MERGED_DTB [FIX]: after dt-fix.sh no battery-alarm zone may limit the modem, and nothing else changes.
set -u
H=$(cd "$(dirname "$0")" && pwd); IN=${1:?merged dtb}; FIX=${2:-$H/dt-fix.sh}
T=$(mktemp -d); trap 'rm -f "$T"/*; rmdir "$T"' EXIT
fail() { echo "FAIL dt bcl-modem: $1" >&2; exit 1; }
maps() { # zone/map target-node lower upper, for all zones
	local z m c t
	for z in $(fdtget -l "$1" /soc/thermal-zones); do
		for m in $(fdtget -l "$1" /soc/thermal-zones/$z/cooling-maps 2>/dev/null); do
			c=$(fdtget -tu "$1" /soc/thermal-zones/$z/cooling-maps/$m cooling-device); echo "$z/$m $c"
		done
	done; }
modem=" $(for t in $(fdtget -l "$IN" /soc/qmi-tmd-devices/modem); do fdtget -tu "$IN" /soc/qmi-tmd-devices/modem/$t phandle 2>/dev/null; done | tr '\n' ' ') "
[ "$(echo $modem | wc -w)" -gt 5 ] || fail "modem cooling devices not found"
cp "$IN" "$T/a.dtb"; "$FIX" "$T/a.dtb" > "$T/log" || { cat "$T/log" >&2; fail "dt-fix.sh failed"; }
maps "$IN" > "$T/before"; maps "$T/a.dtb" > "$T/after"
n=0; while read -r name ph _; do
	case $name in pm8350c-bcl-*) case "$modem" in *" $ph "*) echo "  $name still limits the modem" >&2; n=$((n + 1)) ;; esac ;; esac
done < "$T/after"
[ $n = 0 ] || fail "$n battery-alarm maps on the modem"
cut -d' ' -f1 "$T/before" | sort > "$T/b"; cut -d' ' -f1 "$T/after" | sort > "$T/a"
[ "$(comm -13 "$T/b" "$T/a" | wc -l)" = 0 ] || fail "maps added"
comm -23 "$T/b" "$T/a" | grep -vE '^pm8350c-bcl-lvl[01]/vph_modem[012]$' && fail "other maps removed"
n=0; while read -r name ph _; do case "$modem" in *" $ph "*) n=$((n + 1)) ;; esac; done < "$T/after"
[ $n -ge 4 ] || fail "modem over-temperature maps lost ($n left)"
grep -q '^pm8350c-bcl-lvl1/vph_gpu$' "$T/a" || fail "GPU limit lost"
cp "$T/a.dtb" "$T/c.dtb"; "$FIX" "$T/c.dtb" >/dev/null && cmp -s "$T/a.dtb" "$T/c.dtb" || fail "not idempotent"
echo "PASS dt bcl-modem: $(wc -l < "$T/before") maps before, $(wc -l < "$T/after") after"
