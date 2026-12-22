#!/bin/bash
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
cd "${1:?pass a fresh staged .97 source with reclaim-netlink already applied}"
grep -q '^SUBLEVEL = 97$' Makefile
(cd "$dir" && sha256sum --quiet -c SHA256SUMS)
while read -r line; do
    p=${line:66}
    echo "Applying $p"
    patch --no-backup-if-mismatch --batch --forward --fuzz=0 -p1 < "$dir/$p"
done < "$dir/SHA256SUMS"
for f in fs/exfat/super.c fs/fat/inode.c; do
    grep -q 'nofs = memalloc_nofs_save();' "$f"
    grep -q 'memalloc_nofs_restore(nofs);' "$f"
done
