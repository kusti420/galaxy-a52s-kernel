#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
q=src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c
for rev in 5b11de3a 265acd66 b55a1182; do
  file="$HOME/agents/kdata231/compile/$(git rev-parse "$rev")/drivers612/conn/data/$q"
  git show "$rev:drivers612/conn/data/$q" | cmp - "$file"
  rc=0
  result=$(python3 -B test-q6.py "$file") || rc=$?
  echo "$result"
  [[ $rc == 1 && ${result##*$'\n'} == 'TOTAL 66 cases, 23 failed, 14 panic, 9 false-ready, 0 reentry-failure' ]]
done
python3 -B test-q6.py "$q"
