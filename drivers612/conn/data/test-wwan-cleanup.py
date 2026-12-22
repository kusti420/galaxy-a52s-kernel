#!/usr/bin/env python3
"""Exercise the actual WWAN registration and teardown functions with host stubs."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
src = (root / "src/dataipa/drivers/platform/msm/ipa/ipa_v3/rmnet_ipa.c").read_text()


def function(signature):
    start = src.index(signature + "\n{")
    return src[start:src.index("\n}", start) + 2] + "\n"


c = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#define KERNEL_VERSION(a,b,c) ((a)*65536+(b)*256+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6,12,81)
#define IPAWANERR(...) abort()
#define IPAWANERR_RL(...) ((void)0)
static int rmnet_ipa_driver, active, fail, registrations, removals;
static int notifiers, debugfs, qmi, freed, net, pm, destroyed;
static bool ipa_net_initialized;
static int ipa3_lcl_mdm_ssr_notifier, ipa3_rmt_mdm_ssr_notifier;
static struct { bool ipa_napi_enable; } ipa3_rmnet_res = {true};
static struct priv { int napi; } priv;
#define napi_disable(p) assert((p) == &priv.napi && (*p)-- == 1)
struct ctx {
    void *lcl_mdm_subsys_notify_handle, *rmt_mdm_subsys_notify_handle;
    int per_client_stats_guard, add_mux_channel_lock, pipe_handle_guard, ioctl_guard;
    struct { int mutex; } clock_vote;
    struct priv *wwan_priv;
    bool wan_resources;
};
static struct ctx *rmnet_ipa3_ctx;
#define IPA_NETDEV() (rmnet_ipa3_ctx->wwan_priv)
#define DEFINE_MUTEX(name) int name
#define mutex_lock(p) assert(++*(p) == 1)
#define mutex_unlock(p) assert(--*(p) == 0)
#define mutex_destroy(p) do { (void)(p); ++destroyed; } while (0)
#define kfree(p) do { ++freed; free(p); } while (0)
#define rmnet_ipa_debugfs_remove() (++debugfs)
static int polls;
#define cancel_delayed_work_sync(p) do { assert(!active); ++polls; } while (0)
#define ipa3_qmi_service_exit() do { assert(!active); assert(polls); } while (0)
static int ioctl_released, q6_released;
#define ipa3_wan_ioctl_deinit() (++ioctl_released)
#define ipa3_q6_deregister_pm() (++q6_released)
#define ipa3_qmi_cleanup() (++qmi)
#define unregister_netdev(p) assert((p) && !priv.napi && !active && ++net == 1)
#define ipa3_wwan_deregister_netdev_pm_client() (++pm)
#define free_netdev(p) assert((p) && net == 1 && pm == 1)
static int platform_driver_register(int *p) {
    assert(p == &rmnet_ipa_driver && !active);
    if (fail) return -1;
    active = 1; ++registrations; return 0;
}
static void platform_driver_unregister(int *p) {
    assert(p == &rmnet_ipa_driver && active);
    active = 0; ++removals;
}
static int qcom_unregister_ssr_notifier(void *p, int *n) {
    assert(p == n); ++notifiers; return 0;
}
"""
if "static DEFINE_MUTEX(wwan_lifecycle_lock);" in src:
    c += src[src.index("static DEFINE_MUTEX(wwan_lifecycle_lock);"):
             src.index("static void ipa3_delayed_probe(")]
    if "ipa3_mpss_down" in function("static int wwan_register_driver(void)"):
        c += "static DEFINE_MUTEX(ipa3_publish_lock);\nstatic bool ipa3_mpss_down, ipa3_recovery_pending;\n"
    c += function("static int wwan_register_driver(void)")
    c += function("static void wwan_unregister_driver(void)")
    c += function("static void wwan_free_context(void)")
c += function("int ipa3_wwan_platform_driver_register(void)")
c += function("static void ipa3_wwan_napi_off(void)")
c += function("void ipa3_wwan_cleanup(void)")
c += r"""
int main(void) {
    /* QEMU: a registered driver with no matching device and no context. */
    assert(ipa3_wwan_platform_driver_register() == 0);
    ipa3_wwan_cleanup();
    assert(removals == 1 && !freed && !notifiers && !qmi && !debugfs);
    ipa3_wwan_cleanup();
    fail = 1;
    assert(ipa3_wwan_platform_driver_register() == -1);
    ipa3_wwan_cleanup();
    assert(removals == 1);
    /* Context owned by ipam before ipanetm has registered. */
    rmnet_ipa3_ctx = calloc(1, sizeof(*rmnet_ipa3_ctx));
    ipa3_wwan_cleanup();
    assert(removals == 1 && freed == 1 && qmi == 1 && debugfs == 1);
    fail = 0;
    rmnet_ipa3_ctx = calloc(1, sizeof(*rmnet_ipa3_ctx));
    rmnet_ipa3_ctx->lcl_mdm_subsys_notify_handle = &ipa3_lcl_mdm_ssr_notifier;
    rmnet_ipa3_ctx->rmt_mdm_subsys_notify_handle = &ipa3_rmt_mdm_ssr_notifier;
    assert(ipa3_wwan_platform_driver_register() == 0);
#ifdef CHECK_SSR
    for (int i = 0; i < 20; i++) {
        wwan_unregister_driver();
        wwan_unregister_driver();
        assert(!active);
        assert(wwan_register_driver() == 0);
        assert(wwan_register_driver() == 0);
    }
#endif
    priv.napi = 1;
    rmnet_ipa3_ctx->wwan_priv = &priv;
    rmnet_ipa3_ctx->wan_resources = true;
    ipa3_wwan_cleanup();
    ipa3_wwan_cleanup();
    assert(!active && removals == registrations && !rmnet_ipa3_ctx);
    assert(notifiers == 2 && freed == 2 && qmi == 2 && debugfs == 2);
    assert(net == 1 && pm == 1 && destroyed == 10);
#ifdef CHECK_RESOURCES
    assert(ioctl_released == 1 && q6_released == 1);
#else
    assert(!ioctl_released && !q6_released);
#endif
    puts("WWAN host cleanup scenarios passed");
}
"""
flags = ["-DCHECK_SSR"] if "static int wwan_register_driver(void)" in src else []
if "rmnet_ipa3_ctx->wan_resources" in src:
    flags.append("-DCHECK_RESOURCES")
with tempfile.TemporaryDirectory(dir=root) as tmp:
    exe = Path(tmp) / "check"
    subprocess.run(["cc", "-Wall", "-Werror", "-fsanitize=undefined",
                    "-fno-sanitize-recover=all", *flags, "-x", "c", "-", "-o", exe],
                   input=c, text=True, check=True)
    subprocess.run([exe], check=True)

# These order checks cover work and notifier paths that the host stubs cannot run.
qmi = (root / "src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c").read_text()
if qmi.count("static DECLARE_WORK(ipa3_qmi_service_init_work,") != 1:
    raise RuntimeError("QMI init work must also be valid before first probe")
if "ipa3_work_svc_exit" in qmi:
    raise RuntimeError("deferred Q6 exit could overwrite a later NEW")
order = (
    "void ipa3_qmi_service_exit(void)\n{",
    "mutex_lock(&ipa3_ind_lock);",
    "WRITE_ONCE(workqueues_stopped, true);",
    "mutex_unlock(&ipa3_ind_lock);",
    "cancel_work_sync(&ipa3_qmi_service_init_work);",
    "cancel_delayed_work_sync(&ipa3_work_svc_arrive);",
    "qmi_handle_release(ipa3_svc_handle);",
    "qmi_handle_release(ipa_q6_clnt);",
    "vfree(ipa3_qmi_ctx);",
)
start = qmi.index(order[0])
body = qmi[start:qmi.index("\n}", start)]

def check_order(text):
    offset = 0
    for statement in order:
        position = text.find(statement, offset)
        if position < 0:
            raise RuntimeError(f"missing or out-of-order QMI step: {statement}")
        offset = position + len(statement)

check_order(body)
for step in order:
    try:
        check_order(body.replace(step, "", 1))
    except RuntimeError:
        continue
    raise RuntimeError(f"accepted missing step: {step}")
for action in ("register", "unregister"):
    if src.count(f"platform_driver_{action}(&rmnet_ipa_driver)") != 1:
        raise RuntimeError("registration state bypassed")
print("QMI cancellation order and registration call sites checked")
