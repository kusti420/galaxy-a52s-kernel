#!/usr/bin/env python3
"""Exercise IPA LAN NAPI ownership with the driver's own unwind labels."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
source = Path('src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa.c')
src = (root / source).read_text()
if len(sys.argv) == 2:
    path = (root / source).relative_to(root.parents[2])
    src = subprocess.check_output(['git', 'show', f'{sys.argv[1]}:{path}'],
                                  cwd=root, text=True)


def section(begin, end):
    start = src.index(begin)
    return src[start:src.index(end, start)]


setup = section('if (gsi_props.ver == GSI_VER_2_2 && !ipa3_ctx->gsi_status)',
                'result = ipa3_uc_interface_init();')
xr = section('result = ipa3_uc_register_ready_cb(&xr_uc_loaded_cb);',
             '\n\t}\n#endif')
cleanup = section('fail_teth_bridge_driver_init:', 'fail_register_device:')
sleep = section('static void ipa3_deepsleep_suspend(void)\n{',
                '/*Deregistering the GSI driver*/')
helpers = section('static inline void ipa3_enable_napi_lan_rx(void)',
                  'static inline void ipa3_disable_napi_lan_rx(void)')
helpers += section('static inline void ipa3_disable_napi_lan_rx(void)', '\n}') + '\n}'
assert src.count('ipa3_enable_napi_lan_rx();') == 1
assert src.count('ipa3_disable_napi_lan_rx();') == cleanup.count(
    'ipa3_disable_napi_lan_rx();') + sleep.count('ipa3_disable_napi_lan_rx();')
assert 'ipa3_ctx->ipa_initialization_complete = true;' in src
program = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define mutex_lock(...)
#define mutex_unlock(...)
#define ipa3_uc_register_ready_cb(cb) (stage == 5 ? -ENODEV : 0)
#define IPADBG(...)
#define IPAERR(...)
#define IPAERR_BOOTUP(...)
#define IPADBG_BOOTUP(...)
#define IPA_ACTIVE_CLIENTS_INC_SIMPLE()
#define GSI_VER_2_2 2
struct ctx {
    bool lan_rx_napi_enable, gsi_status, use_ipa_teth_bridge, deepsleep;
    bool ipa_initialization_complete;
    int napi_lan_rx, gsi_dev_hdl;
    struct { bool uc_loaded; } uc_ctx;
} ctx, *ipa3_ctx = &ctx;
static int errors, stage, active, pipes;
#define check(x) do { if (!(x)) { errors++; printf("stage %d failed %s\n",stage,#x); } } while (0)
static void napi_enable(int *n) { check(!active); active++; }
static void napi_disable(int *n) { check(active == 1); active--; }
static int ipa3_alloc_gsi_channel(void) { return stage == 1; }
static int ipa3_setup_apps_pipes(void) {
    check(active == ctx.lan_rx_napi_enable);
    pipes = stage != 2;
    return !pipes;
}
static int ipa3_teth_bridge_driver_init(void) { return stage == 3; }
static void ipa3_teardown_apps_pipes(void) { check(pipes); pipes = 0; }
static void gsi_deregister_device(int h, bool force) { check(!active && !pipes); }
""" + helpers + """
static int start(void) {
    int result;
    struct {int ver;} gsi_props = {2};
""" + setup + """
    ctx.ipa_initialization_complete = true;
""" + xr + """
    return 0;
""" + cleanup + """
    return result;
}
""" + sleep + """
    ctx.ipa_initialization_complete = false;
}
int main(void) {
    for (int enabled = 0; enabled <= 1; ++enabled) {
        ctx.lan_rx_napi_enable = enabled;
        ctx.use_ipa_teth_bridge = true;
        for (stage = 1; stage <= 5; ++stage) {
            check(start() == (stage == 4 ? 0 : -ENODEV));
            check(active == (enabled && stage == 4));
            ipa3_deepsleep_suspend();
            check(ctx.deepsleep == (stage == 4));
            check(!active && !pipes);
            ctx.deepsleep = false;
            active = pipes = 0;
        }
    }
    printf("10 LAN NAPI paths, %d failed checks\\n", errors);
    return errors != 0;
}
"""
with tempfile.TemporaryDirectory(dir=root) as tmp:
    exe = Path(tmp) / 'lan'
    subprocess.run(['cc', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=program, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
