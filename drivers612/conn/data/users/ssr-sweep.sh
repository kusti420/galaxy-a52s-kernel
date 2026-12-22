#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
D=src/dataipa/drivers/platform/msm/ipa/ipa_v3
python3 -B users/q6log.py --selftest
for rev in 5b11de3a 265acd66 b55a1182 5b70a6dd a2ebb797; do
 echo "$rev"
 rc=0
 out=$(python3 -B users/proxy-test.py "$HOME/agents/kdata231/compile/$(git rev-parse "$rev")/drivers612/conn/data/$D") || rc=$?
 echo "$out"
 test "$rc" = 1
 test "$(grep -c "^FAIL shutdown during" <<<"$out")" -eq 2
 if [[ $rev != a2ebb797 ]]; then test "$(grep -c '^FAIL warm' <<<"$out")" -eq 8; else test "$(grep -c "^FAIL warm" <<<"$out")" -eq 2; fi
done
tmp=$(mktemp ./users/old.XXXXXX)
trap 'rm -f "$tmp"' EXIT
git show "16dd05fb:drivers612/conn/data/$D/rmnet_ipa.c" > "$tmp"
rc=0
out=$(python3 -B users/proxy-test.py "$D" "$tmp") || rc=$?
echo "$out"
test "$rc" = 1
test "$(grep -c "^FAIL stale" <<<"$out")" -eq 3
python3 -B users/proxy-test.py "$D"
