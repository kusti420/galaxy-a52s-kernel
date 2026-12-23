#!/bin/bash
set -euo pipefail
d=$(cd "$(dirname "$0")" && pwd)
cd "${1:?pass fresh 6.12.97 source tree}"
grep -qx 'SUBLEVEL = 97' Makefile
test ! -e KernelSU
patch -p1 --dry-run --batch --forward --fuzz=0 <"$d/0001-susfs-base.patch"
git clone -q --no-checkout "${RESUKISU:-$HOME/git/a52sxq-mainline/donors/ReSukiSU}" KernelSU
git -C KernelSU checkout -q 8770c7e324a22895703c4916b8a16520e0b81c79
test "$(git -C KernelSU rev-list --count HEAD)" = 4503
patch -d KernelSU -p1 --batch --forward --fuzz=0 <"$d/resukisu-8770c7e3-rules.patch"
patch -d KernelSU -p1 --batch --forward --fuzz=0 --no-backup-if-mismatch <"$d/resukisu-8770c7e3-ksuprune.patch"
patch -p1 --batch --forward --fuzz=0 --no-backup-if-mismatch <"$d/0001-susfs-base.patch"
patch -p1 --batch --forward --fuzz=0 --no-backup-if-mismatch <"$d/0002-susfs-open-redirect-walk.patch"
ln -s ../KernelSU/kernel drivers/kernelsu
test -f drivers/kernelsu/Kconfig
