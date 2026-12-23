#!/usr/bin/env python3
"""Run the real _sde_dump_array() on the host with stubbed hardware.

A dump no longer panics by default, so the phone keeps running after it. Every
way out must therefore release the dump mutex, also when the display power
cannot be enabled, or the next display error blocks the commit thread for good.
Optional argument: another sde_dbg.c, to test an older version.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "techpack/display-drivers/msm/sde_dbg.c"
body = re.search(r"^static void _sde_dump_array\(bool do_panic.*?^}\n", path.read_text(), re.M | re.S).group(0)
code = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef uint32_t u32; typedef uint64_t u64; typedef long long ktime_t;
#define IS_ENABLED(x) (x)
#define CONFIG_DISPLAY_SAMSUNG 1
#define SDE_DBG_DUMP_CLK_ENABLED_CTX 1
#define SDE_EVTLOG_ALWAYS 0
#define SDE_DBG_DUMP_IN_COREDUMP 8
#define SDE_DBG_SDE_DBGBUS 1
#define SDE_DBG_LUTDMA_DBGBUS 2
#define SDE_DBG_RSC_DBGBUS 4
#define SDE_DBG_VBIF_RT_DBGBUS 8
#define SDE_DBG_DSI_DBGBUS 16
#define SDE_DBG_DP_DBGBUS 32
#define SDE_DBG_PRINT_DBGBUS_HEADER(a, b) do { } while (0)
#define pr_err(...) do { } while (0)
#define dev_info(...) do { } while (0)
struct bus { int x; };
static struct sde_dbg_base {
	int mutex; void *dev; void *evtlog; char *reg_dump_base, *reg_dump_addr;
	int dump_mode; u32 dump_option; u32 panic_on_err; bool coredump_reading;
	struct bus dbgbus_sde, dbgbus_lutdma, dbgbus_rsc, dbgbus_vbif_rt, dbgbus_dsi, dbgbus_dp;
} sde_dbg_base;
static int resume_rc, power, panics, deadlock;
static void mutex_lock(int *m) { if (*m) deadlock = 1; *m = 1; }
static void mutex_unlock(int *m) { *m = 0; }
static u32 _sde_dbg_get_reg_dump_size(void) { return 16; }
static void *vzalloc(size_t n) { return calloc(1, n); }
static bool sde_evtlog_is_enabled(void *e, int f) { return false; }
static void sde_evtlog_dump_all(void *e) { }
static int pm_runtime_resume_and_get(void *d) { if (resume_rc < 0) return resume_rc; power++; return 0; }
static void pm_runtime_put_sync(void *d) { power--; }
static ktime_t ktime_get(void) { return 0; }
static void _sde_dump_reg_mask(u64 m, bool s) { }
static void _sde_dbg_dump_sde_dbg_bus(struct bus *b, u32 m) { }
static void _sde_dbg_dump_dsi_dbg_bus(struct bus *b, u32 m) { }
static void ss_store_xlog_panic_dbg(void) { }
static void panic(const char *n) { panics++; }
""" + body + r"""
int main(void)
{
	int rcs[] = { 0, -13, 0 }, bad = 0;
	for (int i = 0; i < 3; i++) {
		resume_rc = rcs[i];
		_sde_dump_array(true, "test", false, ~0ULL);
		int ok = !sde_dbg_base.mutex && !deadlock && !power && !panics;
		printf("%s dump %d, power rc %d: mutex %s, deadlock %d, power refs %d, panics %d\n", ok ? "ok  " : "FAIL",
		       i + 1, rcs[i], sde_dbg_base.mutex ? "HELD" : "free", deadlock, power, panics);
		bad |= !ok;
	}
	return bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c, exe = Path(tmp, "t.c"), Path(tmp, "t")
    c.write_text(code)
    subprocess.run(["cc", "-w", "-o", exe, c], check=True)
    sys.exit(subprocess.run([exe]).returncode)
