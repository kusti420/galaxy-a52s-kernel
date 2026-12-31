#!/usr/bin/env python3
"""The runtime PM vote of a system suspend comes back exactly once, through the HIF context which took it.

Runs the real cfg80211 suspend and resume wrappers, the re-init of a recovery, hdd_hif_close() and the runtime PM accounting of HIF.
Every sequence of suspends, resumes, recoveries, starts and stops up to LENGTH events is compared with the state it must leave.
Then the same with planted mistakes, each of them has to be found.
Usage: test-suspend-vote.py SRC
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth or not need, name
    return found[nth] if len(found) > nth else ""


P, D, H = ("qcacld-3.0/core/hdd/src/wlan_hdd_power.c", "qcacld-3.0/core/hdd/src/wlan_hdd_driver_ops.c",
           "qca-wifi-host-cmn/hif/src/hif_runtime_pm.c")
code = "\n".join(
    [fn(H, n) for n in ("hif_pci_pm_runtime_enabled", "hif_runtime_init", "hif_runtime_exit", "hif_pm_runtime_start", "hif_pm_runtime_stop",
                        "hif_pm_runtime_open", "hif_check_for_get_put_out_of_sync", "hif_pm_stats_runtime_get_record",
                        "hif_pm_stats_runtime_put_record", "hif_pm_runtime_put", "hif_pm_runtime_get_sync")]
    + [fn(P, "hdd_return_suspend_vote"), fn(D, "hdd_hif_close")]
    + [fn(P, n) for n in ("hdd_wlan_re_init", "_wlan_hdd_cfg80211_resume_wlan", "wlan_hdd_cfg80211_resume_wlan",
                          "_wlan_hdd_cfg80211_suspend_wlan", "wlan_hdd_cfg80211_suspend_wlan")])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#undef errno	/* a local variable in the driver */
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS };
enum { QDF_MODULE_ID_HIF, QDF_MODULE_ID_HDD, DRIVER_MODULES_ENABLED, DRIVER_MODULES_CLOSED, CFG_BUG_ON_REINIT_FAILURE_DEFAULT = 0,
	WIFI_POWER_EVENT_WAKELOCK_DRIVER_REINIT, WLAN_SVC_FW_CRASHED_IND, HIF_DISABLE_TYPE_REMOVE, QDF_GLOBAL_FTM_MODE, QDF_GLOBAL_MONITOR_MODE,
	QDF_TIMER_TYPE_WAKE_APPS, HIF_PM_RUNTIME_STATE_NONE, HIF_PM_RUNTIME_STATE_ON, HIF_PM_RUNTIME_STATE_SUSPENDING, HIF_PM_RUNTIME_STATE_SUSPENDED };
typedef enum { RTPM_ID_RESVERD, RTPM_ID_PM_STOP, RTPM_ID_SUSPEND_RESUME, RTPM_ID_MAX } wlan_rtpm_dbgid;
struct cfg { bool bug_on_reinit_failure; };
struct hdd_context { struct cfg *config; void *mac_handle, *psoc, *parent_dev; int radio_index, driver_status; bool bt_coex_mode_set, is_wiphy_suspended,
	hdd_wlan_suspended, suspend_rtpm_vote; };
struct wiphy { struct hdd_context *h; }; struct cfg80211_wowlan; struct hdd_adapter; struct osif_psoc_sync;
struct device { struct { int usage_count; } power; bool forbidden; };
struct list { int x; };
struct hif_runtime_pm_ctx { int runtime_lock, runtime_suspend_lock, pm_state, prevent_linkdown_lock, runtime_timer, delay; struct list prevent_suspend_list;
	struct { int runtime_get, runtime_put, allow_suspend, prevent_suspend, runtime_get_err, runtime_get_dbgid[RTPM_ID_MAX], runtime_put_dbgid[RTPM_ID_MAX];
		uint64_t runtime_get_timestamp_dbgid[RTPM_ID_MAX], runtime_put_timestamp_dbgid[RTPM_ID_MAX]; } pm_stats; };
struct hif_softc { struct { bool enable_runtime_pm; int runtime_pm_delay; } hif_config; struct hif_runtime_pm_ctx rpm; bool open, started; };
struct hif_opaque_softc;

static struct device the_dev;
static struct hif_softc pool[2], *hif;	/* a new HIF context never is the one before */
static struct cfg cf; static struct hdd_context h = { &cf }; static struct wiphy w = { &h };
static int bad, trans, recovering, refuse, start_fails, get_fails, out_of_sync, dead_hif, ini;
static long cases, runs;
static const char *names[]; static int seq[8], len;
#define check(c, ...) do { cases++; if (!(c)) { if (bad++ < 4) { printf("FAIL "); printf(__VA_ARGS__); printf(" | ini=%d:", ini); \
	for (int k = 0; k < len; k++) printf(" %s", names[seq[k]]); puts(""); } } } while (0)

#define NOP(...) ((void)0)
#define HIF_GET_SOFTC(c) ((struct hif_softc *)(c))
#define GET_HIF_OPAQUE_HDL(c) ((struct hif_opaque_softc *)(c))
static struct hif_runtime_pm_ctx *hif_bus_get_rpm_ctx(struct hif_softc *s) { if (!s->open) dead_hif++; return &s->rpm; }
#define hif_bus_get_dev(s) (&the_dev)
#define hif_get_conparam(s) 0
#define QDF_IS_EPPING_ENABLED(m) 0
#define atomic_read(p) (*(p))
#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_init(p) (*(p) = 0)
#define qdf_atomic_set(p, v) (*(p) = (v))
#define qdf_atomic_inc(p) ((*(p))++)
#define spin_lock_init NOP
#define qdf_spinlock_create NOP
#define hif_runtime_lock_init NOP
#define INIT_LIST_HEAD NOP
#define qdf_timer_init NOP
#define qdf_timer_free NOP
#define hif_runtime_pm_debugfs_create NOP
#define hif_runtime_pm_debugfs_remove NOP
#define hif_pm_runtime_sync_resume(c, id) ((void)0)
#define hif_pci_runtime_pm_warn NOP
#define hif_info NOP
#define hif_info_high NOP
#define hif_err NOP
#define qdf_get_log_timestamp() 0
#define qdf_is_fw_down() false
#define rtpm_string_from_dbgid(i) ""
#define QDF_DEBUG_PANIC(...) (out_of_sync++)
#define QDF_BUG NOP
#define hif_pm_runtime_mark_last_busy NOP
/* the PM core: forbid and allow hold one reference between them, and a system suspend holds one from prepare to complete */
#define pm_runtime_enabled(d) true
#define pm_runtime_set_autosuspend_delay NOP
#define pm_runtime_use_autosuspend NOP
#define pm_runtime_mark_last_busy NOP
#define pm_suspend_ignore_children NOP
#define pm_runtime_set_active NOP
#define pm_runtime_get_noresume(d) ((d)->power.usage_count++)
#define pm_runtime_put_noidle(d) ((d)->power.usage_count--)
#define hif_pm_runtime_put_auto(d) ((d)->power.usage_count--)
#define pm_runtime_get_sync(d) ((d)->power.usage_count++, get_fails ? -EACCES : 1)
static void pm_runtime_allow(struct device *d) { if (d->forbidden) d->power.usage_count--; d->forbidden = false; }
static void pm_runtime_forbid(struct device *d) { if (!d->forbidden) d->power.usage_count++; d->forbidden = true; }

static void *cds_get_context(int id) { return id == QDF_MODULE_ID_HDD ? (void *)&h : (void *)hif; }
#define wiphy_priv(w) ((w)->h)
#define wiphy_dev(w) NULL
#define osif_psoc_sync_op_start(d, p) (trans ? -EAGAIN : 0)
#define osif_psoc_sync_op_stop(p)
#define cds_is_driver_recovering() recovering
#define wlan_hdd_validate_context(c) (recovering ? -EAGAIN : 0)
#define pld_is_low_power_mode(d) 0
#define hdd_is_recovery_failed(c) 0
#define __wlan_hdd_cfg80211_suspend_wlan(w, x) (refuse ? -ETIME : 0)
#define __wlan_hdd_cfg80211_resume_wlan(w) 0
#define hdd_is_any_interface_open(c) 1
#define hdd_get_first_valid_adapter(c) NULL
#define ucfg_mlme_get_sap_internal_restart(p, v) (*(v) = false)
#define cds_set_target_ready NOP
#define hif_disable NOP
#define hdd_napi_destroy NOP
#define hdd_deinit_cds_hif_context() (hif = NULL)
static void hif_close(void *c);
#define ucfg_pmo_psoc_set_hif_handle NOP
#define hdd_debug NOP
#define hdd_err NOP
#define hdd_err_rl NOP
#define hdd_info NOP
#define hdd_psoc_idle_timer_start NOP
#define hdd_psoc_idle_timer_stop NOP
#define hdd_prevent_suspend NOP
#define hdd_allow_suspend NOP
#define hdd_dp_trace_init NOP
#define qdf_dp_trace_deinit NOP
#define hdd_update_hw_sw_info NOP
#define wlan_hdd_send_svc_nlink_msg NOP
#define hdd_start_all_adapters NOP
#define hdd_init_scan_reject_params NOP
#define sme_set_chip_pwr_save_fail_cb NOP
#define hdd_restore_thermal_mitigation_config NOP
#define hdd_restore_sar_config NOP
#define hdd_send_default_scan_ies NOP
#define hdd_restore_dual_sta_config NOP
#define hdd_ssr_restart_sap NOP
#define hdd_wlan_ssr_reinit_event NOP
static int hdd_wlan_start_modules(struct hdd_context *c, bool reinit);
@CODE@
static void hif_close(void *c) { hif_check_for_get_put_out_of_sync(c); ((struct hif_softc *)c)->open = false; }
/* the order of hdd_wlan_start_modules() and hdd_wlan_stop_modules(): the runtime PM starts last and stops first */
static int hdd_wlan_start_modules(struct hdd_context *c, bool reinit)
{
	static int next;

	if (start_fails == 1)
		return -ENOMEM;		/* hdd_hif_open() failed */
	hif = &pool[next ^= 1];
	memset(hif, 0xa5, sizeof(*hif));
	hif->open = true; hif->hif_config.enable_runtime_pm = ini;
	hif_pm_runtime_open(hif);
	if (start_fails == 2) {		/* the firmware does not answer */
		hdd_hif_close(c, hif);
		return -EINVAL;
	}
	hif_pm_runtime_start(hif);
	c->driver_status = DRIVER_MODULES_ENABLED;
	return 0;
}
static void stop_modules(void)
{
	if (h.driver_status != DRIVER_MODULES_ENABLED)
		return;
	hif_pm_runtime_stop(hif);
	hdd_hif_close(&h, hif);
	h.driver_status = DRIVER_MODULES_CLOSED;
}
enum { SUSPEND, REFUSED, NO_VOTE, RESUME, CRASH, CRASH_FAILS, CRASH_FAILS_LATE, CRASH_RESUME_FIRST, CRASH_RESUME_BETWEEN, CRASH_RESUME_FAILS, START, STOP, EVENTS };
static const char *names[] = { "suspend", "refused-suspend", "suspend-without-vote", "resume", "recovery", "failed-recovery", "late-failed-recovery",
	"recovery(resume,stop,start)", "recovery(stop,resume,start)", "failed-recovery(stop,resume)", "start", "stop" };
static bool asleep;

static void resume(void) { check(!wlan_hdd_cfg80211_resume_wlan(&w), "the resume is an error"); asleep = false; the_dev.power.usage_count--; }
static bool event(int e)
{
	bool on = h.driver_status == DRIVER_MODULES_ENABLED, was = h.suspend_rtpm_vote;
	int before = the_dev.power.usage_count;

	switch (e) {
	case SUSPEND: if (asleep) return false;
		the_dev.power.usage_count++; check(!wlan_hdd_cfg80211_suspend_wlan(&w, NULL), "the suspend is an error"); asleep = true;
		check(the_dev.power.usage_count == before + 1 + on && h.suspend_rtpm_vote == on, "suspend: %d votes", the_dev.power.usage_count - before - 1);
		return true;
	case REFUSED: case NO_VOTE: if (asleep || !on) return false;
		refuse = e == REFUSED; get_fails = e == NO_VOTE;
		the_dev.power.usage_count++; check(wlan_hdd_cfg80211_suspend_wlan(&w, NULL), "a refused suspend is no error"); the_dev.power.usage_count--; refuse = get_fails = 0;
		check(the_dev.power.usage_count == before && !was, "refused suspend: %d votes left", the_dev.power.usage_count - before);
		return true;
	case RESUME: if (!asleep) return false;
		resume(); return true;
	case START: if (on || asleep) return false;
		check(!hdd_wlan_start_modules(&h, false), "start"); return true;
	case STOP: if (!on || asleep) return false;
		stop_modules(); return true;
	}
	if (!on || (e >= CRASH_RESUME_FIRST && !asleep))
		return false;
	recovering = trans = 1;
	if (e == CRASH_RESUME_FIRST) resume();
	stop_modules();
	check(the_dev.power.usage_count == 2 + asleep && !h.suspend_rtpm_vote, "stopped: %d references, mark %d", the_dev.power.usage_count, h.suspend_rtpm_vote);
	if (e == CRASH_RESUME_BETWEEN || e == CRASH_RESUME_FAILS) resume();
	start_fails = e == CRASH_FAILS || e == CRASH_RESUME_FAILS ? 1 : e == CRASH_FAILS_LATE ? 2 : 0;
	check(!hdd_wlan_re_init() == !start_fails, "re-init");
	start_fails = recovering = trans = 0;
	return true;
}
static void state(void)
{
	bool on = h.driver_status == DRIVER_MODULES_ENABLED, vote = h.suspend_rtpm_vote;
	int held = on ? hif->rpm.pm_stats.runtime_get - hif->rpm.pm_stats.runtime_put : 0;

	check(the_dev.power.usage_count == (on && ini ? 0 : 2) + vote + asleep, "%d references of the device, vote %d", the_dev.power.usage_count, vote);
	check(held == vote, "the HIF counts %d votes, vote %d", held, vote);
	check(asleep || !vote, "awake with a vote");
	check(!out_of_sync, "a HIF went away out of sync");
	check(!dead_hif, "a closed HIF is used");
}
static void run(int depth)
{
	struct device d = the_dev; struct hif_softc p[2] = { pool[0], pool[1] }, *hp = hif; struct hdd_context hc = h; bool a = asleep;

	for (int e = 0; e < EVENTS; e++) {
		seq[depth] = e; len = depth + 1; out_of_sync = dead_hif = 0;
		if (event(e)) {
			runs++; state();
			if (depth + 1 < LENGTH) run(depth + 1);
		}
		the_dev = d; pool[0] = p[0]; pool[1] = p[1]; hif = hp; h = hc; asleep = a;
	}
}
int main(void)
{
	for (ini = 0; ini < 2; ini++) {
		memset(&the_dev, 0, sizeof(the_dev)); the_dev.power.usage_count = 2; the_dev.forbidden = true;	/* as the platform driver leaves it */
		h.driver_status = DRIVER_MODULES_CLOSED; hdd_wlan_start_modules(&h, false); len = 0; state();
		run(0);
		memset(&h, 0, sizeof(h)); h.config = &cf;
	}
	printf("SUMMARY runs=%ld checks=%ld bad=%d\n", runs, cases, bad);
	return !!bad;
}
'''
VOTE = "\thdd_return_suspend_vote(hdd_ctx);\n"
CLOSE = "\t/* a recovery during the suspend: the next HIF context has no vote */\n" + VOTE + "\n"
mistakes = {
    "the HIF goes away with the vote": (CLOSE, ""),
    "the re-init returns it instead": [(CLOSE, ""), ("\thdd_wlan_ssr_reinit_event();\n", "\thdd_wlan_ssr_reinit_event();\n" + VOTE)],
    "the re-init returns it once more": ("\thdd_wlan_ssr_reinit_event();\n", "\thdd_wlan_ssr_reinit_event();\n\thif_pm_runtime_put(cds_get_context(QDF_MODULE_ID_HIF), RTPM_ID_SUSPEND_RESUME);\n"),
    "it is returned after the HIF is gone": [(CLOSE, ""), ("\thif_close(hif_ctx);\n", "\thif_close(hif_ctx);\n" + VOTE)],
    "the closing forgets it": (CLOSE, "\thdd_ctx->suspend_rtpm_vote = false;\n"),
    "the mark is never cleared": ("\thdd_ctx->suspend_rtpm_vote = false;\n", ""),
    "the mark is never set": ("\t\thdd_ctx->suspend_rtpm_vote = true;\n", ""),
    "it is returned without a mark": ("\tif (!hdd_ctx->suspend_rtpm_vote)\n\t\treturn;\n", ""),
    "a refused suspend keeps it": ("\tif (errno) {\n" + "\t" + VOTE, "\tif (errno) {\n"),
    "the resume keeps it": (VOTE + "\n\t/* If Wifi is off, return success for system resume */\n", "\n\t/* If Wifi is off, return success for system resume */\n"),
    "a failed vote is marked": ("\t\tif (errno)\n\t\t\treturn errno;\n\t\thdd_ctx->suspend_rtpm_vote = true;\n",
                                "\t\thdd_ctx->suspend_rtpm_vote = true;\n\t\tif (errno)\n\t\t\treturn errno;\n"),
    "another reason is returned": ("\t\t\t   RTPM_ID_SUSPEND_RESUME);\n", "\t\t\t   RTPM_ID_PM_STOP);\n"),
}


def run(text, length):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", f"-DLENGTH={length}", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c",
                        "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=300)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code, 6)
print(out, end="")
if rc:
    sys.exit("a runtime PM vote is lost, returned twice or returned through another HIF")
for name, change in mistakes.items():
    text = code
    for old, new in change if isinstance(change, list) else [change]:
        assert text.count(old) == 1, (name, text.count(old))
        text = text.replace(old, new)
    rc, out = run(text, 4)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
