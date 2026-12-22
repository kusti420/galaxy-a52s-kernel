"""Replay the actual IFE init and unwind loops, including partial dual ISP init."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "work/drivers"
src = (root / "cam_isp/isp_hw_mgr/cam_ife_hw_mgr.c").read_text()


def extract(name):
    pos = src.index(" cam_ife_hw_mgr_" + name + "(")
    return src[src.rindex("\nstatic ", 0, pos):src.index("\n}", pos)+2]


code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define CAM_ERR(...)
#define CAM_DBG(...)
#define CAM_WARN(...)
#define CAM_ISP_HW_SPLIT_MAX 2
#define max_ife_out_res 1
typedef int (*op)(void *, void *, uint32_t);
#define CAM_ISP_HW_TYPE_IFE_CSID 3
struct cam_hw_intf { int hw_type; void *hw_priv; struct { op init, deinit; } hw_ops; };
struct cam_isp_resource_node { struct cam_hw_intf *hw_intf; int id; };
struct cam_isp_hw_mgr_res {
    struct cam_isp_resource_node *hw_res[2];
    bool needs_deinit[2];
};
#define list_for_each_entry(r, l, f) for ((r) = *(l); (r); (r) = NULL)
struct cam_ife_hw_mgr_ctx {
    bool is_tpg, init_done;
    struct cam_isp_hw_mgr_res res_list_tpg, res_list_ife_out[1];
    struct cam_isp_hw_mgr_res *res_list_ife_cid, *res_list_ife_csid, *res_list_ife_src, *res_list_ife_in_rd;
};
""" + "".join(extract(n) for n in ("init_hw_res", "deinit_hw_res", "deinit_hw", "init_hw")) + r"""
static int fail_at, calls, refs[12], releases[12];
static int acquire(void *hw, void *res, uint32_t n)
{
    int id = ((struct cam_isp_resource_node *)res)->id;
    calls++;
    refs[id]++;
    if (id == fail_at) {
        /* cam_vfe_init_hw already unwinds its own reset failure. */
        if (id < 2 || id > 5)
            refs[id]--;
        return -ETIMEDOUT;
    }
    return 0;
}
static int release(void *hw, void *res, uint32_t n)
{
    int id = ((struct cam_isp_resource_node *)res)->id;
    releases[id]++;
    refs[id]--;
    return 0;
}
int main(void)
{
    struct cam_hw_intf intf = {.hw_ops = {acquire, release}};
    struct cam_hw_intf csid = {.hw_type = CAM_ISP_HW_TYPE_IFE_CSID, .hw_ops = {acquire, release}};
    struct cam_isp_resource_node nodes[12];
    struct cam_isp_hw_mgr_res mid[4] = {0};
    struct cam_ife_hw_mgr_ctx ctx = {.is_tpg = true, .res_list_ife_cid = mid,
        .res_list_ife_csid = mid+1, .res_list_ife_src = mid+2, .res_list_ife_in_rd = mid+3};
    struct cam_isp_hw_mgr_res *groups[] = {&ctx.res_list_tpg, mid, mid+1, mid+2, mid+3, ctx.res_list_ife_out};
    int failures = 0;
    for (int i = 0; i < 12; i++) {
        nodes[i] = (struct cam_isp_resource_node){i >= 2 && i <= 5 ? &csid : &intf, i};
        groups[i/2]->hw_res[i%2] = &nodes[i];
    }
    for (fail_at = 0; fail_at <= 12; fail_at++) {
        calls = 0;
        for (int i = 0; i < 12; i++) {
            refs[i] = 1; /* keep another context's reference intact */
            releases[i] = 0;
        }
        int rc = cam_ife_hw_mgr_init_hw(&ctx);
        if (!rc) {
            ctx.init_done = true;
            cam_ife_hw_mgr_deinit_hw(&ctx);
        }
        int bad = rc != (fail_at == 12 ? 0 : -ETIMEDOUT) ||
            calls != (fail_at == 12 ? 12 : fail_at+1) || ctx.init_done;
        int owed = fail_at + (fail_at >= 2 && fail_at <= 5);
        for (int pass = 0; pass < 2; pass++) {
            for (int i = 0; i < 12; i++)
                bad |= refs[i] != 1 || releases[i] != (i < owed);
            if (!pass)
                cam_ife_hw_mgr_deinit_hw(&ctx);
        }
        if (bad) {
            fprintf(stderr, "fail_at=%d rc=%d calls=%d SRC releases=%d/%d OUT releases=%d/%d\n",
                    fail_at, rc, calls, releases[6], releases[7], releases[10], releases[11]);
            failures++;
        }
    }
    printf("IFE unwind 13 cases, %d failures\n", failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "ife-unwind"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
