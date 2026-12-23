#!/bin/bash
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
cd "${LAB97:-$HOME/agents/kernel133/lab97}"
case $1 in plain|susfs) fl=$1;; *) exit 2;; esac
s=$PWD/$fl/src; o=$PWD/$fl/out
grep -qx 'SUBLEVEL = 97' "$s/Makefile"
[[ ${JOBS:?} =~ ^[1-9][0-9]*$ ]]
mkdir -p "$o"
seed=$dir/base/$fl.config
if [[ ! -s $o/.config ]]; then cp "$seed" "$o/.config"; fi
a=${ANDROID_PREBUILTS:-${ANDROID_TREE:-$HOME/git/android}/prebuilts}
[ -d "$a/clang" ] || { echo "no Android prebuilts in $a: set ANDROID_TREE" >&2; exit 1; }
c=$a/clang/host/linux-x86/clang-r547379
r=$HOME/.rustup/toolchains/1.82.0-x86_64-unknown-linux-gnu/bin/rustc
export KBUILD_GENDWARFKSYMS_STABLE=1 KBUILD_BUILD_USER=android-build KBUILD_BUILD_HOST=localhost LIBCLANG_PATH=$c/lib
m=(make -C "$s" -j"$JOBS" ARCH=arm64 O="$o" LLVM="$c/bin/" RUSTC="$r" HOSTRUSTC="$r" BINDGEN="$a/clang-tools/linux-x86/bin/bindgen" KERNELRELEASE=6.12.97-4k-g11eb79be566c KBUILD_GENDWARFKSYMS_STABLE=1)
"${m[@]}" olddefconfig
"$s/scripts/diffconfig" "$seed" "$o/.config" | tee "$fl/config.diff"
[[ ${2:-} != config ]] || exit 0
test -s "$fl/series.ok"
grep -qx CONFIG_ARM64_ERRATUM_4118414=y "$o/.config"
test "$(cut -d" " -f1 "$fl/series.ok")" = "$(sha256sum "$dir/series/SHA256SUMS" | cut -d" " -f1)"
echo 0 > "$o/.version"
"${m[@]}" Image modules >"$fl/build.log" 2>&1 || { tail -45 "$fl/build.log"; exit 1; }
sha256sum "$o/arch/arm64/boot/Image" "$o/Module.symvers" "$o/vmlinux.symvers"
