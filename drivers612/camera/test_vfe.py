"""Host replay of the actual VFE init/reset/deinit paths. No IRQ concurrency."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "work/drivers"
src = (root / "cam_isp/isp_hw_mgr/isp_hw/vfe_hw/cam_vfe_core.c").read_text()
start = src.index("int cam_vfe_init_hw(")
end = src.index("\n}", src.index("int cam_vfe_reset(", start)) + 2
code = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CAM_ERR(...)
#define CAM_DBG(...)
#define CAM_IFE_IRQ_REGISTERS_MAX 1
#define CAM_IFE_IRQ_CAMIF_REG_STATUS0 0
#define CAM_CPAS_TITAN_480_V100 1
#define CAM_CPAS_TITAN_580_V100 2
#define CAM_CPAS_TITAN_570_V200 3
#define CAM_VFE_LITE_48X_TOP_RESET_MASK 1
#define CAM_VFE_48X_TOP_RESET_MASK 2
#define CAM_VFE_17X_TOP_RESET_MASK 4
#define CAM_VFE_HW_RESET_HW_AND_REG 0
#define CAM_HW_STATE_POWER_UP 1
#define CAM_HW_STATE_POWER_DOWN 0
#define mutex_lock(x)
#define mutex_unlock(x)
#define reinit_completion(x)
struct cam_vfe_soc_private { int is_ife_lite; };
struct cam_hw_soc_info { void *soc_private; int hw_version; };
struct cam_hw_info { struct cam_hw_soc_info soc_info; void *core_info; int open_count, hw_state; };
typedef int (*op)(void *, void *, uint32_t);
struct cam_isp_resource_node { op init, deinit; };
struct block { struct { op init, deinit, reset; } hw_ops; void *bus_priv, *top_priv; };
struct cam_vfe_hw_core_info { struct block *vfe_bus, *vfe_rd_bus, *vfe_top; int reset_irq_handle; };
static int hz, ticks, elapsed, cmd, cleanup, power, subscribed;
static int enabled, disabled, waited, released, unwound, initialized, failures;
#define msecs_to_jiffies(ms) (((ms) * hz + 999) / 1000)
#define cam_vfe_enable_soc_resources(x) (enabled++, 0)
static int cam_vfe_disable_soc_resources(void *x) { disabled++; return power; }
#define cam_irq_controller_subscribe_irq(...) subscribed
#define cam_irq_controller_unsubscribe_irq(...) (released++, cleanup)
#define wait_for_completion_timeout(x, n) (waited++, ticks = (n), ticks > elapsed ? ticks - elapsed : 0)
static int reset(void *x, void *y, uint32_t n) { return cmd; }
static int init(void *x, void *y, uint32_t n) { initialized++; return 0; }
static int ok(void *x, void *y, uint32_t n) { return 0; }
static int unwind(void *x, void *y, uint32_t n) { unwound++; return 0; }
int cam_vfe_reset(void *, void *, uint32_t);
""" + src[start:end] + r"""
static void run(int stop, int time, int submit, int irq, int off, int handle, int expect)
{
    struct cam_vfe_soc_private priv = {0};
    struct block block = {.hw_ops = {init, ok, reset}};
    struct cam_vfe_hw_core_info core = {&block, &block, &block, 0};
    struct cam_hw_info hw = {{&priv, 1}, &core, stop, stop};
    struct cam_isp_resource_node resource = {ok, unwind};
    ticks = enabled = disabled = waited = released = unwound = initialized = 0;
    elapsed = time; cmd = submit; cleanup = irq; power = off; subscribed = handle;
    int rc = (stop ? cam_vfe_deinit_hw : cam_vfe_init_hw)(&hw, &resource, 0);
    int up = !stop && !expect;
    int wait = handle && !submit;
    if (rc != expect || enabled != !stop || disabled != !up || waited != wait ||
        ticks != wait * msecs_to_jiffies(500) || released != !!handle ||
        initialized != 3 * up || unwound != !up || hw.open_count != up ||
        hw.hw_state != up || core.reset_irq_handle != (irq ? handle : 0)) {
        fprintf(stderr, "HZ=%d stop=%d elapsed=%d ticks=%d rc=%d expected=%d init=%d disabled=%d\n",
            hz, stop, time, ticks, rc, expect, initialized, disabled);
        failures++;
    }
}
int main(void)
{
    int rates[] = {250, 100, 1000};
    for (int i = 0; i < 3; i++) {
        hz = rates[i];
        int limit = msecs_to_jiffies(500);
        for (int stop = 0; stop <= 1; stop++) {
            run(stop, 3 * hz, 0, 0, 0, 7, -ETIMEDOUT);
            run(stop, limit, 0, -EINVAL, -EIO, 7, -ETIMEDOUT);
            run(stop, limit - 1, 0, 0, 0, 7, 0);
            run(stop, 0, 0, 0, 0, 7, 0);
            run(stop, 0, 0, -EINVAL, 0, 7, -EINVAL);
            run(stop, 0, -ENODEV, -EINVAL, 0, 7, -ENODEV);
            run(stop, 0, 0, 0, 0, 0, -EFAULT);
        }
        run(1, 0, 0, 0, -EIO, 7, -EIO);
    }
    printf("VFE 45 cases, %d failures\n", failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "vfe"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    rc = subprocess.run([exe]).returncode

calls = 0
raw = []
sources = list(root.rglob("*.c"))
for path in sources:
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(errors="replace"), flags=re.S)
    for match in re.finditer(r"\bwait_for_completion_timeout\s*\(", text):
        calls += 1
        args = text[match.end():]
        depth = 1
        for i, char in enumerate(args):
            depth += (char == '(') - (char == ')')
            if not depth:
                if re.search(r",\s*\d+[uUlL]*\s*$", args[:i]):
                    raw.append(str(path))
                break
        else:
            sys.exit(f"Unterminated wait in {path}")
print(f"Camera completion sweep: {len(sources)} sources, {calls} calls, raw numeric deadlines {raw}")
if rc or raw or not calls:
    sys.exit(1)
