#!/usr/bin/env python3
"""A refused system suspend, a resume and a recovery leave the scan permission and the psoc idle timer as they were.

Runs the real cfg80211 suspend and resume callbacks, the suspend and resume of the components (PMO), the handlers of the scan component
with the cancelling of the scans, the psoc idle timer and the re-init of a recovery. cfg80211 and the PM core are a model: no resume
follows a refused suspend. The suspend is refused at every point where the source can refuse it.
Then the same with planted mistakes, each of them has to be found.
Usage: test-refused-suspend-state.py SRC
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert found, name
    return found[0]


def cut(path, pattern):
    found = re.findall(pattern, (S / path).read_text(errors="replace"), re.M | re.S)
    assert len(found) == 1, pattern
    return found[0] + "\n"


HDD, SCAN, PMO = "qcacld-3.0/core/hdd/src/", "qca-wifi-host-cmn/umac/scan/", "qcacld-3.0/components/pmo/dispatcher/src/wlan_pmo_obj_mgmt_api.c"
UCFG = SCAN + "dispatcher/src/wlan_scan_ucfg_api.c"
code = "\n".join(
    [cut(SCAN + "dispatcher/inc/wlan_scan_public_structs.h", r"^enum scan_disable_reason \{.*?^\};")]
    + [fn(SCAN + "core/src/wlan_scan_main.h", n) for n in ("wlan_scan_psoc_set_disable", "wlan_scan_psoc_set_enable")]
    + [fn(SCAN + "dispatcher/src/wlan_scan_api.c", "wlan_scan_cancel")]
    + [fn(UCFG, n) for n in ("ucfg_scan_cancel_sync", "scan_cancel_pdev_scan", "ucfg_scan_suspend_handler", "ucfg_scan_resume_handler")]
    + [fn(PMO, n) for n in ("pmo_suspend_all_components", "pmo_resume_all_components")]
    + [fn(HDD + "wlan_hdd_main.c", n) for n in ("hdd_psoc_idle_timer_start", "hdd_psoc_idle_timer_stop")]
    + [fn(HDD + "wlan_hdd_power.c", n) for n in ("hdd_return_suspend_vote", "hdd_wlan_re_init", "hdd_resume_host",
        "__wlan_hdd_cfg80211_resume_wlan", "_wlan_hdd_cfg80211_resume_wlan", "wlan_hdd_cfg80211_resume_wlan",
        "__wlan_hdd_cfg80211_suspend_wlan", "_wlan_hdd_cfg80211_suspend_wlan", "wlan_hdd_cfg80211_suspend_wlan")]
    + [fn(HDD + "wlan_hdd_driver_ops.c", n) for n in ("__hdd_soc_recovery_reinit", "hdd_soc_recovery_reinit")])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#undef errno	/* a local variable in the driver */
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM, QDF_STATUS_E_TIMEOUT, QDF_STATUS_E_NULL_VALUE };
enum { QDF_MODULE_ID_HDD = 1, QDF_MODULE_ID_HIF, QDF_MODULE_ID_SOC, QDF_MODULE_ID_OS_IF, QDF_MODULE_ID_SCAN, RTPM_ID_SUSPEND_RESUME,
	DRIVER_MODULES_ENABLED, DRIVER_MODULES_CLOSED, QDF_GLOBAL_MISSION_MODE, QDF_GLOBAL_FTM_MODE, QDF_GLOBAL_MONITOR_MODE,
	PMO_SUSPEND_NONE, PMO_SUSPEND_WOW, PACKET_CAPTURE_MODE_DISABLE, OL_TXRX_PDEV_ID, QDF_RESUME_TIMEOUT, WLAN_OSIF_POWER_ID, QDF_MONITOR_MODE,
	TRACE_CODE_HDD_CFG80211_RESUME_WLAN, TRACE_CODE_HDD_CFG80211_SUSPEND_WLAN, NO_SESSION, QDF_STA_MODE, QDF_SAP_MODE, QDF_P2P_GO_MODE,
	QDF_P2P_CLIENT_MODE, QDF_TDLS_MODE, BSS_START, SUSPEND_FAIL_RADAR, SUSPEND_FAIL_IPA, REASON_DEAUTH_NETWORK_LEAVING, SIR_MAC_MGMT_DEAUTH,
	MC_SUSPEND_EVENT, WLAN_WAIT_TIME_MCTHREAD_SUSPEND, NET_DEV_HOLD_CFG80211_SUSPEND_WLAN, WIFI_POWER_EVENT_WAKELOCK_DRIVER_REINIT,
	WLAN_SVC_FW_CRASHED_IND, HDD_PCIE_GEN_SPEED_CHANGE_TIMEOUT_MS = 100, HDD_PSOC_IDLE_SHUTDOWN_SUSPEND_DELAY = 50, CFG_BUG_ON_REINIT_FAILURE_DEFAULT = 0,
	SSR_MAX_FAIL_CNT = 3, WLAN_UMAC_MAX_PDEVS = 2, WLAN_SCAN_ID, SCAN_NOT_IN_PROGRESS = 0, SCAN_IS_ACTIVE, INVAL_SCAN_ID, INVAL_VDEV_ID,
	WLAN_SCAN_CANCEL_PDEV_ALL, WLAN_SCAN_CANCEL_VDEV_ALL, WLAN_SCAN_CANCEL_HOST_VDEV_ALL, SCM_CANCEL_SCAN_WAIT_ITERATION = 5, SCM_CANCEL_SCAN_WAIT_TIME,
	WLAN_UMAC_COMP_SCAN = 3, COMP_LATER = 27, WLAN_UMAC_MAX_COMPONENTS = 33 };
enum wake_lock_reason { WIFI_POWER_EVENT_WAKELOCK_IFACE_CHANGE_TIMER };
enum qdf_suspend_type { QDF_SYSTEM_SUSPEND };
enum qdf_bus_type { QDF_BUS_TYPE_IPCI };
typedef int wlan_net_dev_ref_dbgid;
typedef void *mac_handle_t;
struct wiphy; struct cfg80211_wowlan; struct hif_bus_id; struct hdd_hostapd_state { int bss_state; }; struct hdd_ap_ctx { bool dfs_cac_block_tx; };
#define QDF_MAC_ADDR_BCAST_INIT { 0 }
struct csr_del_sta_params { struct { int x; } peerMacAddr; int reason_code, subtype; };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
struct device { int x; };
struct osif_psoc_sync { int x; };
struct wlan_scan_obj { uint32_t scan_disabled; };
struct wlan_objmgr_psoc { struct wlan_scan_obj scan; };
struct wlan_objmgr_pdev { int scans, refs; };
struct wlan_objmgr_vdev { struct wlan_objmgr_pdev *pdev; int refs; };
struct scan_cancel_request { struct wlan_objmgr_vdev *vdev; struct { int scan_id, pdev_id, vdev_id, req_type; } cancel_req; };
struct scheduler_msg { void *bodyptr; void *callback; void *flush_callback; };
struct hdd_adapter { int vdev_id, device_mode; };
struct config { bool bug_on_reinit_failure; uint32_t iface_change_wait_time; };
struct hdd_context { struct config *config; struct wlan_objmgr_psoc *psoc; void *pdev, *mac_handle; struct device *parent_dev; int driver_status, radio_index,
	psoc_idle_timeout_work, current_pcie_gen_speed, mc_sus_event_var; bool is_scheduler_suspended, is_wiphy_suspended, hdd_wlan_suspended, suspend_rtpm_vote,
	enable_rxthread, enable_dp_rx_threads, bt_coex_mode_set; struct { int resumes; } suspend_resume_stats; };
struct wiphy { struct hdd_context *h; };
typedef QDF_STATUS (*pmo_psoc_suspend_handler)(struct wlan_objmgr_psoc *, void *);
struct wlan_pmo_ctx { int lock; pmo_psoc_suspend_handler pmo_suspend_handler[33], pmo_resume_handler[33];
	void *pmo_suspend_handler_arg[33], *pmo_resume_handler_arg[33]; };

/* where the suspend is refused */
enum { NEVER, NO_HIF, NO_VOTE, NO_WOW, SCAN_NO_MEMORY, SCAN_NO_VDEV, SCAN_NO_REF, SCAN_NOT_POSTED, SCAN_TIMEOUT, LATER_COMPONENT, IPA, SCHEDULER, RX, DP,
	WLAN, TRANSITION, POINTS };
static const char *point_names[] = { "nowhere", "no HIF", "no vote", "no WoW", "scan: no memory", "scan: no vdev", "scan: no reference", "scan: not posted",
	"scan: timeout", "a later component", "IPA", "scheduler", "rx thread", "dp threads", "WLAN", "a transition" };
static struct device dev; static struct osif_psoc_sync sync_;
static struct wlan_objmgr_psoc psoc; static struct wlan_objmgr_pdev pdevs[2]; static struct wlan_objmgr_vdev vdevs[2] = { { &pdevs[0] }, { &pdevs[1] } };
static struct config cfg; static struct hdd_context H; static struct wiphy W = { &H }; static struct wlan_pmo_ctx pmo;
static int point, iface_open, timer, wakelock, votes, ops, comp, bad, checks, recovering, bad_state, fw_down, trans, start_fails, recoveries, cached, req_live, double_start;
static int re_init_fail_cnt;
static char what[200];
#define check(c, ...) do { checks++; if (!(c)) { if (bad++ < 12) { printf("FAIL %s: ", what); printf(__VA_ARGS__); puts(""); } } } while (0)
#define at(p) (point == (p))
#define NOP(...) ((void)0)
#define hdd_enter NOP
#define hdd_exit NOP
#define hdd_info NOP
#define hdd_info_rl NOP
#define hdd_debug NOP
#define hdd_err NOP
#define hdd_err_rl NOP
#define pmo_enter NOP
#define pmo_exit NOP
#define pmo_err NOP
#define pmo_fatal NOP
#define scm_err NOP
#define scm_info NOP
#define scm_debug NOP
#define pr_info NOP
#define pr_err NOP
#define qdf_mtrace NOP
#define QDF_BUG(c) ((void)(c))
#define QDF_ASSERT NOP
#define QDF_DEBUG_PANIC NOP
#define qdf_spin_lock_bh NOP
#define qdf_spin_unlock_bh NOP
/* scan */
#define wlan_psoc_get_scan_obj(p) (&(p)->scan)
#define qdf_mem_malloc_atomic(n) (at(SCAN_NO_MEMORY) ? NULL : (req_live++, calloc(1, n)))
#define qdf_mem_free(p) (req_live--, free(p))
#define wlan_objmgr_pdev_get_pdev_id(p) ((int)((p) - pdevs))
static struct wlan_objmgr_vdev *wlan_objmgr_pdev_get_first_vdev(struct wlan_objmgr_pdev *p, int id)
{
	struct wlan_objmgr_vdev *v = &vdevs[p - pdevs];

	if (at(SCAN_NO_VDEV)) return NULL;
	v->refs++;
	return v;
}
#define wlan_objmgr_vdev_try_get_ref(v, id) (at(SCAN_NO_REF) ? QDF_STATUS_E_FAILURE : ((v)->refs++, 0))
#define wlan_objmgr_vdev_release_ref(v, id) ((v)->refs--)
#define wlan_objmgr_get_pdev_by_id(p, i, id) (pdevs[i].refs++, &pdevs[i])
#define wlan_objmgr_pdev_release_ref(p, id) ((p)->refs--)
#define wlan_vdev_get_pdev(v) ((v)->pdev)
#define wlan_get_pdev_status(p) ((p)->scans ? SCAN_IS_ACTIVE : SCAN_NOT_IN_PROGRESS)
#define wlan_get_vdev_status(v) wlan_get_pdev_status((v)->pdev)
#define scm_disable_obss_pdev_scan NOP
#define scm_scan_cancel_req NULL
#define scm_scan_cancel_flush_callback NULL
#define qdf_sleep NOP
static QDF_STATUS scheduler_post_message(int a, int b, int c, struct scheduler_msg *m)
{
	struct scan_cancel_request *r = m->bodyptr;

	if (at(SCAN_NOT_POSTED)) return QDF_STATUS_E_FAILURE;
	if (!at(SCAN_TIMEOUT)) r->vdev->pdev->scans = 0;
	r->vdev->refs--; qdf_mem_free(r);
	return QDF_STATUS_SUCCESS;
}
/* pmo */
#define pmo_get_context() (&pmo)
#define ucfg_pmo_suspend_all_components pmo_suspend_all_components
#define ucfg_pmo_resume_all_components pmo_resume_all_components
#define ucfg_pmo_get_suspend_mode(p) (at(NO_WOW) ? PMO_SUSPEND_NONE : PMO_SUSPEND_WOW)
#define ucfg_pmo_notify_system_resume NOP
#define ucfg_pmo_get_enable_sap_suspend(p) true
#define ucfg_pmo_get_disconnect_sap_tdls_in_wow(p) false
static QDF_STATUS later_suspend(struct wlan_objmgr_psoc *p, void *a) { if (at(LATER_COMPONENT)) return QDF_STATUS_E_NULL_VALUE; comp++; return 0; }
static QDF_STATUS later_resume(struct wlan_objmgr_psoc *p, void *a) { comp = 0; return 0; }
/* hdd */
static void *cds_get_context(int id) { return id == QDF_MODULE_ID_HDD ? (void *)&H : id == QDF_MODULE_ID_HIF && at(NO_HIF) ? NULL : (void *)&dev; }
#define wiphy_priv(w) ((w)->h)
#define wiphy_dev(w) (&dev)
#define wlan_hdd_validate_context(c) (recovering || bad_state ? -EAGAIN : 0)
#define hdd_is_recovery_failed(c) (bad_state && !recovering)
#define osif_psoc_sync_op_start(d, p) (trans || at(TRANSITION) ? -EAGAIN : (ops++, *(p) = &sync_, 0))
#define osif_psoc_sync_op_stop(p) (ops--)
#define osif_psoc_sync_trans_resume(d, p) (*(p) = &sync_, 0)
#define osif_psoc_sync_trans_stop(p) (trans = 0)
#define hdd_start_complete NOP
#define qdf_is_driver_unloading() false
#define pld_is_low_power_mode(d) false
#define hif_pm_runtime_get_sync(c, id) (at(NO_VOTE) ? -EACCES : (votes++, 0))
#define hif_pm_runtime_put(c, id) (votes--, 0)
#define hdd_get_conparam() QDF_GLOBAL_MISSION_MODE
#define wlan_hdd_is_full_power_down_enable(c) false
#define hdd_is_any_interface_open(c) iface_open
#define hdd_is_connection_in_progress(a, b) false
#define hdd_for_each_adapter_dev_held_safe(c, a, n, id) for ((a) = (n) = NULL; (a); (a) = (n))
#define hdd_adapter_dev_put_debug NOP
#define wlan_hdd_validate_vdev_id(id) 0
#define wlan_hdd_inc_suspend_stats NOP
#define WLAN_HDD_GET_HOSTAP_STATE_PTR(a) ((struct hdd_hostapd_state *)(a))
#define WLAN_HDD_GET_AP_CTX_PTR(a) ((struct hdd_ap_ctx *)(a))
#define hdd_softap_deauth_all_sta(a, h, p) ((void)(p))
#define ucfg_tdls_teardown_links_sync NOP
#define ucfg_p2p_cleanup_tx_by_psoc NOP
#define ucfg_p2p_cleanup_roc_by_psoc NOP
#define sme_ps_timer_flush_sync NOP
#define ucfg_ipa_suspend(p) at(IPA)
#define scheduler_register_hdd_suspend_callback NOP
#define scheduler_set_event_mask NOP
#define scheduler_clear_event_mask NOP
#define scheduler_wake_up_controller_thread NOP
#define scheduler_resume NOP
#define msecs_to_jiffies(m) (m)
#define wait_for_completion_timeout(e, t) (!at(SCHEDULER))
#define wlan_hdd_rx_thread_suspend(c) (at(RX) ? -EINVAL : 0)
#define wlan_hdd_rx_thread_resume NOP
#define dp_txrx_suspend(s) at(DP)
#define dp_txrx_resume NOP
#define ucfg_pkt_capture_get_mode(p) PACKET_CAPTURE_MODE_DISABLE
#define ucfg_pkt_capture_suspend_mon_thread(v) 0
#define ucfg_pkt_capture_resume_mon_thread NOP
#define hdd_get_adapter(c, m) NULL
#define hdd_objmgr_get_vdev_by_user(a, id) NULL
#define hdd_objmgr_put_vdev_by_user NOP
#define hdd_suspend_wlan() (at(WLAN) ? -EINVAL : 0)
#define hdd_resume_wlan() 0
#define cds_trigger_recovery(r) (recoveries++)
#define cds_is_driver_recovering() recovering
/* the timer and its wake lock */
#define qdf_delayed_work_start(w, ms) (double_start += timer, timer = 1)
#define qdf_delayed_work_stop_sync(w) (timer = 0)
#define hdd_prevent_suspend_timeout(ms, r) (wakelock = 1)
#define hdd_allow_suspend(r) ((r) == WIFI_POWER_EVENT_WAKELOCK_IFACE_CHANGE_TIMER ? wakelock = 0 : 0)
#define hdd_prevent_suspend NOP
/* recovery */
#define cds_is_driver_in_bad_state() bad_state
#define cds_set_driver_in_bad_state(v) (bad_state = (v))
#define cds_set_recovery_in_progress(v) (recovering = (v))
#define qdf_is_fw_down() fw_down
#define hdd_soc_load_lock NOP
#define hdd_soc_load_unlock NOP
#define hdd_init_qdf_ctx(a, b, c, d) 0
#define check_for_probe_defer(e) (e)
#define hdd_get_first_valid_adapter(c) NULL
#define ucfg_mlme_get_sap_internal_restart(p, v) (*(v) = false)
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
static void hdd_handle_cached_commands(void);
@CODE@
/* hdd_wlan_start_modules() stops the timer first */
static int hdd_wlan_start_modules(struct hdd_context *c, bool reinit)
{
	hdd_psoc_idle_timer_stop(c);
	if (start_fails) return -EINVAL;
	c->driver_status = DRIVER_MODULES_ENABLED;
	return 0;
}
/* an interface which was closed during the recovery is closed now, the last one starts the timer */
static void hdd_handle_cached_commands(void)
{
	if (cached && iface_open) { iface_open = 0; if (H.driver_status == DRIVER_MODULES_ENABLED) hdd_psoc_idle_timer_start(&H); }
}
/* cfg80211 and the PM core */
static bool sleep_(void) { return !wlan_hdd_cfg80211_suspend_wlan(&W, NULL); }
static void wake(void) { check(!wlan_hdd_cfg80211_resume_wlan(&W), "the resume is an error"); }

static void begin(int open, int wait, int on, uint32_t disabled, int scans)
{
	memset(&H, 0, sizeof(H)); memset(pdevs, 0, sizeof(pdevs)); H.config = &cfg; H.psoc = &psoc; H.parent_dev = &dev; H.enable_rxthread = H.enable_dp_rx_threads = true;
	H.driver_status = on ? DRIVER_MODULES_ENABLED : DRIVER_MODULES_CLOSED; cfg.iface_change_wait_time = wait; psoc.scan.scan_disabled = disabled;
	pdevs[0].scans = scans & 1; pdevs[1].scans = scans >> 1; iface_open = open; point = NEVER;
	timer = wakelock = votes = ops = comp = recovering = bad_state = fw_down = trans = start_fails = recoveries = cached = req_live = double_start = 0;
	vdevs[0].refs = vdevs[1].refs = 0;
	if (on && !open) hdd_psoc_idle_timer_start(&H);
}
static void awake(uint32_t disabled, bool want_timer)
{
	check(psoc.scan.scan_disabled == disabled, "scan disabled %x, before %x", psoc.scan.scan_disabled, disabled);
	check(timer == want_timer && wakelock == want_timer, "timer %d wake lock %d, wanted %d", timer, wakelock, want_timer);
	check(!votes && !H.suspend_rtpm_vote, "%d votes", votes);
	check(!comp, "a component stays suspended");
	check(!ops && !req_live && !pdevs[0].refs && !pdevs[1].refs && !vdevs[0].refs && !vdevs[1].refs, "a reference is left");
	check(!double_start, "the timer was started twice");
}
static void suspends(void)
{
	static const uint32_t reasons[] = { 0, REASON_USER_SPACE, REASON_SYSTEM_DOWN | REASON_USER_SPACE };

	for (int open = 0; open < 2; open++) for (int wait = 0; wait <= 10000; wait += 10000) for (int on = 0; on < 2; on++)
	for (int r = 0; r < 3; r++) for (int scans = 0; scans < 4; scans++) for (int p = 0; p < POINTS; p++) {
		bool want = on && !open && wait, slept;

		snprintf(what, sizeof(what), "interface %d wait %d modules %d scans %d refused by %s", open, wait, on, scans, point_names[p]);
		begin(open, wait, on, reasons[r], scans); point = p;
		slept = sleep_();
		check(slept == (p == NEVER || (!on && p != TRANSITION) || (p >= SCAN_NO_MEMORY && p <= SCAN_TIMEOUT && !scans)), "slept %d", slept);
		if (slept) {
			check(!timer, "the timer runs in the suspend");
			check(psoc.scan.scan_disabled == (reasons[r] | (on ? REASON_SUSPEND : 0)), "asleep: scan disabled %x", psoc.scan.scan_disabled);
			point = NEVER; wake();
		}
		awake(reasons[r], want);
		check(!recoveries, "a recovery was requested");
		/* the next suspend works as if nothing had happened */
		point = NEVER; check(sleep_(), "the next suspend is refused"); wake(); awake(reasons[r], want);
	}
}
static void recoveries_(void)
{
	for (int open = 0; open < 2; open++) for (int wait = 0; wait <= 10000; wait += 10000) for (int down = 0; down < 2; down++)
	for (int fails = 0; fails < 2; fails++) for (int cache = 0; cache < 2; cache++) for (int tried = 0; tried < 2; tried++) {
		int rc; bool want;

		snprintf(what, sizeof(what), "recovery: interface %d wait %d firmware down again %d start fails %d cached close %d suspend tried %d", open, wait, down,
			 fails, cache, tried);
		begin(open, wait, 1, 0, 0);
		recovering = trans = 1; cached = cache; H.driver_status = DRIVER_MODULES_CLOSED;
		if (tried) check(!sleep_(), "suspend in a recovery");
		fw_down = down; start_fails = fails;
		rc = hdd_soc_recovery_reinit(&dev, NULL, NULL, QDF_BUS_TYPE_IPCI);
		check(!rc == !fails, "re-init: %d", rc);
		check(recovering == down, "recovering %d", recovering);
		want = !fails && !down && wait && (!open || cache);	/* a second recovery comes with its own re-init */
		awake(0, want);
		if (down) { fw_down = start_fails = 0; trans = 1; hdd_soc_recovery_reinit(&dev, NULL, NULL, QDF_BUS_TYPE_IPCI); awake(0, wait && (!open || cache)); }
	}
}
int main(void)
{
	pmo.pmo_suspend_handler[WLAN_UMAC_COMP_SCAN] = ucfg_scan_suspend_handler; pmo.pmo_resume_handler[WLAN_UMAC_COMP_SCAN] = ucfg_scan_resume_handler;
	pmo.pmo_suspend_handler[COMP_LATER] = later_suspend; pmo.pmo_resume_handler[COMP_LATER] = later_resume;
	suspends();
	recoveries_();
	printf("SUMMARY checks=%d bad=%d\n", checks, bad);
	return !!bad;
}
'''
ENABLE = "\t\t\twlan_scan_psoc_set_enable(psoc, REASON_SUSPEND);\n"
REFUSED = "\tif (errno && !hdd_is_any_interface_open(hdd_ctx) &&\n\t    hdd_ctx->driver_status == DRIVER_MODULES_ENABLED)\n"
AGAIN = "\t\tif (!hdd_is_any_interface_open(hdd_ctx))\n\t\t\thdd_psoc_idle_timer_start(hdd_ctx);\n"
mistakes = {
    "the scan stays disabled": (ENABLE, ""),
    "all reasons are cleared": (ENABLE, "\t\t\twlan_psoc_get_scan_obj(psoc)->scan_disabled = 0;\n"),
    "another reason is cleared": (ENABLE, ENABLE.replace("REASON_SUSPEND", "REASON_USER_SPACE")),
    "a suspend without a scan does not disable it": ("\twlan_scan_psoc_set_disable(psoc, REASON_SUSPEND);\n", ""),
    "the scan is allowed after every suspend": ("\t\t\treturn status;\n\t\t}\n\t}\n\n\treturn QDF_STATUS_SUCCESS;\n}\n",
        "\t\t\treturn status;\n\t\t}\n\t}\n" + ENABLE + "\n\treturn QDF_STATUS_SUCCESS;\n}\n"),
    "the earlier components are not resumed": ("\tfor (i -= 1; i >= 0; i--) {", "\tfor (i = -1; i >= 0; i--) {"),
    "a refused suspend forgets the timer": (REFUSED, "\tif (0)\n"),
    "the timer runs with an open interface": (REFUSED, REFUSED.replace("!hdd_is_any_interface_open(hdd_ctx)", "1")),
    "the timer runs without the modules": [(REFUSED, REFUSED.replace("errno && ", "").replace("\t    hdd_ctx->driver_status == DRIVER_MODULES_ENABLED", "\t    1"))],
    "the timer starts in every suspend": (REFUSED, REFUSED.replace("errno && ", "")),
    "a transition refusal forgets the timer": ("\terrno = op_errno ? op_errno :", "\tif (op_errno)\n\t\treturn op_errno;\n\terrno ="),
    "a recovery forgets the timer": (AGAIN, ""),
    "a recovery starts it with an open interface": (AGAIN, "\t\thdd_psoc_idle_timer_start(hdd_ctx);\n"),
    "a recovery starts it only with an open interface": (AGAIN, AGAIN.replace("!hdd", "hdd")),
    "a recovery starts it after the cached commands": (AGAIN + "\t\thdd_handle_cached_commands();\n", "\t\thdd_handle_cached_commands();\n" + AGAIN),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=120)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("a refused suspend or a recovery leaves the scan or the idle timer changed")
for name, change in mistakes.items():
    text = code
    for old, new in change if isinstance(change, list) else [change]:
        assert text.count(old) == 1, (name, text.count(old))
        text = text.replace(old, new)
    rc, out = run(text)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
