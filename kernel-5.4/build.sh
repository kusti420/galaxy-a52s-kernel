#!/usr/bin/env bash
# Build the 5.4 kernel of K4_UN1CA from public sources:  ./build.sh [WORKDIR]      (KernelSU + SUSFS)
#                                              K4_KSU=0 ./build.sh [WORKDIR]      (without KernelSU)
# K4_TOOLCHAIN: an unpacked clang-r530567, K4_CACHE: where pinned downloads are kept. Both are fetched when missing.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); W=${1:-$HERE/work}
BASE=93b49d0ccd89ee2de118f34b5d51862d9c6cb2dd; URL=https://github.com/mna08072-cmyk/android_kernel_samsung_sm7325_a52s_5g
TREE=8d76569c9d7a4e253accc7717d67e79ff504f858   # git tree of the kernel source the ROM ships
[ -d "$W/.git" ] || { git init -q "$W"; git -C "$W" remote add origin "$URL"; }
cd "$W"
# the kernel source without its history; the second commit only gives k4_build.sh one config fragment
git cat-file -e "$BASE^{commit}" 2>/dev/null || git fetch -q --depth=1 origin "$BASE"
CONF=$(sed -n 's/^MAIN_COMMIT=//p' "$HERE/k4_build.sh")
git cat-file -e "$CONF^{commit}" 2>/dev/null || git fetch -q --depth=1 origin "$CONF"
git checkout -q -f --detach "$BASE"
git apply --index --whitespace=nowarn "$HERE/base-to-shipped.patch"
[ "$(git write-tree)" = "$TREE" ] || { echo "the patched source is not the shipped one" >&2; exit 1; }
git -c user.name=k4 -c user.email=k4@localhost commit -q --no-verify -m "K4_UN1CA 5.4 kernel source"
rm -rf k4-patches; cp -a "$HERE/k4-patches" k4-patches
sed -e "s/^SRC_COMMIT=.*/SRC_COMMIT=$(git rev-parse HEAD)/" \
    -e "/^\[ \"\$(git -C KernelSU rev-parse HEAD)\" = \"\$RESUK_PIN\" \]/a git -C KernelSU checkout -q -- . \&\& git -C KernelSU apply '$HERE/ksu-prune-54.patch'\\
# its version name comes from the newest tag; upstream has since deleted this one\\
git -C KernelSU tag -f v4.2.0-rc3 239e1e8871b8fcd51a6e5b3002e0ba522fdd99fb" "$HERE/k4_build.sh" > k4_build.sh
grep -q ksu-prune-54.patch k4_build.sh; chmod +x k4_build.sh
export K4_BACKPORTS=1 K4_CACHE=${K4_CACHE:-$W/../k4-cache}
./k4_build.sh
sha256sum out/arch/arm64/boot/Image
