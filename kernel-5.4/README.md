# Linux 5.4 for the Galaxy A52s 5G, as shipped in K4_UN1CA One UI 9

The 5.4 kernel the ROM installer offers next to 6.12. **It is bone-machine's kernel**; this folder holds what we changed on top.

## Base

- **[bone-machine's kernel for the A52s 5G](https://github.com/bone-machine/android_kernel_samsung_sm7325_a52s_5g)** by bone-machine:
  Samsung's A528NKSU4GXE1 source with changes from the Galaxy A73 5G (A736BXXUAFYE6, A736BXXUAGYJ1).
  [XDA thread](https://xdaforums.com/t/kernel-a528b-n-bone-machines-custom-android-kernel-with-kernelsu-next-v3-2-0-legacy-for-a52s-5g.4790917/)
- Used from the branch `resukisu-oneui` of [mna08072-cmyk's continuation](https://github.com/mna08072-cmyk/android_kernel_samsung_sm7325_a52s_5g)
  (Linux 5.4.302), commit [`93b49d0ccd89`](https://github.com/mna08072-cmyk/android_kernel_samsung_sm7325_a52s_5g/commit/93b49d0ccd89ee2de118f34b5d51862d9c6cb2dd).

## What is here

| File | Content |
|---|---|
| `base-to-shipped.patch` | every source change from that commit to ours, as one patch |
| `k4-patches/` | patches the build adds after it: Android 17 BPF and BTF support, USB webcam, battery pass-through, SUSFS |
| `ksu-prune-54.patch` | our change to the pinned KernelSU driver |
| `k4_build.sh`, `build.sh` | the build. `build.sh` fetches the base, applies everything and checks that the result is the shipped source |
| `CREDITS.tsv` | the 855 changes taken from Linux and Qualcomm: origin, commit, author, title |
| `OUR-CHANGES.txt` | titles of our own 57 changes, including corrections to fixes listed in `CREDITS.tsv` |
| `SOURCE` | the exact commits and trees |

## Build

    ./build.sh              # with KernelSU and SUSFS
    K4_KSU=0 ./build.sh     # without KernelSU

## Credits

- **bone-machine** and **mna08072-cmyk**: the kernel this is built on, the build scripts and the maintained SUSFS integration for it
- **Samsung** and **Qualcomm / CodeLinaro**: the device kernel and its drivers
- **The Linux kernel developers**: 827 fixes by 375 authors, each named in `CREDITS.tsv`
- **[ReSukiSU, now BakaSU](https://github.com/Baka-SU/BakaSU)**, built on KernelSU: root
- **[SUSFS](https://gitlab.com/simonpunk/susfs4ksu)** by simonpunk, 5.4 port from [JackA1ltman's NonGKI_Kernel_Build_2nd](https://github.com/JackA1ltman/NonGKI_Kernel_Build_2nd)
- **[NoMount](https://github.com/maxsteeel/nomount)** by maxsteeel, **[Baseband-guard](https://github.com/vc-teahouse/Baseband-guard)** by vc-teahouse
- **[WildKernels](https://github.com/WildKernels/kernel_patches)**: the Unicode path fix
- **Tomkun-desu**: the packaged clang-r530567 toolchain

A name missing or wrong? Open an issue and it is corrected.

## Licence

GPL-2.0, like the kernel it changes. Parts fetched by the build keep their own licence (NoMount: GPL-3.0, Baseband-guard: GPL-2.0).
