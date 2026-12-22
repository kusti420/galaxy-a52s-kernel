"""Run extracted GSI probe against a mock devres stack and VA notifier owner."""
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(__file__).parent / "src/dataipa/drivers/platform/msm/gsi/gsi.c"
text = (Path(sys.argv[1]) if len(sys.argv) > 1 else src).read_text()
start = text.index("\n};", text.index("static struct notifier_block qcom_va_md_gsi_notif_blk")) + 3
end = text.index("\n}", text.index("static int msm_gsi_probe(", start)) + 2
code = r"""
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define IS_ENABLED(x) x
#define GSI_MAX_NUM_MSI 4
#define pr_err(...) ((void)0)
#define pr_debug(...) ((void)0)
#define dev_err(...) ((void)0)
#define GSIERR(...) ((void)0)
#define GSIDBG(...) ((void)0)
#define init_completion(...) ((void)0)
#define gsi_debugfs_init() ((void)0)
#define of_property_read_u32(...) (-EINVAL)
#define ipc_log_context_create(...) NULL
#define devm_kzalloc(dev,size,flags) (oom ? NULL : &ctx)
struct device { int dummy; };
struct platform_device { struct device dev; };
struct context { void *ipc_logbuf; struct { unsigned num; } msi; struct device *dev; } ctx, *gsi_ctx;
static int oom, fail_action, active, drops;
static void (*cleanup)(void *);
static void *arg;
#if IS_ENABLED(CONFIG_QCOM_VA_MINIDUMP)
static int qcom_va_md_gsi_notif_blk;
static int qcom_va_md_register(const char *name, void *nb)
{
    assert(!strcmp(name,"gsi_mini") && nb == &qcom_va_md_gsi_notif_blk);
    if (active) return -EEXIST;
    active = 1;
    return 0;
}
static int qcom_va_md_unregister(const char *name, void *nb)
{
    assert(gsi_ctx && active && !strcmp(name,"gsi_mini") && nb == &qcom_va_md_gsi_notif_blk);
    active = 0;
    drops++;
    return 0;
}
static int devm_add_action_or_reset(struct device *dev, void (*fn)(void *), void *data)
{
    assert(dev == gsi_ctx->dev && !cleanup && active);
    if (fail_action) { fn(data); return -ENOMEM; }
    cleanup = fn;
    arg = data;
    return 0;
}
""" + text[start:end] + r"""
static void release(void)
{
    if (cleanup) cleanup(arg);
    cleanup = NULL;
    gsi_ctx = NULL;
}
int main(void)
{
    struct platform_device p = {0};
    oom = 1;
    assert(msm_gsi_probe(&p) == -ENOMEM && !active && !cleanup);
    oom = 0;
    for (int i = 1; i <= 2; i++) {
        assert(!msm_gsi_probe(&p) && active == CONFIG_QCOM_VA_MINIDUMP);
        release();
        if (active) { puts("RED stale gsi_mini after release"); return 1; }
        assert(drops == i * CONFIG_QCOM_VA_MINIDUMP);
    }
    active = 1;
    assert(!msm_gsi_probe(&p) && !cleanup);
    release();
    assert(active && drops == 2 * CONFIG_QCOM_VA_MINIDUMP);
    active = 0;
    fail_action = 1;
    assert(!msm_gsi_probe(&p) && !active && !cleanup);
    release();
    assert(drops == 3 * CONFIG_QCOM_VA_MINIDUMP);
    printf("PASS VA=%d probe OOM, bind/rebind, duplicate, devres OOM\n", CONFIG_QCOM_VA_MINIDUMP);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "probe"
    for enabled in (0, 1):
        subprocess.run(["cc", "-std=c11", "-Werror", f"-DCONFIG_QCOM_VA_MINIDUMP={enabled}",
                        "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
        status = subprocess.run([exe]).returncode
        if status:
            sys.exit(1)
