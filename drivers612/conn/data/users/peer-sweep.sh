#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
for rev in 5b11de3a 265acd66 4441ac05; do
    rc=0
    out=$(python3 -B users/test-peer.py "$rev") || rc=$?
    echo "$rev" "$out"
    [[ $rc == 1 && ${out##*$'\n'} == '12/18 failing' ]]
done
python3 -B users/test-peer.py src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c
rc=0
out=$(python3 -B users/test-peer-send.py 4441ac05) || rc=$?
echo "$out"
[[ $rc == 1 && ${out##*$'\n'} == '5/7 failing' ]]
python3 -B users/test-peer-send.py
