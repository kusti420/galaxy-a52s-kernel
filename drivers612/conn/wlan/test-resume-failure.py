#!/usr/bin/env python3
"""A system resume, or the way back of a refused suspend, which cannot wake the chip leaves a running host and exactly one
firmware restart.

Runs the real callbacks (bus resume, cfg80211 suspend and resume), PMO and the recovery request of CDS. The threads, the platform driver and
the locks around them are models. Recovery and unload begin at every point of the resume where the source looks at them.
Then the same with planted mistakes, each of them has to be found.
Usage: test-resume-failure.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qcacld-3.0"


def fn(path, name, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert found or not need, name
    return found[0] if found else ""


def cut(path, pattern):
    found = re.findall(pattern, (S / path).read_text(errors="replace"), re.M | re.S)
    assert len(found) == 1, pattern
    return found[0] + "\n"


HDD, PMO = "core/hdd/src/", "components/pmo/core/src/wlan_pmo_suspend_resume.c"
CDS_H, CDS = "core/cds/inc/cds_api.h", "core/cds/src/cds_api.c"
code = "\n".join(
    [cut(CDS_H, r"^enum cds_driver_state \{.*?^\};"), cut(CDS_H, r"^#define __CDS_IS_DRIVER_STATE\(.*?\n(?=\n)"),
     cut(CDS_H, r"^#define cds_trigger_recovery\(reason\) \\\n[^\n]*")]
    + [fn(CDS, n) for n in ("cds_set_driver_state", "cds_clear_driver_state", "cds_get_driver_state")]
    + [fn(CDS_H, n) for n in ("cds_is_driver_unloading", "cds_is_driver_recovering", "cds_is_driver_in_bad_state",
                              "cds_is_load_or_unload_in_progress", "cds_set_recovery_in_progress")]
    + [fn(CDS, n) for n in ("cds_is_fw_down", "cds_force_assert_target_via_pld", "cds_force_assert_target",
                            "cds_trigger_recovery_handler", "cds_trigger_recovery_work", "__cds_trigger_recovery",
                            "cds_trigger_recovery_psoc")]
    + [fn("components/pmo/dispatcher/src/wlan_pmo_obj_mgmt_api.c", "pmo_resume_all_components"),
       fn("components/pmo/dispatcher/src/wlan_pmo_obj_mgmt_api.c", "pmo_suspend_all_components")]
    + [fn(PMO, n) for n in ("pmo_core_psoc_configure_resume", "pmo_core_psoc_user_space_resume_req", "pmo_core_psoc_user_space_suspend_req",
                            "pmo_core_psoc_send_host_wakeup_ind_to_fw", "pmo_core_psoc_disable_wow_in_fw",
                            "pmo_core_psoc_bus_resume_req")]
    + [fn(HDD + "wlan_hdd_main.c", "__wlan_hdd_validate_context"), fn(HDD + "wlan_hdd_driver_ops.c", "wlan_hdd_bus_resume")]
    + [fn(HDD + "wlan_hdd_power.c", n, n != "hdd_resume_host") for n in (
        "wlan_hdd_rx_thread_resume", "hdd_return_suspend_vote", "hdd_resume_wlan", "hdd_resume_host",
        "__wlan_hdd_cfg80211_resume_wlan", "_wlan_hdd_cfg80211_resume_wlan", "wlan_hdd_cfg80211_resume_wlan",
        "hdd_suspend_cb", "hdd_suspend_wlan", "__wlan_hdd_cfg80211_suspend_wlan", "_wlan_hdd_cfg80211_suspend_wlan",
        "wlan_hdd_cfg80211_suspend_wlan")])

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#undef errno	/* a local variable in the driver */
#define BIT(n) (1 << (n))
typedef int QDF_STATUS;
typedef unsigned long qdf_time_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NULL_VALUE, QDF_STATUS_E_AGAIN, QDF_STATUS_E_FAILURE, QDF_STATUS_E_TIMEOUT, QDF_STATUS_E_INVAL };
enum qdf_suspend_type { QDF_SYSTEM_SUSPEND, QDF_RUNTIME_SUSPEND };
enum qdf_hang_reason { QDF_REASON_UNSPECIFIED, QDF_RESUME_TIMEOUT };
enum { QDF_MODULE_ID_HDD, QDF_MODULE_ID_HIF, QDF_MODULE_ID_SOC, QDF_MODULE_ID_QDF_DEVICE, QDF_BUS_TYPE_SNOC, QDF_BUS_TYPE_IPCI,
	QDF_BUS_TYPE_PCI, PLD_REASON_DEFAULT, RTPM_ID_SUSPEND_RESUME, DRIVER_MODULES_CLOSED, DRIVER_MODULES_ENABLED, QDF_GLOBAL_FTM_MODE,
	QDF_GLOBAL_MONITOR_MODE, QDF_GLOBAL_MISSION_MODE, PMO_SUSPEND_NONE, PMO_SUSPEND_WOW, QDF_STA_MODE, QDF_MONITOR_MODE,
	NET_DEV_HOLD_RESUME_WLAN, WLAN_OSIF_POWER_ID, WLAN_WAKE_ALL_NETIF_QUEUE, WLAN_CONTROL_PATH, pmo_apps_resume, HDD_WLAN_EARLY_RESUME,
	PACKET_CAPTURE_MODE_DISABLE, PACKET_CAPTURE_MODE_MGMT, BBM_NON_PERSISTENT_POLICY, BBM_APPS_RESUME, OL_TXRX_PDEV_ID,
	PMO_RESUME_TIMEOUT, HIF_EP_VOTE_NONDP_ACCESS, HIF_EP_VOTE_DP_ACCESS, HIF_EP_VOTE_ACCESS_ENABLE, HIF_EP_VOTE_ACCESS_DISABLE,
	WLAN_UMAC_MAX_COMPONENTS = 4,
	QDF_SAP_MODE, QDF_P2P_GO_MODE, QDF_TDLS_MODE, BSS_START, SUSPEND_FAIL_RADAR, SUSPEND_FAIL_IPA, REASON_DEAUTH_NETWORK_LEAVING,
	SIR_MAC_MGMT_DEAUTH, MC_SUSPEND_EVENT, WLAN_WAIT_TIME_MCTHREAD_SUSPEND, NET_DEV_HOLD_CFG80211_SUSPEND_WLAN, NET_DEV_HOLD_SUSPEND_WLAN,
	WLAN_STOP_ALL_NETIF_QUEUE, pmo_apps_suspend, HDD_WLAN_EARLY_SUSPEND };
typedef int wlan_net_dev_ref_dbgid;
typedef void *mac_handle_t;
struct cfg80211_wowlan;
struct hdd_hostapd_state { int bss_state; };
struct hdd_ap_ctx { bool dfs_cac_block_tx; };
#define QDF_MAC_ADDR_BCAST_INIT { 0 }
struct csr_del_sta_params { struct { int x; } peerMacAddr; int reason_code, subtype; };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
struct device { int x; };
struct wlan_objmgr_psoc { bool leaving; };
struct wlan_objmgr_vdev { int x; };
struct hdd_adapter { int vdev_id, device_mode; };
struct config { int x; };
struct hdd_context { struct config *config; struct wlan_objmgr_psoc *psoc; void *pdev; struct device *parent_dev; int driver_status;
	bool is_scheduler_suspended, is_ol_rx_thread_suspended, is_wiphy_suspended, hdd_wlan_suspended, suspend_rtpm_vote, hdd_wlan_suspend_in_progress,
	enable_rxthread, enable_dp_rx_threads; struct { int resumes; } suspend_resume_stats; void *mac_handle; int mc_sus_event_var; };
struct wiphy { struct hdd_context *h; };
struct osif_psoc_sync { int x; };
struct bbm_params { int policy; union { int flag; } policy_info; };
struct ev { bool force_set; };
struct pmo_psoc_priv_obj { struct { struct ev target_resume; } wow; };
typedef QDF_STATUS (*pmo_psoc_suspend_handler)(struct wlan_objmgr_psoc *, void *);
struct wlan_pmo_ctx { int lock; pmo_psoc_suspend_handler pmo_resume_handler[4]; void *pmo_resume_handler_arg[4];
	pmo_psoc_suspend_handler pmo_suspend_handler[4]; void *pmo_suspend_handler_arg[4]; };
typedef struct { struct device *dev; int bus_type; } *qdf_device_t;
typedef int qdf_runtime_lock_t;
struct cds_recovery_call_info { const char *func; uint32_t line; } __cds_recovery_caller;
struct cds { uint32_t driver_state; enum qdf_hang_reason recovery_reason; int cds_recovery_wq, cds_recovery_work; };

enum point { NOWHERE, MODE, OFFLOADS, IPA, COMPONENT, WORKER, POINTS };
enum refusal { REFUSE_IPA, REFUSE_SCHEDULER, REFUSE_RX, REFUSE_DP, REFUSE_NO_VDEV, REFUSE_CAPTURE, REFUSE_WLAN, REFUSALS };
enum event { NOTHING, RECOVERY, UNLOAD, FW_DOWN };
static struct cds cds_ctx, *gp_cds_context = &cds_ctx;
static struct device dev;
static struct wlan_objmgr_psoc psoc;
static struct wlan_objmgr_vdev the_vdev;
static struct hdd_adapter A = { 0, QDF_STA_MODE };
static struct config cfg;
static struct hdd_context H;
static struct wiphy wiphy = { &H };
static struct pmo_psoc_priv_obj pmo;
static struct wlan_pmo_ctx the_pmo_ctx;
static struct { struct device *dev; int bus_type; } qdf_dev = { &dev, QDF_BUS_TYPE_IPCI };
static struct osif_psoc_sync the_sync;
static int bad, checks, module = 1;
static bool scheduler, rx, dp, mon, fw_down, work_pending, transition, target_asleep;	/* the threads: true = parked */
static int op, pmo_refs, dev_refs, vdev_refs, votes, locks, restarts, parked_at_restart, late, notified, component_calls, idle_timer;
static int hif_error, wake_error, wake_silent, txrx_error, failing_component, iface_open;
static enum point where; static enum event what;
static int requests, refusal = -1, way_back_component; static bool way_back_pmo;
static struct hdd_hostapd_state hapd; static struct hdd_ap_ctx ap;
static int refuse(enum refusal r);

#define check(c, ...) do { checks++; if (!(c)) { bad++; printf("FAIL %s: ", name); printf(__VA_ARGS__); puts(""); } } while (0)
static void happens(enum point p);
#define NOLOG(...) ((void)0)
#define hdd_enter() NOLOG()
#define hdd_exit() NOLOG()
#define pmo_enter() NOLOG()
#define pmo_exit() NOLOG()
#define hdd_info NOLOG
#define hdd_info_rl NOLOG
#define hdd_debug NOLOG
#define hdd_err NOLOG
#define hdd_err_rl NOLOG
#define pmo_err NOLOG
#define pmo_info NOLOG
#define pmo_debug NOLOG
#define pmo_fatal NOLOG
#define cds_err NOLOG
#define cds_info NOLOG
#define qdf_mtrace NOLOG
/* the release build has no PANIC_ON_BUG */
#define QDF_BUG(c) ((void)(c))
#define QDF_ASSERT(c) ((void)(c))
#define QDF_DEBUG_PANIC NOLOG
#define qdf_opmode_str(x) ""
#define wiphy_priv(w) ((w)->h)
#define wiphy_dev(w) (&dev)
#define wlan_hdd_validate_context(c) __wlan_hdd_validate_context(c, __func__)
#define wlan_hdd_validate_vdev_id(id) 0
#define osif_psoc_sync_op_start(d, p) (transition ? -EAGAIN : (op++, *(p) = &the_sync, 0))
#define osif_psoc_sync_op_stop(p) (op--)
#define hdd_for_each_adapter_dev_held_safe(c, a, n, id) for ((a) = &A, (n) = NULL, dev_refs++; (a); (a) = (n))
#define hdd_adapter_dev_put_debug(a, id) (dev_refs--)
#define hdd_disable_host_offloads(a, t) happens(OFFLOADS)
#define wlan_hdd_netif_queue_control(a, x, y) ((void)0)
#define hdd_disable_default_pkt_filters(a) 0
#define hdd_wlan_suspend_resume_event(x) ((void)0)
#define hdd_configure_sar_resume_index(c) ((void)0)
#define ucfg_ipa_resume(p) happens(IPA)
#define ucfg_pmo_psoc_user_space_resume_req pmo_core_psoc_user_space_resume_req
#define ucfg_pmo_psoc_bus_resume_req pmo_core_psoc_bus_resume_req
#define ucfg_pmo_resume_all_components(p, t) (late += !op, pmo_resume_all_components(p, t))
#define ucfg_pmo_core_txrx_resume(p) txrx_error
#define ucfg_pmo_notify_system_resume(p) (late += !op, notified++)
#define ucfg_pkt_capture_get_mode(p) (late += !op, PACKET_CAPTURE_MODE_MGMT)
#define hdd_get_adapter(c, m) (&A)
#define hdd_objmgr_get_vdev_by_user(a, id) (refuse(REFUSE_NO_VDEV) ? NULL : (vdev_refs++, &the_vdev))
#define hdd_objmgr_put_vdev_by_user(v, id) (vdev_refs--)
#define ucfg_pkt_capture_resume_mon_thread(v) (mon = false)
#define dp_txrx_resume(soc) (dp = false)
#define cds_resume_rx_thread() (rx = false)
#define scheduler_resume() (scheduler = false)
#define wlan_hdd_is_full_power_down_enable(c) false
#define hdd_get_conparam() QDF_GLOBAL_MISSION_MODE
#define hdd_is_any_interface_open(c) iface_open
#define hdd_psoc_idle_timer_start(c) (idle_timer++)
#define hif_pm_runtime_put(h, id) (votes--)
#define hdd_bbm_apply_independent_policy(c, p) ((void)0)
#define hif_bus_resume(h) hif_error
#define hif_bus_late_resume(h) 0
#define hif_system_pm_set_state_resuming(h) ((void)0)
#define hif_system_pm_set_state_on(h) ((void)0)
#define hif_system_pm_set_state_suspended(h) ((void)0)
#define cdp_bus_resume(s, p) 0
#define qdf_status_to_os_return(s) ((s) == QDF_STATUS_E_TIMEOUT ? -ETIMEDOUT : (s) == QDF_STATUS_E_AGAIN ? -EAGAIN : (s) ? -EPERM : 0)
#define hif_set_ep_intermediate_vote_access(h) 0
#define hif_set_ep_vote_access(h, a, b) ((void)0)
#define hif_latency_detect_timer_start(h) ((void)0)
#define hif_ipci_mark_ce2(h) ((void)0)
#define hif_ipci_report_ce2(h, s) ((void)0)
#define qdf_event_reset(e) ((void)0)
#define qdf_wait_for_event_completion(e, t) (wake_silent ? QDF_STATUS_E_TIMEOUT : 0)
#define qdf_get_log_timestamp_usecs() 0ul
#define qdf_trigger_self_recovery(p, r) cds_trigger_recovery_psoc(p, r, __func__, __LINE__)
#define pmo_tgt_psoc_send_host_wakeup_ind(p) wake_error
#define pmo_tgt_psoc_get_pending_cmnds(p) 0
#define pmo_tgt_psoc_get_host_credits(p) 0
#define pmo_tgt_update_target_suspend_flag(p, v) (target_asleep = (v))
#define pmo_tgt_update_target_suspend_acked_flag(p, v) ((void)0)
#define pmo_tgt_is_target_suspended(p) target_asleep
#define qdf_is_fw_down() fw_down
#define pmo_core_psoc_get_hif_handle(p) ((void *)&module)
#define pmo_psoc_get_priv(p) (&pmo)
#define pmo_core_is_wow_enabled(c) true
#define pmo_core_update_wow_initial_wake_up(c, v) ((void)0)
#define pmo_core_update_wow_enable_cmd_sent(c, v) ((void)0)
#define pmo_core_update_wow_bus_suspend(p, c, v) ((void)0)
#define pmo_core_disable_runtime_pm_offloads(p) ((void)0)
#define pmo_core_set_resume_dtim(p) ((void)0)
#define pmo_core_psoc_resume_target(p, c) 0
#define pmo_unpause_all_vdev(p, c) ((void)0)
#define pmo_psoc_get_ref(p) (late += !op, (p)->leaving ? QDF_STATUS_E_FAILURE : (pmo_refs++, 0))
#define pmo_psoc_put_ref(p) (pmo_refs--)
#define pmo_get_context() (&the_pmo_ctx)
#define qdf_spin_lock_bh(l) ((void)0)
#define qdf_spin_unlock_bh(l) ((void)0)
#define qdf_atomic_read(p) (*(p))
#define cds_is_self_recovery_enabled() true
#define cds_set_assert_target_in_progress(v) ((void)0)
#define cds_force_assert_target_via_wmi(q) QDF_STATUS_E_FAILURE
#define pld_is_fw_down(d) fw_down
#define pld_force_collect_target_dump(d) (-EOPNOTSUPP)
#define pld_force_assert_target(d) (restarts++, parked_at_restart += scheduler || rx || dp || mon, 0)
#define pld_schedule_recovery_work(d, r) (restarts++)
#define qdf_runtime_lock_init(l) (*(l) = 0)
#define qdf_runtime_lock_deinit(l) ((void)0)
#define qdf_runtime_pm_prevent_suspend(l) (locks++, 0)
#define qdf_runtime_pm_allow_suspend(l) (locks--, 0)
#define qdf_queue_work(h, q, w) (requests++, work_pending = true)
#define hif_pm_runtime_get_sync(h, id) (votes++, 0)
#define hdd_psoc_idle_timer_stop(c) ((void)0)
#define pld_is_low_power_mode(d) false
#define hdd_is_recovery_failed(c) false
#define WLAN_HDD_GET_HOSTAP_STATE_PTR(a) (&hapd)
#define WLAN_HDD_GET_AP_CTX_PTR(a) (&ap)
#define wlan_hdd_inc_suspend_stats(c, r) ((void)0)
#define ucfg_pmo_get_enable_sap_suspend(p) true
#define ucfg_pmo_get_disconnect_sap_tdls_in_wow(p) false
#define hdd_softap_deauth_all_sta(a, h, p) ((void)(p))
#define ucfg_tdls_teardown_links_sync(p) ((void)0)
#define ucfg_p2p_cleanup_tx_by_psoc(p) ((void)0)
#define ucfg_p2p_cleanup_roc_by_psoc(p) ((void)0)
#define hdd_is_connection_in_progress(a, b) false
#define sme_ps_timer_flush_sync(m, v) ((void)0)
#define ucfg_pmo_suspend_all_components(p, t) pmo_suspend_all_components(p, t)
#define ucfg_ipa_suspend(p) refuse(REFUSE_IPA)
#define scheduler_register_hdd_suspend_callback(cb) ((void)(cb))
#define scheduler_set_event_mask(m) ((void)0)
#define scheduler_clear_event_mask(m) ((void)0)
#define scheduler_wake_up_controller_thread() ((void)0)
#define msecs_to_jiffies(m) (m)
#define complete(e) ((void)0)
#define wait_for_completion_timeout(e, t) (refuse(REFUSE_SCHEDULER) ? 0 : (scheduler = true))
#define wlan_hdd_rx_thread_suspend(c) (refuse(REFUSE_RX) ? -EINVAL : (rx = (c)->is_ol_rx_thread_suspended = true, 0))
#define dp_txrx_suspend(soc) (refuse(REFUSE_DP) ? QDF_STATUS_E_FAILURE : (dp = true, 0))
#define ucfg_pkt_capture_suspend_mon_thread(v) (refuse(REFUSE_CAPTURE) ? QDF_STATUS_E_FAILURE : (mon = true, 0))
#define hdd_enable_default_pkt_filters(a) 0
#define hdd_enable_host_offloads(a, t) ((void)0)
#define hdd_update_conn_state_mask(a, m) ((void)0)
#define hdd_configure_sar_sleep_index(c) ((void)0)
#define ucfg_pmo_psoc_user_space_suspend_req pmo_core_psoc_user_space_suspend_req
#define pmo_core_psoc_configure_suspend(p, r) (refuse(REFUSE_WLAN) ? QDF_STATUS_E_FAILURE : 0)
static int ucfg_pmo_get_suspend_mode(struct wlan_objmgr_psoc *p) { late += !op; happens(MODE); return PMO_SUSPEND_WOW; }
static void *cds_get_context(int id)
{
	return id == QDF_MODULE_ID_HDD ? (void *)&H : id == QDF_MODULE_ID_QDF_DEVICE ? (void *)&qdf_dev : (void *)&module;
}
@CODE@
static void begin(enum event e)
{
	if (e == RECOVERY)
		cds_set_recovery_in_progress(true);
	if (e == UNLOAD)
		cds_set_driver_state(CDS_DRIVER_STATE_UNLOADING);
	if (e == FW_DOWN)
		fw_down = true;
}

static void happens(enum point p)
{
	if (p == where)
		begin(what);
}

/* the suspend is refused here, and from now on the way back fails or somebody else takes the chip */
static int refuse(enum refusal r)
{
	if ((int)r != refusal)
		return 0;
	psoc.leaving = way_back_pmo;
	failing_component = way_back_component;
	begin(what);
	return 1;
}

static QDF_STATUS component(struct wlan_objmgr_psoc *p, void *arg)
{
	int i = (int)(intptr_t)arg;

	component_calls++;
	happens(COMPONENT);
	return i == failing_component ? QDF_STATUS_E_NULL_VALUE : QDF_STATUS_SUCCESS;
}

static void worker(void)
{
	happens(WORKER);
	if (work_pending) {
		work_pending = false;
		cds_trigger_recovery_work(&__cds_recovery_caller);
	}
}

/* what a completed system suspend leaves behind */
static void suspended(void)
{
	int i;

	for (i = 1; i < 4; i++) {
		the_pmo_ctx.pmo_resume_handler[i] = component;
		the_pmo_ctx.pmo_resume_handler_arg[i] = (void *)(intptr_t)i;
	}
	H.is_scheduler_suspended = H.is_ol_rx_thread_suspended = H.is_wiphy_suspended = H.hdd_wlan_suspended = true;
	scheduler = rx = dp = mon = target_asleep = true;
	H.suspend_rtpm_vote = true;
	votes++;
}

static void start(void)
{
	memset(&cds_ctx, 0, sizeof(cds_ctx));
	cds_set_driver_state(CDS_DRIVER_STATE_LOADED);
	H = (struct hdd_context){ .config = &cfg, .psoc = &psoc, .parent_dev = &dev, .driver_status = DRIVER_MODULES_ENABLED,
				  .enable_rxthread = true, .enable_dp_rx_threads = true };
	psoc.leaving = fw_down = work_pending = transition = false;
	op = pmo_refs = dev_refs = vdev_refs = votes = locks = restarts = requests = parked_at_restart = late = notified = component_calls = idle_timer = 0;
	hif_error = wake_error = wake_silent = txrx_error = failing_component = 0;
	iface_open = 1; where = NOWHERE; what = NOTHING; refusal = -1; way_back_pmo = false; way_back_component = 0;
	suspended();
}

static void running(const char *name, int want)
{
	check(!scheduler && !H.is_scheduler_suspended, "the scheduler stays parked");
	check(!rx && !dp && !H.is_ol_rx_thread_suspended, "RX threads stay parked");
	check(!mon, "the capture thread stays parked");
	check(!H.is_wiphy_suspended && !H.hdd_wlan_suspended, "the driver still says suspended");
	check(component_calls >= 3, "%d of 3 components resumed", component_calls);
	check(!votes && !H.suspend_rtpm_vote, "%d runtime PM votes left", votes);
	check(!pmo_refs && !dev_refs && !vdev_refs && !op && !locks, "references left: pmo %d dev %d vdev %d op %d lock %d", pmo_refs, dev_refs,
	      vdev_refs, op, locks);
	check(!late, "the psoc is used %d times outside of the operation", late);
	worker();
	check(restarts == want, "%d firmware restarts, not %d", restarts, want);
	check(!parked_at_restart, "the recovery meets a parked thread");
	check(!locks, "%d wakelocks left", locks);
}

static void settled(const char *name, int ret, int want)
{
	check(ret == 0, "cfg80211 gets %d and closes the interfaces", ret);
	running(name, want);
}

static void awake(void)
{
	start();
	H.is_scheduler_suspended = H.is_ol_rx_thread_suspended = H.is_wiphy_suspended = H.hdd_wlan_suspended = H.suspend_rtpm_vote = false;
	scheduler = rx = dp = mon = target_asleep = false;
	votes = 0;
}

static int bus_resume(void) { int ret; op++; ret = wlan_hdd_bus_resume(QDF_SYSTEM_SUSPEND); op--; return ret; }

int main(void)
{
	static const char *const at[] = { "", "before the wake", "after the check of the wake", "just before PMO", "in the components",
					  "before the worker" };
	static const char *const by[] = { "", "recovery", "unload", "firmware crash" };
	char name[120];
	int ret, e, p, k;

	strcpy(name, "good resume"); start();
	ret = bus_resume(); check(!ret && !target_asleep, "bus resume %d", ret);
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0);
	check(notified == 1 && H.suspend_resume_stats.resumes == 1 && !idle_timer, "not counted as a resume");
	strcpy(name, "good resume, no interface"); start(); iface_open = 0;
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0); check(idle_timer == 1, "no idle timer");

	strcpy(name, "PMO request fails"); start(); psoc.leaving = true;
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 1);
	check(!notified && !H.suspend_resume_stats.resumes, "counted as a resume");
	for (k = 1; k < 4; k++) {
		snprintf(name, sizeof(name), "component %d fails", k); start(); failing_component = k;
		ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 1);
	}

	for (e = RECOVERY; e <= FW_DOWN; e++) {
		snprintf(name, sizeof(name), "%s before the resume", by[e]); start(); begin(e);
		ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0);
		for (p = MODE; p < POINTS; p++)
			for (k = 0; k < 2; k++) {
				snprintf(name, sizeof(name), "%s %s, PMO %s", by[e], at[p], k ? "fails" : "works");
				start(); where = p; what = e; psoc.leaving = k;
				ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0);
			}
	}
	strcpy(name, "transition of the recovery"); start(); begin(RECOVERY); transition = true;
	check(!wlan_hdd_cfg80211_resume_wlan(&wiphy), "error during the recovery");

	strcpy(name, "two failures, one worker"); start(); psoc.leaving = true;
	wlan_hdd_cfg80211_resume_wlan(&wiphy); suspended();
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 1);
	strcpy(name, "second failure while the first is recovered"); suspended();
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 1);
	strcpy(name, "failure after a finished recovery"); cds_set_recovery_in_progress(false); suspended();
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 2);

	/* the bus resumes first; the worker runs before or after the cfg80211 resume */
	for (k = 0; k < 8; k++) {
		static const char *const step[] = { "HIF", "wake-up message", "wake-up answer", "TX/RX" };

		snprintf(name, sizeof(name), "bus resume: %s fails, worker %s", step[k / 2], k & 1 ? "first" : "last");
		start(); hif_error = k / 2 == 0 ? -EIO : 0; wake_error = k / 2 == 1; wake_silent = k / 2 == 2; txrx_error = k / 2 == 3 ? QDF_STATUS_E_FAILURE : 0;
		check(bus_resume(), "no error for the PM core");
		if (k & 1)
			worker();
		parked_at_restart = 0;	/* the shutdown of the recovery waits for the cfg80211 operation and wakes them itself */
		ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 1);
	}
	for (e = RECOVERY; e <= UNLOAD; e++) {
		snprintf(name, sizeof(name), "%s before the bus resume", by[e]); start(); begin(e); hif_error = -EIO;
		bus_resume(); ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0);
	}
	/* a refused suspend: cfg80211 gets the refusal and calls no resume */
	strcpy(name, "good suspend"); awake();
	ret = wlan_hdd_cfg80211_suspend_wlan(&wiphy, NULL);
	check(!ret && scheduler && rx && dp && mon && H.is_wiphy_suspended && H.hdd_wlan_suspended && votes == 1 && !requests, "not suspended: %d", ret);
	ret = wlan_hdd_cfg80211_resume_wlan(&wiphy); settled(name, ret, 0);
	for (p = 0; p < REFUSALS; p++)
		for (e = NOTHING; e <= FW_DOWN; e++)
			for (k = 0; k < 4; k++) {
				static const char *const by_whom[] = { "IPA", "the scheduler", "the RX thread", "the DP threads", "a missing vdev",
								       "the capture thread", "PMO" };
				/* after the refusal of IPA only the components have to come back, PMO is not asked */
				int want = e == NOTHING && (k & 2 || (k & 1 && p != REFUSE_IPA));

				snprintf(name, sizeof(name), "suspend refused by %s, %s, way back: %s", by_whom[p], e ? by[e] : "no owner",
					 k == 0 ? "good" : k == 1 ? "PMO fails" : k == 2 ? "component fails" : "both fail");
				awake(); refusal = p; what = e; way_back_pmo = k & 1; way_back_component = k & 2 ? 1 : 0;
				ret = wlan_hdd_cfg80211_suspend_wlan(&wiphy, NULL);
				check(ret == -ETIME, "the refusal became %d", ret);
				check(requests == want, "%d recovery requests, not %d", requests, want);
				running(name, want);
			}
	strcpy(name, "two refused suspends, one worker"); awake(); refusal = REFUSE_DP; way_back_component = 1;
	wlan_hdd_cfg80211_suspend_wlan(&wiphy, NULL);
	ret = wlan_hdd_cfg80211_suspend_wlan(&wiphy, NULL); check(ret == -ETIME, "the refusal became %d", ret); running(name, 1);
	ret = wlan_hdd_cfg80211_suspend_wlan(&wiphy, NULL); check(ret == -EAGAIN, "suspend during the recovery: %d", ret);
	running(name, 1);
	printf("SUMMARY checks=%d failed=%d\n", checks, bad);
	return !!bad;
}
"""

mistakes = {
    "a failure returns before the host runs": ("\tstatus = hdd_resume_host(hdd_ctx);\n\tif (errno ||", "\tstatus = 0;\n\tif (!errno)\n\t\tstatus = hdd_resume_host(hdd_ctx);\n\tif (errno ||"),
    "no recovery is requested": ("\t\t\tcds_trigger_recovery(QDF_RESUME_TIMEOUT);\n", "\t\t\t;\n"),
    "the error goes to cfg80211": ("\t\t\tcds_trigger_recovery(QDF_RESUME_TIMEOUT);\n\t\texit_code = 0;", "\t\t\tcds_trigger_recovery(QDF_RESUME_TIMEOUT);\n\t\texit_code = -EIO;"),
    "a good resume requests a recovery": ("\tif (errno || QDF_IS_STATUS_ERROR(status)) {", "\tif (1) {"),
    "component errors are ignored": ("\tif (errno || QDF_IS_STATUS_ERROR(status)) {", "\tif (errno) {"),
    "a running recovery leaves the host parked": ("Resuming the host only\");\n\t\thdd_resume_host(hdd_ctx);\n", "Resuming the host only\");\n"),
    "a running recovery is an error": ("\tif (errno && errno != -EAGAIN)\n", "\tif (errno)\n"),
    "the wiphy stays suspended": ("\thdd_ctx->is_wiphy_suspended = false;\n\thdd_ctx->hdd_wlan_suspended = false;\n", "\thdd_ctx->hdd_wlan_suspended = false;\n"),
    "a later component hides the failure": ("\t\t\tif (QDF_IS_STATUS_SUCCESS(status))\n\t\t\t\tstatus = resume_status;\n\t\t}\n", "\t\t}\n\t\tstatus = resume_status;\n"),
    "a failed way back has no owner": ("\t\t\terrno, status);\n\t\tcds_trigger_recovery(QDF_RESUME_TIMEOUT);\n", "\t\t\terrno, status);\n"),
    "the way back ignores the wake": ("\terrno = hdd_resume_wlan();\nresume_all_components:", "\thdd_resume_wlan();\nresume_all_components:"),
    "the way back ignores the components": ("\tif ((errno || QDF_IS_STATUS_ERROR(status)) &&\n", "\tif (errno &&\n"),
    "the way back does not ask who owns the chip": (" &&\n\t    !wlan_hdd_validate_context(hdd_ctx)) {\n", ") {\n"),
    "the way back stops at the first error": ("\terrno = hdd_resume_wlan();\nresume_all_components:\n\tstatus = ucfg", "\terrno = hdd_resume_wlan();\nresume_all_components:\n\tstatus = errno ? 0 : ucfg"),
    "the refusal gets lost": ("\treturn -ETIME;\n", "\treturn 0;\n"),
    "the bus failure has no owner": ("\tcds_trigger_recovery(QDF_RESUME_TIMEOUT);\n\n\treturn status;\n", "\treturn status;\n"),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("a failed resume or refused suspend leaves Wi-Fi dead")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}" + (f" ({out.count('FAIL')})" if rc else ""))
    if not rc:
        sys.exit(1)
print("ok")
