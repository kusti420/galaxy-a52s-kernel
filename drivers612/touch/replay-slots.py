#!/usr/bin/env python3
"""Replay ten-slot touch streams using driver functions with kernel stubs.

Run from any directory. Optionally add the baseline touch/src directory
to compare valid input events byte for byte.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def extract(text, start):
    i = text.index(start)
    j = text.index("\n}", i)
    return text[i:text.index("\n", j + 1) + 1]


def run(source, work, malformed):
    common = (source / "sec_common_fn.c").read_text()
    stm = (source / "stm/stm_core.c").read_text()
    regs = (source / "stm/stm_reg.h").read_text()
    (work / "slot-types.h").write_text(
        "\n".join(re.findall(r"^#define STM_TS_TOUCHTYPE_[A-Z]+\s+\d+$", regs, re.M)) + "\n"
        + extract((source / "sec_input.h").read_text(), "struct sec_ts_coordinate {")
        + extract((source / "stm/stm_dev.h").read_text(), "struct stm_ts_event_coordinate {")
    )
    (work / "slot-driver.h").write_text(
        extract(common, "static void sec_input_coord_report(")
        + extract(common, "void sec_input_coord_event_fill_slot(")
        + extract(stm, "static void stm_ts_coord_parsing(")
        + extract(stm, "static void stm_ts_coordinate_event(")
    )
    program = work / "slots"
    subprocess.run([
        "clang", "-O1", "-funsigned-char", "-fsanitize=address,undefined",
        "-fno-sanitize-recover=all", "-I", work, "-o", program, HERE / "slot-replay.c"
    ], check=True)
    valid = subprocess.check_output([program, "0"])
    if not valid:
        raise RuntimeError("empty valid replay")
    if malformed:
        subprocess.run([program, "1"], check=True)
    return valid


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        candidate = run(HERE / "src", Path(tmp), True)
        if len(sys.argv) > 1:
            baseline = Path(sys.argv[1]).resolve()
            if baseline == HERE / "src":
                raise ValueError("expected separate baseline touch/src")
            control = run(baseline, Path(tmp), False)
            if candidate != control:
                raise RuntimeError("valid touch output changed")
            print("Identical valid records", len(candidate.splitlines()))
