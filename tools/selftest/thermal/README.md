# Wired battery thermal policy on AArch64 QEMU

Run this opt-in regression test from the kernel repository root.

```sh
tools/selftest/thermal/run.py
```

The test runs the retained ARM64 production object at EL1. It needs Python 3.11+ with pyelftools, fdtget, nm, qemu-system-aarch64, the original Kbuild output and recorded Clang toolchain, and the rb115hv, rbou9i and rbou9is artifacts under drivers612/realboot/out. All build output goes to a temporary host directory. The test takes no device argument.

The runner pins both the input object and the shipping module by SHA-256. For seven functions it checks ELF machine and type, unique function symbol, expected byte length, section bounds and exact machine-code bytes. It prints each half-open byte range relative to its .text section. At link time the original object's relocations resolve its external services to fixture callbacks. Thresholds, debouncing, charging-current settings and voltage limits come from each variant's merged DT. The runner also checks absence of properties whose driver defaults the fixture uses. Update the artifact pins and reviewed boundary cases together when qualifying a different build.

The five case groups exercise cold, cool, warm and overheat transitions on the wired CDP path, hysteretic recovery, charging-mode requests around float and recharge voltage, and the USB overheat-limit fallback with the USB thermistor disabled. A separate count-two case describes pending-count behavior. The shipping count is one. Temperatures in the receipt are tenths of a degree Celsius.

The production routine receives temperatures, voltage and full-charge state as test inputs. Callbacks record the swelling voter's last request per channel, the abnormal-connector input-voltage request, requested status and health, event-mask updates and the MUIC hiccup request. Full-capacity limiting and low-power mode are off. The fixture accepts change-charging-mode and full-charge votes without simulating their arbitration. Hardware sensing, concurrent voters, workqueue delivery, charger registers, physical cutoff, recovery timing and cell heating are outside the measurement. Other unresolved production calls hit a named failure stub if reached.
