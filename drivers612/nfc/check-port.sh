#!/bin/sh
# Replay the Samsung source import without writing into the developer's tree.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -R Kbuild patches port.sh "$tmp/"
SRC="$PWD/orig" sh "$tmp/port.sh" nobuild
for f in Kbuild sec_nfc.c sec_nfc.h nfc_wakelock.h nfc_logger/nfc_logger.c nfc_logger/nfc_logger.h; do
    cmp "src/$f" "$tmp/src/$f"
done

python3 -B test-wake.py "$tmp/src/sec_nfc.c"
