#!/bin/bash
# Build the WCN6750 Wi-Fi stack (wlan-platform + qcacld-3.0) against the 6.12 BSP.
# Usage: ./build.sh prepare | platform | qcacld | check | all (all = platform qcacld check)
#     (logs: out-*.log)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
P=$(cd "$HERE/../../.." && pwd)
K=$P/bsp612/kernel; O=$P/bsp612/out/lahaina; SOC=$P/bsp612/soc-repo
SOCSYM=$P/bsp612/soc-repo-staging/build/Module.symvers
LLVM=${ANDROID_TREE:-$HOME/android}/prebuilts/clang/host/linux-x86/clang-r547379/bin/
export KBUILD_BUILD_USER=android-build KBUILD_BUILD_HOST=localhost
WK=${WORK:-$HERE/work}; J=${J:-16}
# Samsung's 5.4 builds qcacld without debug and verbose level logging, the rx ring history, DP trace (a
# global lock per packet), rx hash debug, the register write history and power debug; the 6.12 profile
# turns all seven on. Command line values win over the profile and reach kbuild_defines.h.
# WLAN_DEBUG_LOG=1 keeps the profile's debug build (the check then expects it).
REL_LOG=(CONFIG_WLAN_LOG_DEBUG=n CONFIG_VERBOSE_DEBUG=n CONFIG_DEBUG_RX_RING_BUFFER=n
         CONFIG_DP_TRACE=n CONFIG_RX_HASH_DEBUG=n CONFIG_ENABLE_HAL_REG_WR_HISTORY=n CONFIG_WLAN_POWER_DEBUG=n)
[[ ${WLAN_DEBUG_LOG:-} != 1 ]] || REL_LOG=()

prepare() {  # rebuild work/ from donors/ + patches/ (WORK=<dir> to build elsewhere)
  rm -rf $WK; mkdir -p $WK/inc-net/net $WK/inc-net/soc/qcom
  for r in platform qcacld-3.0 qca-wifi-host-cmn fw-api; do cp -a $HERE/donors/$r $WK/$r; rm -rf $WK/$r/.git; done
  for p in $HERE/patches/platform-*.patch; do patch -s -p1 -d $WK/platform < $p || exit 1; done
  for p in $HERE/patches/qcacld-*.patch; do patch -s -p1 -d $WK/qcacld-3.0 < $p || exit 1; done
  for p in $HERE/patches/cmn-*.patch; do [ -e "$p" ] || continue; patch -s -p1 -d $WK/qca-wifi-host-cmn < $p || exit 1; done
  cp $HERE/patches/grep_defines_lahaina.h $WK/qcacld-3.0/configs/
  rm -rf $WK/qcacld-3.0/cmn; ln -s ../qca-wifi-host-cmn $WK/qcacld-3.0/cmn
  # qcacld includes the platform headers as <net/cnss2.h>, <soc/qcom/icnss2.h>
  for h in cnss2.h cnss_nl.h cnss_prealloc.h cnss_utils.h; do ln -s ../../platform/inc/$h $WK/inc-net/net/$h; done
  ln -s ../../../platform/inc/icnss2.h $WK/inc-net/soc/qcom/icnss2.h
  echo "prepared $WK"
}

platform() {
  cd $WK/platform
  make -C $K O=$O M=$PWD ARCH=arm64 LLVM=$LLVM \
    CONFIG_ICNSS2=m CONFIG_ICNSS2_QMI=y CONFIG_CNSS_UTILS=m CONFIG_CNSS_GENL=m \
    CONFIG_WCNSS_MEM_PRE_ALLOC=m CONFIG_CNSS_QMI_SVC=m CONFIG_CNSS_OUT_OF_TREE=y CONFIG_SEC_SS_CNSS_FEATURE_SYSFS=y \
    KBUILD_EXTRA_SYMBOLS=$SOCSYM \
    SOCINCLUDE="-I$SOC/include -I$SOC/include/uapi -I$SOC/arch/arm64/include" \
    KCFLAGS="-I$SOC/include -I$PWD/inc -I$PWD/cnss_utils -I$PWD/cnss2 -I$PWD/icnss2 -I$PWD/cnss_prealloc" \
    -j$J modules > $HERE/out-platform.log 2>&1 || { local rc=$?; echo "platform rc=$rc" >&2; return "$rc"; }
  grep -E " error:|ERROR|undefined" $HERE/out-platform.log | sort -u | head -20
  find . -name '*.ko'
}

qcacld() {
  cd $WK/qcacld-3.0
  [ -e cmn/qdf ] || { rm -rf cmn; ln -s ../qca-wifi-host-cmn cmn; }
  cat $SOCSYM $WK/platform/Module.symvers > $WK/wlan-extra.symvers
  make -C $K O=$O M=$PWD ARCH=arm64 LLVM=$LLVM \
    WLAN_ROOT=$PWD WLAN_PROFILE=lahaina_gki_qca6750 MODNAME=wlan BUILD_DIAG_VERSION=y "${REL_LOG[@]}" \
    CONFIG_QCA_CLD_WLAN=m DYNAMIC_SINGLE_CHIP=qca6750 CONFIG_WLAN_SAMSUNG_FEATURE=y CONFIG_QCA_WIFI_ISOC=0 CONFIG_QCA_WIFI_2_0=1 QCA_WIFI_FTM_NL80211=y \
    KBUILD_EXTRA_SYMBOLS=$WK/wlan-extra.symvers \
    KCFLAGS="-I$SOC/include -I$WK/platform/inc -I$WK/inc-net -include $PWD/configs/kbuild_defines.h -include $PWD/configs/config_to_feature.h -include $PWD/configs/grep_defines_lahaina.h -Wno-macro-redefined -DWLAN_OPEN_SOURCE -Wno-error=missing-prototypes -Wno-error=unused-variable -Wno-error=unused-but-set-variable" \
    -j$J modules > $HERE/out-qcacld.log 2>&1 || { local rc=$?; echo "qcacld rc=$rc" >&2; return "$rc"; }
  grep -E " error:|ERROR:|undefined" $HERE/out-qcacld.log | sort -u | head -30
  ls -la wlan.ko 2>&1
}

check() (  # every strong import must be exported by GKI, soc-repo or a sibling
  set -o pipefail
  local table ko miss info list
  local -a modules
  local tables=("$O/Module.symvers" "$SOCSYM" "$WK/platform/Module.symvers"
                "$WK/qcacld-3.0/Module.symvers")
  for table in "${tables[@]}"; do
    [[ -s "$table" ]] || { echo "missing or empty $table" >&2; return 1; }
  done
  export LC_ALL=C
  local h=$WK/qcacld-3.0/configs/kbuild_defines.h
  [[ -s $h ]] || { echo "missing $h" >&2; return 1; }
  local off; off=$(IFS='|'; echo "${REL_LOG[*]%=n}")
  if [[ ${WLAN_DEBUG_LOG:-} != 1 ]] &&
     grep -E "^#define ($off) " "$h" >&2; then
    echo "debug logging is compiled into wlan.ko" >&2; return 1
  fi
  awk '{ print $2 }' "${tables[@]}" | sort -u > "$WK/.exports" || return 1
  for ko in "$WK"/platform/cnss_utils/{cnss_utils,wlan_firmware_service}.ko \
            "$WK"/platform/{icnss2/icnss2,cnss_genl/cnss_nl,cnss_prealloc/cnss_prealloc}.ko \
            "$WK/qcacld-3.0/wlan.ko"; do
    [[ -s "$ko" ]] || { echo "missing module $ko" >&2; return 1; }
  done
  # Include optional platform modules as well as the required A52s set.
  list=$(mktemp "$WK/.module-list.XXXXXX") || return 1
  trap 'rm -f "$list"' EXIT
  find "$WK/platform" "$WK/qcacld-3.0" -name '*.ko' -print0 > "$list" || return 1
  mapfile -d '' -t modules < "$list" || return 1
  (( ${#modules[@]} >= 6 )) || return 1
  for ko in "${modules[@]}"; do
    miss=$("$LLVM/llvm-nm" -u "$ko" | awk '$1 == "U" {print $2}' |
           sort -u | comm -23 - "$WK/.exports") || return 1
    echo "$(basename "$ko"): unresolved: ${miss:-none}"
    [[ -z "$miss" ]] || return 1
    info=$("$LLVM/llvm-readelf" -p .modinfo "$ko") || return 1
    [[ $info == *vermagic=* ]] || { echo "missing vermagic in $ko" >&2; return 1; }
    printf '%s\n' "$info" | grep -E 'depends=|vermagic=' || return 1
  done
)
case "${1:-all}" in prepare) prepare;; platform) platform;; qcacld) qcacld;; check) check;; all) platform && qcacld && check;; esac
