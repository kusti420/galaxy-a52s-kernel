#!/usr/bin/env bash
# Run the shipping shell fragments against ordinary synthetic files in an empty root.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/sys/class/block" "$work/stubs"
names=(modemst1 modemst2 fsg fsc)
for i in "${!names[@]}"; do
    dev=sda$((i + 1))
    mkdir -p "$work/sys/class/block/$dev"
    echo 8 > "$work/sys/class/block/$dev/size"
    printf 'PARTNAME=%s\nDEVNAME=%s\n' "${names[i]}" "$dev" > "$work/sys/class/block/$dev/uevent"
done
cat > "$work/stubs/efsdump" <<'STUB'
#!/bin/sh
if [ "$1" = verify ]; then
    echo synthetic-sensitive-stdout
    case "$scenario" in
      mismatch) exit 2;;
      readerror) echo "fixture: Input/output error" >&2; exit 1;;
      *) exit 0;;
    esac
fi
[ "$(stat -c %a /tmp/efs)" = 700 ] && [ "$(stat -c %a /tmp/efs-rw)" = 700 ] || exit 20
echo synthetic-sensitive-stdout
if [ "$scenario" = capture ]; then echo 'fixture: Input/output error' >&2; exit 5; fi
for f in modem_fs1 modem_fs2 modem_fsg modem_fsc; do printf 'synthetic-%s\n' "$f" > "$2/$f"; done
STUB
chmod +x "$work/stubs/efsdump"
cat > "$work/run" <<'STUB'
log() { echo "$*"; }
info() { echo "$*"; }
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; }
dmesg() { :; }
usleep() { j=600; }
mkdir() {
    if [ "$scenario" = mkdir ]; then echo 'fixture: Permission denied' >&2; return 1; fi
    command mkdir "$@"
}
stat() {
    case "$scenario:$*" in
      wrongfs:*'/tmp') echo 'ef53 99999 4096';;
      space:*'/tmp') echo '1021994 7 4096';;
      *) command stat "$@";;
    esac
}
cat() {
    case "$scenario:$1" in
      oversize:/sys/class/block/sda1/size) echo 131073;;
      overbudget:/sys/class/block/sd*/size) echo 60000;;
      *) command cat "$@";;
    esac
}
[ "$scenario" != existing ] || command mkdir -m 700 /tmp/efs
cp() {
    case "$scenario:$1" in
      copy:/tmp/efs/modem_fs2) printf x > "$2"; echo 'fixture: No space left on device' >&2; return 1;;
      truncate:/tmp/efs/modem_fs2) printf x > "$2"; return 0;;
    esac
    command cp "$@"
}
nsenter() {
    [ "$1 $2 $3 $4" = "-t 1 -m --" ] && [ "$5" = "$HELPER_ROOT/lib/ld-musl-aarch64.so.1" ] &&
        [ "$6" = "$HELPER_ROOT/bin/busybox" ] && [ "${11}" = "$HELPER_ROOT" ] &&
        [ "${12}" = "/dev/.a52efs/loop$idx" ] && [ "${13}" = "$((idx * 8))" ] &&
        [ "${14}" = "/tmp/efs-rw/$f" ] && [ "${15}" = "/dev/block/$dev" ] || return 42
    echo "bound $p loop$idx"
}
HELPER_ROOT=/proc/$$/root
STUB
sed -n '/( E=\/tmp\/efs;/,/rmt_storage start line(s) in dmesg before this one)/p' "$here/helper2-rh.sh" |
    sed '$s/) \&$/)/' >> "$work/run"
sed -n '/if \[ -e \/tmp\/rh-efs-baseline \]; then/,/bytes changed by the modem/{p; /bytes changed by the modem/{n;p;}}' "$here/rh-checks.sh" >> "$work/run"
echo '[ ! -e /tmp/rh-efs-ok ] || echo complete-marker' >> "$work/run"
for scenario in success mkdir existing wrongfs space oversize overbudget capture copy truncate mismatch readerror; do
    result=$(bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin \
        --symlink usr/lib /lib --symlink usr/lib /lib64 --dev /dev --tmpfs /tmp \
        --ro-bind "$work/sys" /sys --ro-bind "$work/stubs" /a52/rh --ro-bind "$work/run" /run-test \
        --setenv scenario "$scenario" /bin/sh /run-test)
    if [[ $result == *synthetic-sensitive-stdout* ]]; then exit 1; fi
    case "$scenario" in
      mismatch)
        grep -q '^FAIL efs: physical partition and pristine RAM copy differ$' <<< "$result";;
      readerror)
        grep -q '^FAIL efs: physical verification (exit 1): fixture: Input/output error$' <<< "$result";;
      success)
        grep -q '4 of 4 partitions' <<< "$result"
        grep -q '^complete-marker$' <<< "$result"
        grep -q '^PASS efs: all 4 partitions unchanged$' <<< "$result";;
      mkdir|existing|wrongfs|space|oversize|overbudget|capture)
        case "$scenario" in
          mkdir) reason='create fresh RAM directories (exit 1): fixture: Permission denied';;
          existing) reason='create fresh RAM directories (exit 1):';;
          wrongfs) reason='helper /tmp is not tmpfs';;
          space) reason='insufficient tmpfs space for both copies';;
          oversize) reason='modemst1 exceeds 64 MiB';;
          overbudget) reason='EFS copy exceeds 96 MiB';;
          capture) reason='capture pristine RAM copies (exit 5): fixture: Input/output error';;
        esac
        grep -Fq "$reason" <<< "$result"
        grep -q '0 of 4 partitions' <<< "$result"
        grep -q 'physical partition verification skipped' <<< "$result"
        [[ $result != *'bound '* && $result != *complete-marker* ]];;
      copy|truncate)
        if [[ $scenario == copy ]]; then
            grep -q 'copy to writable RAM (exit 1): fixture: No space left on device' <<< "$result"
        else
            grep -q 'compare writable RAM copy (exit 1)' <<< "$result"
        fi
        grep -q '3 of 4 partitions' <<< "$result"
        grep -q 'bound fsg loop242' <<< "$result"
        grep -q '^PASS efs: all 4 partitions unchanged$' <<< "$result"
        [[ $result != *'bound modemst2 '* && $result != *complete-marker* ]];;
    esac
    echo "$scenario PASS"
done
