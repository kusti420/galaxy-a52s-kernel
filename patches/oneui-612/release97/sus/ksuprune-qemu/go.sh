#!/bin/bash
# go.sh base|fix : grant test with /data on ramfs (page cache reads, as on f2fs/ext4)
set -euo pipefail
d=$HOME/agents/scratch-disk/k1222-ksuprune; S=$HOME/agents/kdata1222w/r20/qtest; r=$S/rd-$1
mkdir -p "$r"/{proc,dev,sys,data}
install -m 0755 "$d/ksuinit" "$r/ksuinit"; install -m 0644 "$d/kernelsu-$1.ko" "$r/kernelsu.ko"; install -m 0755 "$S/qinit" "$r/init"
(cd "$r" && find . | cpio -o -H newc -R 0:0 --quiet | gzip -1) >"$S/rd-$1.gz"
timeout 240 qemu-system-aarch64 -machine virt,virtualization=on,gic-version=3 -cpu cortex-a76 -smp 4 -m 4G -nic none -display none -serial stdio -monitor none -no-reboot \
  -kernel "$d/Image" -initrd "$S/rd-$1.gz" -append 'console=ttyAMA0 rdinit=/ksuinit printk.devkmsg=on loglevel=7 log_buf_len=8M panic=-1 kvm-arm.mode=none' </dev/null >"$S/$1.log" 2>&1 || true
echo "== $1"; grep -aE '@@|unusable|not removed|Kernel panic|Oops|BUG' "$S/$1.log" | cut -c1-160 | tail -50
