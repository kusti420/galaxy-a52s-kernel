#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
rc=0
out=$(python3 -B users/test-ind.py) || rc=$?
echo "$out"
[[ $rc == 1 && ${out##*$'\n'} == 'TOTAL 28 failed 20 during worker-fail stop redirect disconnect replace stop-late bye reset bye-new reset-new late-disconnect late-bye late-reset old-disconnect old-bye encode-reset encode-bye encode-disconnect encode-register' ]]
python3 -B users/test-ind.py src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c
