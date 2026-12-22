#!/bin/sh
# Replay both 5.4 ports without touching a developer's source or build outputs.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/fingerprint"
cp -R fingerprint/patches fingerprint/Kbuild fingerprint/port.sh "$work/fingerprint/"
SRC="$PWD/fingerprint/orig" "$work/fingerprint/port.sh" nobuild
cp -R touch/orig "$work/touch"
patch --batch --fuzz=0 -s -d "$work/touch" -p1 < touch/port-5.4-to-6.12.patch

# Only compare ported sources. The touch Kbuild and include/ are separate inputs.
mkdir -p "$work/expected/fingerprint" "$work/expected/touch/stm"
for file in fingerprint/src/Kbuild fingerprint/src/*.[ch] touch/src/*.[ch] touch/src/stm/*.[ch]; do
    case "$file" in *.mod.c) continue ;; esac
    cp "$file" "$work/expected/${file%%/*}/${file#*/src/}"
done
status=0
diff -qr "$work/expected/fingerprint" "$work/fingerprint/src" || status=1
diff -qr "$work/expected/touch" "$work/touch" || status=1
exit "$status"
