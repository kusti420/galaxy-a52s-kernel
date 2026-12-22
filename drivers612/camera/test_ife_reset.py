"""Issue reset and overflow callbacks from the selected camera source, with fake HW."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "work/drivers"
src = (root / "cam_isp/isp_hw_mgr/cam_ife_hw_mgr.c").read_text()


def extract(fn):
    start = src.index("static int " + fn + "(")
    return src[start:src.index("\n}", start)+2]


code = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#define CAM_ERR(...)
#define CAM_DBG(...)
#define CAM_VFE_HW_NUM_MAX 2
#define CAM_IFE_HW_NUM_MAX 2
#define CAM_VFE_HW_RESET_HW 42
#define CAM_ISP_HW_ERROR_OVERFLOW 1
#define CAM_ISP_HW_ERROR_BUSIF_OVERFLOW 2
#define CAM_ISP_HW_ERROR_P2I_ERROR 3
#define CAM_ISP_HW_ERROR_VIOLATION 4
#define atomic_set(p,v) (*(p)=(v))
#define list_for_each_entry(r,h,m) for ((r)=*(h); (r); (r)=NULL)
struct cam_hw_intf {
    uint32_t hw_idx;
    void *hw_priv;
    struct { int (*reset)(void *,void *,uint32_t); } hw_ops;
};
struct device { struct cam_hw_intf *hw_intf; };
struct cam_ife_hw_mgr {
    struct device *ife_devices[2];
    struct { int enable_recovery; } debug_cfg;
} g_ife_hw_mgr;
struct cam_hw_start_args { void *ctxt_to_hw_map; };
struct cam_hw_stop_args { void *ctxt_to_hw_map; };
struct cam_hw_reset_args { void *ctxt_to_hw_map; };
struct cam_isp_hw_mgr_res { int res_id; };
struct cam_ife_hw_mgr_ctx {
    int overflow_pending, ctx_in_use, num_base;
    struct { uint32_t idx; } base[2];
    struct cam_isp_hw_mgr_res *res_list_ife_csid;
};
struct cam_ife_hw_event_recovery_data {
    uint32_t error_type, no_of_context, affected_core[2];
    struct cam_ife_hw_mgr_ctx *affected_ctx[2];
};
static int frees, starts, stops, resets, stop_rc, csid_rc, start_rc, fail_at;
static void *payload;
static void kfree(void *p) { frees += p == payload ? 1 : 100; }
static int cam_ife_mgr_stop_hw_in_overflow(void *p) { stops++; return stop_rc; }
static int cam_ife_hw_mgr_reset_csid_res(void *p) { return csid_rc; }
static int cam_ife_mgr_restart_hw(void *p) { starts++; return start_rc; }
static int reset(void *p, void *arg, uint32_t size) {
    if (*(uint32_t *)arg != CAM_VFE_HW_RESET_HW || size != sizeof(uint32_t))
        return -EINVAL;
    return ++resets == fail_at ? -ETIMEDOUT : 0;
}
""" + extract("cam_ife_mgr_reset_vfe_hw") + extract("cam_ife_mgr_reset") + extract("cam_ife_mgr_process_recovery_cb") + r"""
int main(void)
{
    struct cam_hw_intf a = {0, NULL, {reset}}, b = {1, NULL, {reset}};
    struct device da = {&a}, db = {&b};
    struct cam_ife_hw_mgr mgr = {{&db, &da}};
    struct cam_isp_hw_mgr_res res = {0};
    struct cam_ife_hw_mgr_ctx ctx = {1, 1, 2, {{0},{1}}, &res};
    struct cam_hw_reset_args args = {&ctx};
    struct cam_ife_hw_event_recovery_data event = {1, 1, {1,1}, {&ctx}};
    payload = &event;
    int failures = 0;
    for (int i = 0; i <= 2; i++) {
        resets = 0; fail_at = i;
        int rc = cam_ife_mgr_reset(&mgr, &args);
        if (rc != (i ? -ETIMEDOUT : 0) || resets != (i ? i : 2)) {
            fprintf(stderr, "direct fail_at=%d rc=%d resets=%d\n", i, rc, resets);
            failures++;
        }
    }
    if (cam_ife_mgr_reset_vfe_hw(&mgr, 2) != -ENODEV ||
        cam_ife_mgr_reset_vfe_hw(NULL, 0) != -EINVAL)
        failures++;
    for (int type = 1; type <= 2; type++) {
        for (int i = 0; i <= 9; i++) {
            event.error_type = type;
            mgr.ife_devices[0] = i == 8 ? NULL : &db;
            event.affected_core[1] = i != 9;
            ctx.overflow_pending = 1;
            frees = resets = starts = stops = 0;
            fail_at = i <= 2 ? i : 0;
            stop_rc = i == 3 ? -EPERM : 0;
            csid_rc = i == 4 ? -EINVAL : 0;
            start_rc = i == 5 ? -EIO : 0;
            g_ife_hw_mgr.debug_cfg.enable_recovery = i != 6;
            event.affected_ctx[0] = i == 7 ? NULL : &ctx;
            int rc = cam_ife_mgr_process_recovery_cb(&mgr, &event);
            int want = fail_at ? -ETIMEDOUT : stop_rc + csid_rc + start_rc;
            if (i == 8)
                want = -ENODEV;
            int restart = i == 0 || i == 5 || i == 9;
            int expected_resets = i >= 8 ? 1 : (restart ? 2 : fail_at);
            if (rc != want || frees != 1 || starts != restart || stops != (i != 7) ||
                resets != expected_resets || ctx.overflow_pending != !restart) {
                fprintf(stderr, "type=%d case=%d rc=%d frees=%d resets=%d starts=%d pending=%d\n",
                        type, i, rc, frees, resets, starts, ctx.overflow_pending);
                failures++;
            }
        }
    }
    printf("IFE reset 25 cases, %d failures\n", failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "ife"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
