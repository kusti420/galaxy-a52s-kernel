"""Replay SAFE ownership using the manager's actual start, stop and release paths."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "work/drivers"
manager = root / "cam_isp/isp_hw_mgr/cam_ife_hw_mgr.c"
src = manager.read_text()
files = list(root.rglob("*.c"))
calls = {}
for path in files:
    args = re.findall(r"\bcam_ife_notify_safe_lut_scm\s*\(\s*([^)]*?)\s*\)",
                      path.read_text(errors="replace"))
    sites = sorted(arg for arg in args if arg != "bool safe_trigger")
    if sites:
        calls[path] = sites
print(f"IFE SAFE sweep {len(files)} C files, {len(calls)} callers, "
      f"{sum(map(len, calls.values()))} sites", flush=True)


def section(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def function(name):
    start = src.index("static int cam_ife_mgr_" + name + "(")
    return src[start:src.index("\n}", start)]


start = function("start_hw")
stop = function("stop_hw")
helper = "static void cam_ife_mgr_deinit_active("
code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define CAM_ERR(...)
#define CAM_DBG(...)
#define CAM_ISP 0
#define CAM_IFE_SAFE_ENABLE 1
#define CAM_IFE_SAFE_DISABLE 0
struct cam_ife_hw_mgr_ctx { bool init_done, is_tpg; int overflow_pending, cdm_handle, num_base; };
struct { int ctx_mutex, active_ctx_cnt; } g_ife_hw_mgr;
#define count g_ife_hw_mgr.active_ctx_cnt
#define locked g_ife_hw_mgr.ctx_mutex
#define atomic_dec_return(p) (--*(p))
#define atomic_fetch_inc(p) ((*(p))++)
#define atomic_read(p) (*(p))
#define atomic_inc(p) (++*(p))
#define atomic_set(p,v) (*(p)=(v))
#define mutex_lock(p) do { if ((*(p))++) abort(); } while (0)
#define mutex_unlock(p) do { if (--(*(p))) abort(); } while (0)
#define cam_tasklet_stop(p) ((void)0)
#define cam_ife_hw_mgr_stop_hw_res(p) ((void)0)
static int enables, disables, off, fault, unlocked, deinit;
static int cam_ife_notify_safe_lut_scm(int on)
{
    if (!locked) unlocked++;
    if (on) enables++; else disables++;
    return fault == (on ? 1 : 4) ? -EINVAL : 0;
}
static void cam_ife_hw_mgr_deinit_hw(struct cam_ife_hw_mgr_ctx *ctx)
{
    if (!ctx->init_done) abort();
    ctx->init_done = false;
    deinit++;
}
#define cam_cdm_stream_on(p) (fault == 2 ? -EIO : 0)
static int cam_cdm_stream_off(int p) { off++; return 0; }
#define cam_ife_mgr_config_hw(h,c) (fault == 3 ? -ETIMEDOUT : 0)
""" + (section(src, helper, "/* entry function: stop_hw */") if helper in src else "") + r"""
static int begin(struct cam_ife_hw_mgr_ctx *ctx, int resume)
{
    int rc = 0;
    struct { bool start_only; } args = {resume}, *start_isp = &args;
    int i;
#define cam_ife_mgr_unmask_bus_wr_irq(h,i) 0
#define cam_ife_hw_mgr_init_hw(c) (fault == 6 ? -EIO : 0)
""" + section(start, "\tif ((!ctx->init_done)", "\tCAM_DBG(CAM_ISP, \"Enter") + section(
    start, "\tif (ctx->init_done &&", "\t/* set current csid") + section(
    start, "\trc = cam_ife_hw_mgr_init_hw(ctx);", '\tCAM_DBG(CAM_ISP, "START IFE OUT') + """
    return 0;
""" + start[start.index("cdm_streamoff:"):] + r"""
}
static int stop_ctx(struct cam_ife_hw_mgr_ctx *ctx, bool pause)
{
    int rc = 0;
    struct { bool stop_only; } args = {pause}, *stop_isp = &args;
""" + stop[stop.index("\tif (stop_isp->stop_only)"):] + """
}
static void release_ctx(struct cam_ife_hw_mgr_ctx *ctx)
{
""" + section(function("release_hw"), "\tif (ctx->init_done)", "\t/* we should called") + r"""
}
static int run(int other, int resume, int why)
{
    struct cam_ife_hw_mgr_ctx a = {0}, b = {0};
    count = locked = enables = disables = off = fault = unlocked = deinit = 0;
    if (other && begin(&a, 0)) return 1;
    if (resume && (begin(&b, 0) || stop_ctx(&b, true) ||
        count != other+1 || !b.init_done || off || disables)) return 1;
    /* 0 clean, 1 first enable, 2 CDM, 3 config, 4 final disable, 5 direct release. */
    fault = why;
    int rc = begin(&b, resume);
    int expected = why == 1 ? -EFAULT : why == 2 ? -EIO : why == 3 ? -ETIMEDOUT : 0;
    if (rc != expected || locked || unlocked || count != other + !expected ||
        b.init_done != !expected || deinit != !!expected || enables != 1 ||
        disables != (!other && (why == 2 || why == 3)) || off != (why == 3))
        return 2;
    if (expected) {
        fault = 0;
        if (begin(&b, 0) || count != other+1 || !b.init_done) return 3;
    }
    if (why == 5) release_ctx(&b);
    else if (stop_ctx(&b, false)) return 4;
    release_ctx(&b);
    if (count != other || locked || unlocked || b.init_done || disables !=
        (!other * (1 + (why == 2 || why == 3)))) return 5;
    if (other && stop_ctx(&a, false)) return 6;
    return count || locked || unlocked || enables != 1 + (!other && expected) ||
        disables != 1 + (!other && (why == 2 || why == 3));
}
int main(void)
{
    struct cam_ife_hw_mgr_ctx ctx = {0};
    int total=2, failed=0;
    if (begin(&ctx, 1) != -EINVAL || count || locked || enables || disables) failed++;
    fault = 6;
    if (begin(&ctx, 0) != -EIO || count || locked || enables || disables || deinit) failed++;
    for (int other=0; other<2; ++other)
        for (int resume=0; resume<2; ++resume)
            for (int why=0; why<=5; ++why) {
                if ((why==1 && (other || resume)) || (why==2 && resume)) continue;
                total++;
                int step = run(other, resume, why);
                if (step) {
                    failed++;
                    printf("other=%d resume=%d fault=%d step=%d lock=%d refs=%d disables=%d\n",
                        other, resume, why, step, locked, count, disables);
                }
            }
    printf("IFE SAFE %d cases, %d failures\n", total, failed);
    return failed != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "ife-safe"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    result = subprocess.run([exe], timeout=10)
    if calls != {manager: ["CAM_IFE_SAFE_DISABLE", "CAM_IFE_SAFE_ENABLE"]}:
        print(f"Unexpected SAFE ownership sites {calls}", file=sys.stderr)
        sys.exit(1)
    sys.exit(result.returncode)
