#!/bin/bash
# Replay only the decision before check_rom and ak_setup.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export K4_KEEP_TEST_ROOT=$tmp K4_KEEP_TESTMODE=1
{
    echo 'MODE=$1; getprop() { echo "$REV"; }; abort() { exit 9; }'
    sed -n '/^unpack$/,/^ui_print "Package: \$TITLE"$/p' update-binary | sed '1d;$d'
    echo 'exit 0'
} > "$tmp/decision"
failed=0
for shell in bash "${ABT:-$HOME/git/android/prebuilts/build-tools/linux-x86}/bin/sh"; do
    for mode in install ak restore akrestore; do
        for rev in 0 1 2 3 4 -1 ''; do
            want=0
            case "$mode:$rev" in install:[01]|ak:[01]) want=9;; esac
            got=0
            REV="$rev" "$shell" "$tmp/decision" "$mode" || got=$?
            if [ "$got" != "$want" ]; then failed=$((failed+1)); fi
        done
    done
done
echo "$failed of 56 revision decisions mismatched"
[ "$failed" = 0 ]
