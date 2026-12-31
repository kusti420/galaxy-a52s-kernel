#!/usr/bin/env python3
"""No wake-up, resume error or interface is lost between the driver and the runtime PM / cfg80211 core.

Runs the real functions of the source up to the callback which the kernel calls:
- the CE wake interrupt and the initial wake message of the firmware arrive at every point of a runtime suspend; the
  suspend is refused or a resume is requested, never a sleeping bus which nobody wakes,
- a PMO runtime resume which fails reaches the PM core and the one who asked for the bus,
- a system resume during a recovery keeps the interfaces, every other error is still reported.
Then the same with planted mistakes, each of them has to be found.
Usage: test-resume-events.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth, name
    return found[nth]


HIF = "qca-wifi-host-cmn/hif/src/"
PMO = "qcacld-3.0/components/pmo/core/"
HDD = "qcacld-3.0/core/hdd/src/"
functions = "\n".join(
    [fn(HIF + "hif_runtime_pm.c", n) for n in (
        "hif_pm_runtime_is_suspended", "hif_pm_runtime_suspend_lock", "hif_pm_runtime_suspend_unlock",
        "hif_pm_runtime_request_resume", "hif_pm_runtime_check_and_request_resume", "hif_pm_runtime_get_sync")]
    + [fn(HIF + "hif_main.c", "hif_pm_get_wake_irq_type"), fn(HIF + "ipcie/if_ipci.c", "hif_ce_interrupt_handler")]
    + [fn(PMO + "inc/wlan_pmo_wow.h", n) for n in (
        "pmo_core_update_wow_initial_wake_up", "pmo_core_get_wow_initial_wake_up")]
    + [fn(PMO + "src/wlan_pmo_suspend_resume.c", n) for n in (
        "pmo_core_psoc_bus_runtime_suspend", "pmo_core_psoc_handle_initial_wake_up")]
    + [fn(HDD + "wlan_hdd_driver_ops.c", n) for n in ("wlan_hdd_runtime_resume", "wlan_hdd_pld_runtime_resume")]
    + [fn("qcacld-3.0/core/pld/src/pld_ipci.c", "pld_ipci_runtime_resume"),
       fn("platform/icnss2/main.c", "icnss_pm_runtime_resume"),
       fn(HDD + "wlan_hdd_power.c", "wlan_hdd_cfg80211_resume_wlan")])

HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <ucontext.h>
#ifndef ENOTSUPP
#define ENOTSUPP 524
#endif
typedef int QDF_STATUS, irqreturn_t, wlan_rtpm_dbgid, hif_pm_wake_irq_type, pmo_pld_runtime_cb;
typedef uint64_t qdf_time_t;
typedef struct { int v; } atomic_t, qdf_atomic_t;
typedef int (*pmo_pld_auto_suspend_cb)(void);
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL = 4, QDF_STATUS_E_FAILURE = 16, QDF_STATUS_E_BUSY = 21 };
enum { HIF_PM_INVALID_WAKE, HIF_PM_MSI_WAKE, HIF_PM_CE_WAKE };
enum { HIF_PM_RUNTIME_STATE_NONE, HIF_PM_RUNTIME_STATE_ON, HIF_PM_RUNTIME_STATE_RESUMING,
       HIF_PM_RUNTIME_STATE_SUSPENDING, HIF_PM_RUNTIME_STATE_SUSPENDED };
enum { RTPM_ID_CE_INTR_HANDLER, RTPM_ID_WAKE_INTR_HANDLER, RTPM_ID_TEST };
enum { QDF_MODULE_ID_HDD, QDF_MODULE_ID_SOC, QDF_MODULE_ID_HIF };
enum { PMO_WOW_INTERFACE_PAUSE_ENABLE, PMO_WOW_RESUME_TRIGGER_GPIO, QDF_RUNTIME_SUSPEND, HIF_PM_LINK_STATE_DOWN,
       HIF_PM_LINK_STATE_UP, QDF_RESUME_TIMEOUT, DRIVER_MODULES_ENABLED, PLD_BUS_TYPE_IPCI, WCN6750_DEVICE_ID,
       ADRASTEA_DEVICE_ID, ICNSS_SMP2P_OUT_POWER_SAVE };
enum pld_bus_type { BUS };
enum { RPM_ACTIVE, RPM_SUSPENDING, RPM_SUSPENDED };
#define OL_TXRX_INVALID_PDEV_ID 255
#define ICNSS_MAGIC 7

struct device { int status, deferred, usage, resumes; };
struct hif_runtime_pm_ctx { qdf_atomic_t pm_state; int runtime_suspend_lock;
	struct { int request_resume, last_resume_rtpm_dbgid, runtime_get_err; } pm_stats; };
struct hif_softc { hif_pm_wake_irq_type wake_irq_type; };
struct hif_opaque_softc;
struct ce_tasklet_entry { void *hif_ce_state; int ce_id; };
struct pmo_wow_enable_params { int interface_pause, resume_trigger; };
struct pmo_psoc_priv_obj { struct { atomic_t wow_initial_wake_up; } wow; };
struct wlan_objmgr_psoc { int x; };
struct hdd_context { int driver_status; qdf_time_t runtime_resume_start_time_stamp, runtime_suspend_done_time_stamp;
	struct wlan_objmgr_psoc *psoc; };
struct pld_driver_ops { int (*runtime_resume)(struct device *, int); };
struct pld_context { struct pld_driver_ops *ops; };
struct icnss_driver_ops { int (*runtime_resume)(struct device *); };
struct icnss_priv { int device_id, magic; unsigned long state; struct icnss_driver_ops *ops; };
struct wiphy { int x; };
struct osif_psoc_sync { int x; };

static struct device D;
static struct hif_softc scn = { HIF_PM_CE_WAKE };
static struct hif_runtime_pm_ctx rpm;
static struct pmo_psoc_priv_obj P;
static struct wlan_objmgr_psoc psoc;
static struct hdd_context H = { .driver_status = DRIVER_MODULES_ENABLED, .psoc = &psoc };
static struct pld_driver_ops pld_ops;
static struct pld_context pld = { &pld_ops };
static struct icnss_driver_ops icnss_ops;
static struct icnss_priv icnss = { WCN6750_DEVICE_ID, ICNSS_MAGIC, 0, &icnss_ops };
static int step, irq_at, wake_at, pause_at, irq_done, wake_done, fail_at, stage, failures, controls;
static int in_wake, wake_steps, wake_paused, armed;
static ucontext_t suspend_cpu, wake_cpu;
static char wake_stack[1 << 16];
static int pmo_status, recovering, op_errno, inner_errno, starts, stops, shut, inner;

static void step_hook(void);
#define LOG(...) step_hook()
#define pmo_enter() step_hook()
#define pmo_exit() step_hook()
#define pmo_err LOG
#define pmo_debug LOG
#define hdd_debug(...) ((void)0)
#define hdd_err(...) ((void)0)
#define icnss_pr_err(...) ((void)0)
#define icnss_pr_vdbg(...) ((void)0)
#define hif_info(...) ((void)0)
#define hif_info_high(...) ((void)0)
#define hif_err(...) ((void)0)
#define rtpm_string_from_dbgid(x) ""
#define PMO_CORE_PSOC_RUNTIME_PM_QDF_BUG(x) do { if (x) failures++; } while (0)
#define HIF_GET_SOFTC(x) ((struct hif_softc *)(x))
#define GET_HIF_OPAQUE_HDL(x) ((struct hif_opaque_softc *)(x))
#define hif_bus_get_rpm_ctx(x) (&rpm)
#define hif_bus_get_dev(x) (&D)
#define hif_pci_pm_runtime_enabled(x) true
#define hif_pm_stats_runtime_get_record(s, i) ((void)0)
#define qdf_atomic_read(p) ((p)->v)
#define qdf_atomic_set(p, x) ((p)->v = (x))
#define qdf_get_log_timestamp_usecs() 0
#define qdf_status_to_os_return(s) ((s) ? -EPERM : 0)
#define qdf_status_from_os_return(e) ((e) ? QDF_STATUS_E_FAILURE : 0)
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define cds_get_context(i) ((void *)&H)
#define cds_is_driver_recovering() recovering
#define cds_get_driver_state() 0
#define hdd_is_runtime_pm_enabled(h) true
#define policy_mgr_get_connection_count(p) 1
#define wlan_cm_roam_runtime_resume(p) ((void)0)    /* test-roam-start-retry.py */
#define hdd_bus_bw_compute_timer_try_start(h) ((void)0)
#define hdd_pld_runtime_resume_cb NULL
#define ucfg_pmo_psoc_bus_runtime_resume(p, c) pmo_status
#define pld_get_global_context() (&pld)
#define dev_get_drvdata(d) (&icnss)
#define icnss_is_smp2p_valid(p, s) false
#define icnss_pci_set_suspended(p, v) ((void)0)
#define wiphy_dev(w) (&D)
#define pmo_psoc_get_priv(p) (&P)
#define pmo_psoc_put_ref(p) step_hook()
#define pmo_core_psoc_get_hif_handle(p) ((void *)&scn)
#define pmo_core_psoc_get_dp_handle(p) ((void *)&scn)
#define pmo_core_psoc_get_txrx_handle(p) 0
#define pmo_core_psoc_get_htc_handle(p) ((void *)&scn)
#define hif_pm_set_link_state(h, s) step_hook()
#define cdp_rx_get_pending(s) (stage_fail())
#define dp_unused 0

/* interrupts are off while the lock is held: nothing arrives in between */
static void qdf_spin_lock_irqsave(int *l) { step_hook(); if (*l) failures++; *l = 1; }
static void qdf_spin_unlock_irqrestore(int *l) { *l = 0; step_hook(); }
static int stage_fail(void) { step_hook(); return ++stage == fail_at; }
#define STAGE(n) static int n##_(void) { return stage_fail() ? -16 : 0; }
#define pmo_psoc_get_ref(p) (step_hook(), 0)
static int undo(void) { step_hook(); return 0; }
#define hif_pre_runtime_suspend(h) (rpm.pm_state.v = HIF_PM_RUNTIME_STATE_SUSPENDING, stage_fail())
#define cdp_runtime_suspend(s, p) stage_fail()
#define htc_runtime_suspend(h) stage_fail()
#define pmo_tgt_psoc_set_runtime_pm_inprogress(p, on) ((on) ? stage_fail() : undo())
#define pmo_core_psoc_configure_suspend(p, r) stage_fail()
/* the target may wake the host only after this: the flag of the last round is cleared there */
#define pmo_core_psoc_bus_suspend_req(p, t, w) (pmo_core_update_wow_initial_wake_up(&P, 0), armed = 1, stage_fail())
#define hif_runtime_suspend(h) stage_fail()
#define pmo_core_txrx_suspend(p) stage_fail()
#define hif_try_prevent_ep_vote_access(h) stage_fail()
#define hif_process_runtime_suspend_success(h) qdf_atomic_set(&rpm.pm_state, HIF_PM_RUNTIME_STATE_SUSPENDED)
#define hif_process_runtime_suspend_failure(h) qdf_atomic_set(&rpm.pm_state, HIF_PM_RUNTIME_STATE_ON)
#define pmo_core_txrx_resume(p) undo()
#define hif_runtime_resume(h) undo()
#define pmo_core_psoc_bus_resume_req(p, t) undo()
#define pmo_core_psoc_configure_resume(p, r) undo()
#define cdp_runtime_resume(s, p) undo()
#define htc_runtime_resume(h) undo()
static irqreturn_t ce_dispatch_interrupt(int id, void *t) { return 1; }

/* the PM core of 6.12, drivers/base/power/runtime.c: a request during the suspend is deferred */
static int icnss_pm_runtime_resume(struct device *dev);
static int rpm_resume(struct device *d)
{
	int ret;

	if (d->status == RPM_ACTIVE)
		return 1;
	d->resumes++;
	ret = icnss_pm_runtime_resume(d);
	d->status = ret ? RPM_SUSPENDED : RPM_ACTIVE;
	return ret;
}
static int hif_pm_request_resume(struct device *d)
{
	if (d->status == RPM_SUSPENDING)
		d->deferred = 1;
	else
		rpm_resume(d);
	return 0;
}
static int pm_runtime_get_sync(struct device *d) { d->usage++; return rpm_resume(d); }
static int hif_pm_runtime_put(struct hif_opaque_softc *h, int id) { D.usage--; return 0; }
static int osif_psoc_sync_op_start(struct device *d, struct osif_psoc_sync **s) { starts += !op_errno; return op_errno; }
static void osif_psoc_sync_op_stop(struct osif_psoc_sync *s) { stops++; }
static int _wlan_hdd_cfg80211_resume_wlan(struct wiphy *w) { inner++; return inner_errno; }

@FUNCTIONS@

static struct ce_tasklet_entry entry = { &scn, 2 };
/* The wake message is handled on another CPU, which may pause at each of its own points until the suspend is over. */
static void wake_main(void)
{
	pmo_core_psoc_handle_initial_wake_up(&psoc);
	in_wake = wake_paused = 0;
	wake_done = 1;
	swapcontext(&wake_cpu, &suspend_cpu);
}
static void wake_run(void)
{
	in_wake = 1;
	if (!wake_paused) {
		getcontext(&wake_cpu);
		wake_cpu.uc_stack.ss_sp = wake_stack; wake_cpu.uc_stack.ss_size = sizeof(wake_stack);
		makecontext(&wake_cpu, wake_main, 0);
	}
	swapcontext(&suspend_cpu, &wake_cpu);
}

static void step_hook(void)
{
	static int busy;

	if (in_wake) {
		if (!rpm.runtime_suspend_lock && ++wake_steps == pause_at) {
			in_wake = 0;
			wake_paused = 1;
			swapcontext(&wake_cpu, &suspend_cpu);
		}
		return;
	}
	if (busy || rpm.runtime_suspend_lock || !armed)
		return;
	busy = 1;
	step++;
	if (!irq_done && step >= irq_at) {
		irq_done = 1;
		hif_ce_interrupt_handler(1, &entry);
	}
	if (irq_done && !wake_done && !wake_paused && step >= wake_at)
		wake_run();
	busy = 0;
}

static void check(bool ok, const char *what) { controls++; if (!ok) { failures++; printf("FAIL %s\n", what); } }

static int runtime_suspend(int irq, int wake, int fail, int pause)
{
	char what[160];
	int ret, steps;

	memset(&D, 0, sizeof(D)); memset(&rpm, 0, sizeof(rpm));
	step = stage = irq_done = wake_done = armed = in_wake = wake_steps = wake_paused = 0;
	pause_at = pause; irq_at = irq; wake_at = wake; fail_at = fail; pmo_status = recovering = 0;
	D.status = RPM_SUSPENDING;
	rpm.pm_state.v = HIF_PM_RUNTIME_STATE_ON;
	ret = pmo_core_psoc_bus_runtime_suspend(&psoc, NULL);
	steps = step;
	D.status = ret ? RPM_ACTIVE : RPM_SUSPENDED;
	if (!ret && D.deferred)
		rpm_resume(&D);
	while (!wake_done && armed)   /* what did not arrive or finish yet does it now */
		if (wake_paused)
			wake_run();
		else
			step = 1000, step_hook();
	snprintf(what, sizeof(what), "wake message lost: interrupt at %d, message at %d, paused at %d, failing step %d", irq, wake, pause,
		 fail);
	check(D.status == RPM_ACTIVE, what);
	return steps;
}

int main(void)
{
	struct wiphy w;
	int irq, wake, fail, pause, r, i, ret, steps;

	icnss_ops.runtime_resume = pld_ipci_runtime_resume;
	pld_ops.runtime_resume = (int (*)(struct device *, int))wlan_hdd_pld_runtime_resume;

	steps = runtime_suspend(1000, 1000, 0, 0);
	check(steps > 8 && steps < 40, "the sweep does not cover the suspend");
	for (fail = 0; fail < 12; fail++)
		for (irq = 1; irq <= 40; irq++)
			for (wake = irq; wake <= 41; wake++)
				for (pause = 0; pause < 8; pause++)
					runtime_suspend(irq, wake, fail, pause);

	for (r = 0; r < 2; r++)
		for (i = 0; i < 2; i++) {
			memset(&D, 0, sizeof(D)); D.status = RPM_SUSPENDED;
			recovering = r; pmo_status = i ? QDF_STATUS_E_FAILURE : 0;
			ret = hif_pm_runtime_get_sync((void *)&scn, RTPM_ID_TEST);
			if (i && !r)
				check(ret < 0 && D.status == RPM_SUSPENDED && !D.usage,
				      "failed runtime resume: the caller is told that the bus is awake");
			else
				check(!ret && D.status == RPM_ACTIVE && D.usage == 1, "runtime resume refused without a fault");
		}

	for (r = 0; r < 2; r++)
		for (i = 0; i < 6; i++) {
			recovering = r;
			op_errno = (int[]){ 0, -EAGAIN, -EINVAL }[i % 3];
			inner_errno = i / 3 ? -EIO : 0;
			starts = stops = inner = 0;
			ret = wlan_hdd_cfg80211_resume_wlan(&w);
			shut = !!ret;   /* wiphy_resume(): if (ret) cfg80211_shutdown_all_interfaces() */
			check(shut == (op_errno ? !r : !!inner_errno), "system resume: interfaces shut down, or an error hidden");
			check(starts == stops && inner == starts, "system resume: operation not balanced");
		}
	printf("SUMMARY steps=%d controls=%d failures=%d\n", steps, controls, failures);
	return failures != 0;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w",
                        t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY steps=" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
kinds = {}
for line in out.splitlines():
    kinds.setdefault(line.split(":")[0], []).append(line)
for lines in kinds.values():
    print(lines[0] + (f"  ({len(lines)} times)" if len(lines) > 1 else ""))
if rc:
    sys.exit("a wake-up, an error or the interfaces are lost")

flag = "\tpmo_core_update_wow_initial_wake_up(psoc_ctx, 1);\n"
ask = "\t\thif_pm_runtime_check_and_request_resume(hif_ctx);\n"
mistakes = {
    "the wake message only sets the flag": (ask, "\t\t;\n"),
    "the state is read before the flag is set": (flag, "\thif_pm_runtime_check_and_request_resume((void *)&scn);\n"
                                                 "\tpmo_enter();\n" + flag + "\treturn;\n"),
    "the suspend does not look at the flag": ("if (pmo_core_get_wow_initial_wake_up(psoc_ctx)) {", "if (0) {"),
    "the runtime resume always succeeds": ("return qdf_status_to_os_return(status);", "return 0;"),
    "every resume error is hidden": ("\t\tif (cds_is_driver_recovering()) {\n\t\t\thdd_debug(\"resume",
                                     "\t\tif (1) {\n\t\t\thdd_debug(\"resume"),
    "the recovery is ignored": ("\t\tif (cds_is_driver_recovering()) {\n\t\t\thdd_debug(\"resume",
                                "\t\tif (0) {\n\t\t\thdd_debug(\"resume"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
