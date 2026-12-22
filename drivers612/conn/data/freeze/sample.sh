#!/system/bin/sh
# Stream to a host. Never change global tracing, interfaces, routes or power policy.
set -eu
set -o pipefail
n=${1:-20}
case "$n" in ''|*[!0-9]*) exit 2;; esac
[ "$n" -ge 3 ] && [ "$n" -le 2400 ] || exit 2
f=/sys/kernel/tracing/instances/kdata_$$
owned=0
mode=${2:-basic}
if mkdir "$f" 2>/dev/null; then
owned=1
cleanup() {
    cd /
    echo 0 >"$f/tracing_on" || return 1
    rmdir "$f"
}
trap 'cleanup || exit 2' EXIT
trap 'exit 2' HUP TERM INT
cd "$f"
echo 0 >tracing_on
echo 128 >buffer_size_kb
echo boot >trace_clock
grep -Fq '[boot]' trace_clock
echo 1 >events/dfc/dfc_qmi_tc/enable
if [ "$mode" = query ]; then
    echo 1 >events/dfc/dfc_query/enable
fi
echo 1 >tracing_on
echo TRACE
else
[ "$mode" != query ] || exit 2
echo NO_TRACE
fi
printf 'BEGIN %s %s %s\n' "$n" "$(uname -r)" "$(date +%s)"
i=0
while [ "$i" -lt "$n" ]; do
    read -r start unused </proc/uptime
    echo "S $i $start"
    # No addresses, identifiers, packet content or process names.
    awk '/^[ ]*rmnet_(data[0-9]+|ipa0):/ {sub(/:$/,"",$1);print "D",$1,$3,$11,$4,$5,$12,$13}' /proc/net/dev
    tc -s qdisc show | awk '
        /^qdisc / {d=""; if ($5 ~ /^rmnet_(data[0-9]+|ipa0)$/) {d=$5; kind=$2; handle=$3; parent=($6=="root"?"root":$7)}}
        d && $1=="backlog" {sub(/p$/,"",$3);print "Q",d,parent,$3,kind,handle; d=""}'
    read -r end unused </proc/uptime
    echo "E $end"
    i=$((i+1))
    if [ "$i" -lt "$n" ]; then sleep 0.65; fi
done
if [ "$owned" = 1 ]; then
echo 0 >tracing_on
grep -qx 1 events/dfc/dfc_qmi_tc/enable
if [ "$mode" = query ]; then
    grep -qx 1 events/dfc/dfc_query/enable
    echo QUERY
fi
# Verify all events were parsed and no per-CPU buffer overflowed.
for stats in per_cpu/cpu*/stats; do
    awk -F" " '/^entries:/ {n=$2;a++} /^(commit overrun|overrun|dropped events):/ {lost+=$NF;b++}
         END {if(a!=1 || b!=3 || lost)exit 2; split(FILENAME,path,"/");print "N",path[2],n}' "$stats"
done
awk '!/^#/ && NF {
    if ($0 ~ / [0-9]+[.][0-9]+: dfc_query: tx_id=[0-9]+ mux=[0-9]+ bearer=-?[0-9]+ result=-?[0-9]+ response=[01]$/) {
        print "T",$(NF-6),$(NF-4),$(NF-3),$(NF-2),$(NF-1),$NF; next
    }
    if (!sub(/^.*[ ]([0-9]+[.][0-9]+): dfc_qmi_tc: /,"&"))exit 2;
    print "F",$(NF-4),$(NF-2),$(NF-1),$NF}' trace
cd /
cleanup
trap - EXIT
fi
echo END
