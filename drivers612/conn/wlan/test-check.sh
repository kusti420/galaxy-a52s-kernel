#!/bin/bash
# Exercise the check command in an isolated BSP layout with tiny ELF objects.
set -eu
unset WORK
here=$(cd "$(dirname "$0")" && pwd)
root=$(mktemp -d "$HOME/agents/wlan-check.XXXXXX")
trap 'rm -rf "$root"' EXIT
dir=$root/drivers612/conn/wlan
wk=$dir/work
mkdir -p "$dir" "$wk"/{platform,qcacld-3.0}
cp "$here/build.sh" "$dir"
expect() {
  local rc=0
  bash "$dir/build.sh" check >"$root/log" 2>&1 || rc=$?
  if [[ $rc != "$1" ]] || ! grep -Fq "$2" "$root/log"; then
    cat "$root/log"
    echo "Expected rc=$1 with $2, got $rc" >&2
    exit 1
  fi
}
gki=$root/bsp612/out/lahaina/Module.symvers
for f in "$gki" "$root/bsp612/soc-repo-staging/build/Module.symvers" \
         "$wk/platform/Module.symvers" "$wk/qcacld-3.0/Module.symvers"; do
  mkdir -p "$(dirname "$f")"
  printf '0x00000000\tunused\tvmlinux\tEXPORT_SYMBOL\t\n' >"$f"
done
cp "$gki" "$root/base"
printf '0x00000000\tneeded\tvmlinux\tEXPORT_SYMBOL\t\n' >>"$gki"
# check() reads the header Kbuild generated: a release one has none of the debug options.
mkdir -p "$wk/qcacld-3.0/configs"
echo '#define CONFIG_QCA_CLD_WLAN 1' >"$wk/qcacld-3.0/configs/kbuild_defines.h"
expect 1 'missing module'
clang --target=aarch64-linux-gnu -c -x c -o "$root/example" - <<'C'
__attribute__((section(".modinfo"))) const char version[] = "vermagic=6.12.81";
extern void needed(void);
void init(void) { needed(); }
C
for mod in platform/{cnss_utils/{cnss_utils,wlan_firmware_service},icnss2/icnss2,cnss_genl/cnss_nl,cnss_prealloc/cnss_prealloc} qcacld-3.0/wlan; do
  mkdir -p "$wk/$(dirname "$mod")"
  cp "$root/example" "$wk/$mod.ko"
done
expect 0 'wlan.ko: unresolved: none'
mv "$gki" "$root/saved"
expect 1 'Module.symvers'
cp "$root/base" "$gki"
expect 1 'unresolved: needed'
mv "$root/saved" "$gki"
echo invalid >"$wk/qcacld-3.0/wlan.ko"
expect 1 'wlan.ko'
rm "$wk/qcacld-3.0/wlan.ko"
expect 1 'missing module'
cp "$root/example" "$wk/qcacld-3.0/wlan.ko"
expect 0 'wlan.ko: unresolved: none'
echo invalid >"$wk/platform/extra.ko"
expect 1 'extra.ko'
rm "$wk/platform/extra.ko"
expect 0 'wlan.ko: unresolved: none'
echo 'WLAN module checks passed'
