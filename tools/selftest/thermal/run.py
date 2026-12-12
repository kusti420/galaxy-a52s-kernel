#!/usr/bin/env python3
"""Exercise the rb115hv and One UI .197 wired battery thermal policy on QEMU virt."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from elftools.elf.elffile import ELFFile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
COMMON = REPO / "drivers612/power/src/battery/common"
THERMAL_OBJECT = COMMON / "sec_battery_thermal.o"
OBJECT_SHA256 = "e67ce44513b04506b2444f6c14cee9266a2d965e5147d906dd26fde2db845604"
MODULE_SHA256 = "3c209d82f8efc440507af7418fdc5fb5069e6ca46b9c1c14e6299b89f69a8d9b"
VARIANTS = ("rb115hv", "rbou9i", "rbou9is")

# Symbol byte counts in the retained .o and all three .ko files. Relocations in
# the ET_REL inputs are covered by the whole-file hashes above.
SYMBOL_SIZES = {
    "sec_bat_set_threshold": 344,
    "sec_bat_thermal_check": 4216,
    "sec_bat_thermal_charging_health": 64,
    "sec_bat_thermal_charging_status": 132,
    "sec_usb_thm_overheatlimit": 336,
    "sec_bat_thermal_warm_wc_fod": 4,
    "sec_usb_temp_gap_check": 272,
}
BATTERY_NODE = "/samsung_mobile_device/battery"
CABLE_NODE = "/samsung_mobile_device/cable-info"
BATTERY_PROPERTIES = (
    "wire_cold_cool3_thresh", "wire_cool3_cool2_thresh", "wire_cool2_cool1_thresh",
    "wire_cool1_normal_thresh", "wire_normal_warm_thresh", "wire_warm_overheat_thresh",
    "temp_check_count", "temp_check_type", "usb_temp_check_type",
    "overheatlimit_threshold", "overheatlimit_recovery",
    "wire_cool1_current", "wire_cool2_current", "wire_cool3_current",
    "wire_warm_current", "high_temp_float", "low_temp_float", "swelling_high_rechg_voltage",
)
ABSENT_PROPERTIES = (
    "usb_protection", "support_usb_conn_check", "chgen_over_swell_rechg_vol",
    "buck_recovery_margin", "low_temp_cool3_float",
)


def checked_output(*args):
    return subprocess.check_output(args, text=True).strip()


@dataclass
class Function:
    section: str
    offset: int
    data: bytes

    def span(self):
        return f"{self.section}[0x{self.offset:x},0x{self.offset + len(self.data):x})"


def verified_functions(path, expected_hash):
    with path.open("rb") as stream:
        actual_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual_hash != expected_hash:
            raise ValueError(f"{path}: expected SHA-256 {expected_hash}, found {actual_hash}")
        stream.seek(0)
        elf = ELFFile(stream)
        if elf["e_type"] != "ET_REL" or elf["e_machine"] != "EM_AARCH64":
            raise ValueError(f"{path}: expected relocatable AArch64 ELF")
        table = elf.get_section_by_name(".symtab")
        if table is None:
            raise ValueError(f"{path}: missing symbol table")
        functions = {}
        for name, length in SYMBOL_SIZES.items():
            matches = table.get_symbol_by_name(name) or []
            if len(matches) != 1:
                raise ValueError(f"{path}: expected one symbol named {name}, found {len(matches)}")
            symbol = matches[0]
            index = symbol["st_shndx"]
            if symbol["st_info"]["type"] != "STT_FUNC" or not isinstance(index, int):
                raise ValueError(f"{path}: {name} has no defined function body")
            section = elf.get_section(index)
            start = symbol["st_value"]
            end = start + length
            if section.name != ".text" or symbol["st_size"] != length or end > section.data_size:
                raise ValueError(f"{path}: invalid section, length, or bounds for {name}")
            data = section.data()[start:end]
            if len(data) != length:
                raise ValueError(f"{path}: truncated bytes for {name}")
            functions[name] = Function(section.name, start, data)
        return functions


def dt_values(tree):
    names = checked_output("fdtget", "-p", tree, BATTERY_NODE).splitlines()
    for name in ABSENT_PROPERTIES:
        if f"battery,{name}" in names:
            raise ValueError(f"{tree}: fixture assumes absent battery,{name}")
    values = {}
    for key in BATTERY_PROPERTIES:
        values[key] = int(checked_output("fdtget", "-t", "i", tree, BATTERY_NODE, f"battery,{key}"))
    values["full_check_current_2nd"] = int(checked_output(
        "fdtget", "-t", "i", tree, CABLE_NODE, "full_check_current_2nd"))
    return values


def check_builds():
    reference = verified_functions(THERMAL_OBJECT, OBJECT_SHA256)
    first_values = None
    for variant in VARIANTS:
        work = REPO / "drivers612/realboot/out" / variant / "work"
        shipped = verified_functions(work / "plan/first/sec-battery.ko", MODULE_SHA256)
        for name, body in reference.items():
            if body.data != shipped[name].data:
                raise ValueError(f"{variant}: shipping {name} differs from test input")
            print(f"{variant} {name} object={body.span()} module={shipped[name].span()} "
                  f"bytes={len(body.data)}")
        values = dt_values(work / "merged-by-abl.dtb")
        if first_values is None:
            first_values = values
        elif first_values != values:
            raise ValueError(f"{variant}: production device-tree inputs differ from {VARIANTS[0]}")
    return first_values


def fail_unexpected_calls(directory, test_object):
    # Link every production external. Give each unused dependency a diagnostic
    # stub so an unexpected call fails the guest instead of silently succeeding.
    defined = checked_output("nm", "--defined-only", test_object).splitlines()
    defined_names = {line.split()[-1] for line in defined}
    undefined = checked_output("nm", "-u", THERMAL_OBJECT).splitlines()
    external_names = {line.split()[-1] for line in undefined}
    source = directory / "unexpected.S"
    with source.open("w") as assembly:
        for index, name in enumerate(sorted(external_names - defined_names)):
            assembly.write(f""".text
.global {name}
{name}:
    ldr x0, =message_{index}
    bl say
    mov x0, #2
    b finish
.section .rodata
message_{index}: .asciz "Unexpected call: {name}\\n"
""")
    return source


def build_guest(directory, values):
    header = directory / "values.h"
    header.write_text("".join(f"#define DT_{name} {value}\n" for name, value in values.items()))
    # Keep the actual target ABI, preprocessor defines and header search paths
    # for struct sec_battery_info and the vote interfaces.
    record = (COMMON / ".sec_battery_thermal.o.cmd").read_text().splitlines()[0]
    command = shlex.split(record.split(" := ", 1)[1])
    clang = Path(command[0])
    flags = [value for value in command[1:command.index("-c")] if not value.startswith("-Wp,-MMD,")]
    cases = directory / "cases.o"
    subprocess.run([clang, *flags, "-I", COMMON, "-I", directory, "-c", HERE / "cases.c", "-o", cases],
                   cwd=REPO / "bsp612/out/lahaina", check=True)
    objects = [cases, THERMAL_OBJECT]
    for source in (HERE / "entry.S", fail_unexpected_calls(directory, cases)):
        output = directory / source.with_suffix(".o").name
        subprocess.run([clang, "--target=aarch64-linux-gnu", "-c", source, "-o", output], check=True)
        objects.append(output)
    guest = directory / "test.elf"
    subprocess.run([clang.with_name("ld.lld"), "-T", HERE / "link.ld", "-o", guest, *objects], check=True)
    return guest


def main():
    values = check_builds()
    print("Device tree:", values, flush=True)
    with tempfile.TemporaryDirectory(prefix="a52s-thermal-") as tmp:
        guest = build_guest(Path(tmp), values)
        subprocess.run([
            "qemu-system-aarch64", "-M", "virt,virtualization=off", "-cpu", "cortex-a72",
            "-nographic", "-monitor", "none", "-serial", "none", "-semihosting-config",
            "enable=on,target=native", "-kernel", guest,
        ], check=True, timeout=12)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Thermal regression test failed: {error}")
