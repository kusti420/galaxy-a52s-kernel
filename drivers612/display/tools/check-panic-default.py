#!/usr/bin/env python3
"""Run the real panic default from sde_dbg_init() and the real panic gate on the host.

A silent or TE-less replacement panel ends in SDE_DBG_DUMP(..., "panic"). The
phone must survive that unless sec_debug or the module parameter asks for it.
Optional argument: another sde_dbg.c, to test an older version.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "techpack/display-drivers/msm/sde_dbg.c"
src = path.read_text()
start = src.index("sde_dbg_base.coredump_reading = false;", src.index("int sde_dbg_init("))
init = src[start:src.index("sde_dbg_base.dump_option", start)]
gate = re.search(r"if \(do_panic && dbg_base->panic_on_err && \(!in_dump\)\)\s*panic\(name\);", src).group(0)
param = re.search(r"^static bool sde_panic_on_err;", src, re.M)
code = r"""
#include <stdbool.h>
#include <stdio.h>
#define IS_ENABLED(x) (x)
#define DEFAULT_PANIC 1
static struct base { unsigned panic_on_err; bool coredump_reading; } sde_dbg_base;
static bool level, panicked;
static bool __attribute__((unused)) sec_debug_is_enabled(void) { return level; }
static void panic(const char *n) { (void)n; panicked = true; }
%s
int main(int argc, char **argv)
{
	struct base *dbg_base = &sde_dbg_base;
	bool do_panic = true, in_dump = false;
	const char *name = "silent panel";
	level = argc > 1 && argv[1][0] == '1';
	%s
	%s
	%s
	return panicked;
}
""" % ("static bool sde_panic_on_err;" if param else "",
       "sde_panic_on_err = argc > 2;" if param else "", init, gate)
# Samsung display, sec_debug built, debug level, module parameter, must panic
cases = [(1, 0, 0, 0, 0), (1, 0, 0, 1, 1), (1, 1, 0, 0, 0), (1, 1, 1, 0, 1), (0, 0, 0, 0, 1)]
bad = 0
with tempfile.TemporaryDirectory() as tmp:
    for ss, sec, level, par, want in cases:
        exe = Path(tmp) / "t"
        subprocess.run(["cc", "-Wall", "-Wno-unused-parameter", f"-DCONFIG_DISPLAY_SAMSUNG={ss}",
                        f"-DCONFIG_SEC_DEBUG={sec}", "-x", "c", "-", "-o", exe],
                       input=code, text=True, check=True)
        got = subprocess.run([exe, str(level)] + ["p"] * par).returncode
        bad += got != want
        print(f"{'ok  ' if got == want else 'FAIL'} samsung={ss} sec_debug={sec} level={level} "
              f"param={par}: panic={got}, want {want}")
sys.exit(bool(bad))
