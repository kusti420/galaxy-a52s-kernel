# Kernel Images of the One UI 9 port, Linux 6.12.97

Both flavours (plain, susfs) are Google's `android16-6.12` branch at the December 2026 r7 state
(`11eb79be566c`), built from tag `android16-6.12-2026-12_r5` plus:

1. the base patch: `base/0001-plain-base.patch`, or `sus/0001-susfs-base.patch` with ReSukiSU
   `8770c7e324a2` and `sus/resukisu-8770c7e3-rules.patch`
2. `base/0002-FLAVOUR-reclaim-netlink.patch`
3. the patches of `series/SHA256SUMS`, in that order
4. `rebuild/delta/delta.patch`, Google's own r5 to r7 changes

    git init ack; git clone https://github.com/ReSukiSU/ReSukiSU.git resukisu   # full history: its version is the commit count
    export ACK97=$PWD/ack RESUKISU=$PWD/resukisu LAB97=$PWD/lab
    bash stage.sh susfs            # writes lab/susfs/src
    JOBS=8 bash build.sh susfs     # Image and modules in lab/susfs/out, configs are base/*.config

build.sh expects clang r547379, bindgen and rustc 1.82.0 at the paths written in it.

Modules: the Qualcomm ones from `bsp612/` with every patch in `bsp612/patches/soc-repo`, the others
from `drivers612/`. zram is the kernel's own driver with `rebuild/board/zram97.patch`, rndis_host
the kernel's own with `drivers612/samsung-oneui/usb_accessory/rndis-gki-parser.patch`. The plain
flavour loads KernelSU as a module, built by `drivers612/realboot/modules/resukisu`.

`wlan.ko`: `drivers612/conn/wlan/build.sh prepare` makes its source from the four trees pinned in
`SOURCES.lock` (`drivers612/conn/wlan/donors/`) and `drivers612/conn/wlan/patches/`; `build.sh` compiles it.

`a52sxq_dsp_boot.ko` is built with `-DA52_TUNABLES` and a table made from
`drivers612/busdcvs/busdcvs.conf` (one `{ "/sys/PATH", "VALUE" },` line per setting).
