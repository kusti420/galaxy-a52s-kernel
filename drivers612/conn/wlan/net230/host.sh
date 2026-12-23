#!/bin/bash
# Replay the complete patch stack on disposable copies of donor sources.
set -euo pipefail
cd "$(dirname "$0")"
root=$(git rev-parse --show-toplevel)
donor=$(realpath "${1:-../donors}")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
work=$tmp/drivers612/conn/wlan/work
mkdir -p "$work"
for name in platform qcacld-3.0 qca-wifi-host-cmn; do
    cp -a --reflink=auto "$donor/$name" "$work/"
done
common=$work/qca-wifi-host-cmn
icnss=$work/platform/icnss2
for series in platform qcacld cmn; do
    case $series in
        platform) dir=$work/platform;;
        qcacld) dir=$work/qcacld-3.0;;
        cmn) dir=$common;;
    esac
    for p in ../patches/"$series"-*.patch; do
        patch --batch --forward --fuzz=0 -p1 -d "$dir" < "$p"
    done
done
for t in drain htc; do
    python3 -B "$root/patches/oneui-612/lts/test-wlan-$t.py" "$tmp"
done
python3 -B test-rx-lifetime.py "$work/qcacld-3.0/core/dp/txrx3.0/dp_rx_thread.c"
python3 -B test-txrx-suspend.py "$work/qcacld-3.0/core/dp/txrx3.0/dp_txrx.h"
python3 -B slot_test.py "$icnss"
python3 -B test-down.py "$icnss"
python3 -B test-host-ssr.py "$icnss"
python3 -B hal-test.py "$common" "$icnss/main.c"
python3 -B test-htc-put.py "$common/htc/htc_send.c"
python3 -B test-htc-map.py "$common/htc/htc_send.c"
python3 -B test-hal-init.py "$common/hal/wifi3.0/hal_srng.c"
python3 -B test-tdls-time.py "$work/qcacld-3.0/core/wma/src/wma_data.c"
python3 -B test-preauth-time.py "$work/qcacld-3.0"
# The complete series is already applied in work.
python3 -B test-pbc-time.py --before "$work"
python3 -B test-tso-tail.py "$common/dp/wifi3.0/dp_tx.c"
python3 -B test-bar.py "$common/dp/wifi3.0"
python3 -B test-peer-snapshot.py "$common/dp/wifi3.0"
python3 -B test-tx-stall.py "$common"
python3 -B test-tpe-count.py "$work/qcacld-3.0"
