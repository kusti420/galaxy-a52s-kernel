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
cp -a --reflink=auto "$donor/fw-api" "$work/"   # the TLV definitions, for test-blacklist-replace.py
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
python3 -B test-tx-cookie.py "$work"
python3 -B test-tpe-count.py "$work/qcacld-3.0"
python3 -B test-ap-lengths.py "$work"
python3 -B test-scan-lengths.py "$work"
python3 -B test-roam-lengths.py "$work"
python3 -B test-tdls-lengths.py "$work"
python3 -B test-roam-ie-lock.py "$work"
python3 -B test-fils-group-key.py "$work"
python3 -B test-fils-refused-connection.py "$work"
python3 -B test-refill-debt.py "$work"
python3 -B ../test-force-wake.py "$work"
python3 -B test-connect-lengths.py "$work"
python3 -B ../test-refill-pool.py "$work"
# Row tests of the ported fixes: each one is red on the driver before them.
python3 -B ../test-beacon-post-failure.py "$work"
python3 -B ../test-buffer-owners.py "$work"
python3 -B ../test-ce2-answer-deadline.py "$work"
python3 -B test-concurrent-resume-flush.py "$work"
python3 -B ../test-connect-scan-cancel.py "$work"
python3 -B ../test-connect-timers.py "$work"
python3 -B ../test-csa-suspend.py "$work"
python3 -B ../test-deauth-assoc-wait.py "$work"
python3 -B ../test-event-indices.py "$work"
python3 -B ../test-event-lengths.py "$work"
python3 -B ../test-failed-reassoc.py "$work"
python3 -B ../test-fisa-optional-diagnostics.py "$work"
python3 -B ../test-leftover-peers.py "$work"
python3 -B test-lock-refs.py "$work"
python3 -B ../test-pmksa-cache-evict.py "$work"
python3 -B ../test-pmksa-key-life.py "$work"
python3 -B test-position-lengths.py "$work"
python3 -B test-refused-runtime-suspend-flush.py "$work"
python3 -B test-refused-suspend-flush.py "$work"
python3 -B ../test-rejected-blocking-command.py "$work"
python3 -B ../test-resume-events.py "$work"
python3 -B ../test-resume-failure.py "$work"
python3 -B ../test-roam-pmksa-time.py "$work"
python3 -B ../test-roam-runtime-vote.py "$work"
python3 -B ../test-rx-flush-ownership.py "$work"
python3 -B ../test-sa-query-bssid.py "$work"
python3 -B ../test-sap-restart-lock.py "$work"
python3 -B ../test-secondary-channel.py "$work"
python3 -B ../test-shared-records.py "$work"
python3 -B test-suspend-credit.py "$work/qcacld-3.0/components/pmo/core/src/wlan_pmo_suspend_resume.c"
python3 -B ../test-suspend-vote.py "$work"
python3 -B test-tdls-peers.py "$work"
python3 -B ../test-tdls-wakelock.py "$work"
python3 -B test-tick-wrap.py "$common"
python3 -B ../test-tso-fin.py "$work"
python3 -B ../test-wmi-event-ownership.py "$work"
python3 -B ../test-wow-refusal.py "$work"
python3 -B ../test-zero-pmkid.py "$work"
python3 -B ../test-refused-suspend-state.py "$work"
python3 -B test-p2p-lengths.py "$work"
python3 -B ../test-tx-desc-lifetime.py "$work"
python3 -B ../test-tx-desc-release-owner.py "$work"
python3 -B ../test-delba-identity.py "$work"
python3 -B ../test-addba-after-delba.py "$work"
python3 -B ../test-channel-list-agreement.py "$work"
python3 -B ../test-fcc-channel-command.py "$work"
python3 -B ../test-roam-scan-channel-command.py "$work"
python3 -B ../test-roam-start-retry.py "$work"
python3 -B ../test-blacklist-replace.py "$work"
python3 -B ../test-chan-list-callers.py "$work"
