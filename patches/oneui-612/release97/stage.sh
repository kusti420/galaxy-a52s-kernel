#!/bin/bash
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
lab=${LAB97:-$HOME/agents/kernel133/lab97}
ack=${ACK97:-$HOME/git/ack133}
tag=android16-6.12-2026-12_r5
sha=439adbc2667547fc4cdef2a47c90d85afaccb6c2
case $1 in plain|susfs) fl=$1;; *) exit 2;; esac
if ! git -C "$ack" rev-parse --verify "refs/tags/$tag^{commit}" >/dev/null 2>&1; then
 git -C "$ack" -c pack.threads=2 fetch --depth=1 --no-tags https://android.googlesource.com/kernel/common "refs/tags/${tag}:refs/tags/${tag}"
fi
test "$(git -C "$ack" rev-parse "refs/tags/$tag^{commit}")" = "$sha"
mkdir -p "$lab"; cd "$lab"
mkdir "$fl" "$fl/src"
s=$PWD/$fl/src
git -C "$ack" archive "$sha" | tar -xf - -C "$s"
if [[ $fl = susfs ]]; then
 bash "$dir/sus/apply.sh" "$s"
else
 patch --no-backup-if-mismatch -d "$s" -p1 --batch --forward --fuzz=0 <"$dir/base/0001-plain-base.patch"
fi
patch --no-backup-if-mismatch -d "$s" -p1 --batch --forward --fuzz=0 <"$dir/base/0002-$fl-reclaim-netlink.patch"
bash "$dir/series/apply.sh" "$s" | tee "$fl/series.log"
# r5 to r7 of the same Google branch (11eb79be566c), the base of the shipped Images
patch --no-backup-if-mismatch -d "$s" -p1 --batch --forward --fuzz=0 <"$dir/rebuild/delta/delta.patch"
if [[ $fl = susfs ]]; then python3 "$dir/sus/check.py" "$s/fs/proc/task_mmu.c"; fi
sha256sum "$dir/series/SHA256SUMS" >"$fl/series.ok"
