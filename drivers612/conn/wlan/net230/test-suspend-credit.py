#!/usr/bin/env python3
"""usage: test-suspend-credit.py components/pmo/core/src/wlan_pmo_suspend_resume.c
Runs the real pmo_core_enable_wow_in_fw(): no credit after the firmware acknowledged WoW must fail the
suspend, start one recovery and leave the host state as awake; every other outcome stays as it was."""
from pathlib import Path
import re, subprocess, sys, tempfile

src = Path(sys.argv[1]).read_text()
body = re.search(r"^static QDF_STATUS\npmo_core_enable_wow_in_fw\(.*?^}\n", src, re.M | re.S).group(0)
code = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define fallthrough __attribute__((fallthrough))
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, QDF_STATUS_E_AGAIN, QDF_STATUS_E_TIMEOUT };
enum qdf_suspend_type { QDF_SYSTEM_SUSPEND, QDF_RUNTIME_SUSPEND, QDF_UNIT_TEST_WOW_SUSPEND };
enum { PMO_WOW_INTERFACE_PAUSE_DEFAULT, PMO_WOW_INTERFACE_PAUSE_ENABLE, PMO_WOW_INTERFACE_PAUSE_DISABLE };
enum { PMO_WOW_RESUME_TRIGGER_DEFAULT, PMO_WOW_RESUME_TRIGGER_GPIO, PMO_WOW_RESUME_TRIGGER_HTC_WAKEUP };
enum { pmo_wow_state_legacy_d0, pmo_wow_state_unified_d0, pmo_wow_state_unified_d3 };
enum { WMI_WOW_FLAG_UNIT_TEST_ENABLE = 1, WMI_WOW_FLAG_DO_HTC_WAKEUP = 2, WMI_WOW_FLAG_ENABLE_DRV_PCIE_L1SS_SLEEP = 4,
       WMI_WOW_FLAG_SYSTEM_SUSPEND_WOW = 8, WMI_WOW_FLAG_MOD_DTIM_ON_SYS_SUSPEND = 16, WMI_WOW_FLAG_FORCED_DTIM_ON_SYS_SUSPEND = 32 };
enum { QDF_SUSPEND_TIMEOUT = 1, QDF_SUSPEND_NO_CREDIT };
#define PMO_WOW_REQUIRED_CREDITS 1
#define PMO_TARGET_SUSPEND_TIMEOUT 6000
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
struct event { bool force_set; };
struct pmo_psoc_cfg { bool d0_wow_supported, is_mod_dtim_on_sys_suspend_enabled, sta_forced_dtim; };
struct pmo_psoc_priv_obj { struct pmo_psoc_cfg psoc_cfg; struct { bool unified_wow; } caps;
	struct { struct event target_suspend; int wow_state; } wow; };
struct pmo_wow_enable_params { bool is_unit_test; int interface_pause, resume_trigger; };
struct pmo_wow_cmd_params { bool enable, can_suspend_link; int flags; };
struct wlan_objmgr_psoc { int x; };
enum { WORKS, SEND_FAILS, NO_ACK, NACK, NO_CREDIT, MODES };
static int mode, recoveries, reason, timer_stops; static bool suspended, acked, cmd_sent;
#define pmo_enter() do {} while (0)
#define pmo_exit() do {} while (0)
#define pmo_err(...) do {} while (0)
#define pmo_info(...) do {} while (0)
#define pmo_debug(...) do {} while (0)
#define pmo_core_psoc_get_hif_handle(p) ((void *)(p))
#define pmo_core_psoc_get_htc_handle(p) ((void *)(p))
#define qdf_event_reset(e) do {} while (0)
#define pmo_core_set_wow_nack(...) do {} while (0)
#define pmo_core_get_wow_nack(c) (mode == NACK)
#define pmo_core_get_wow_reason_code(c) 7
#define pmo_tgt_psoc_get_host_credits(p) (mode == NO_CREDIT ? 0 : 2)
#define pmo_tgt_psoc_get_pending_cmnds(p) 0
#define htc_can_suspend_link(h) true
#define qdf_is_drv_connected() false
#define hif_print_runtime_pm_prevent_list(h) do {} while (0)
#define htc_log_link_user_votes() do {} while (0)
#define pmo_tgt_psoc_send_wow_enable_req(p, q) (mode == SEND_FAILS ? QDF_STATUS_E_FAILURE : 0)
#define qdf_wait_for_event_completion(e, t) (mode == NO_ACK ? QDF_STATUS_E_TIMEOUT : 0)
#define hif_display_ctrl_traffic_pipes_state(h) do {} while (0)
#define hif_display_latest_desc_hist(h) do {} while (0)
#define htc_dump_counter_info(h) do {} while (0)
#define pmo_dump_wow_credits(h) do {} while (0)
#define WOW_LARGE_RX_RTPM_DELAY 1200
#define hif_pm_runtime_get_delay(h) 0
#define hif_pm_runtime_restore_delay(h) do {} while (0)
#define qdf_trigger_self_recovery(p, r) (recoveries++, reason = (r))
#define pmo_tgt_update_target_suspend_flag(p, v) (suspended = (v))
#define pmo_tgt_update_target_suspend_acked_flag(p, v) (acked = (v))
#define pmo_core_update_wow_enable_cmd_sent(c, v) (cmd_sent = (v))
#define hif_latency_detect_timer_stop(h) (timer_stops++)
""" + body + r"""
int main(void)
{
	static const char *const name[] = { "works", "send fails", "no ack", "nack", "no credit" };
	static const int want_recovery[] = { 0, 0, QDF_SUSPEND_TIMEOUT, 0, QDF_SUSPEND_NO_CREDIT };
	int bad = 0;

	for (int type = 0; type < 3; type++)
	for (mode = 0; mode < MODES; mode++) {
		struct wlan_objmgr_psoc p = {0};
		struct pmo_psoc_priv_obj c = { .caps.unified_wow = true };
		struct pmo_wow_enable_params w = {0};

		recoveries = reason = timer_stops = 0;
		suspended = acked = cmd_sent = false;
		int ret = pmo_core_enable_wow_in_fw(&p, &c, &w, type);
		bool up = mode == WORKS;
		bool ok = !ret == up && suspended == up && acked == up && cmd_sent == up && timer_stops == up &&
			  reason == want_recovery[mode] && recoveries == !!reason;

		printf("type %d %-10s ret=%d suspended=%d acked=%d cmd_sent=%d recoveries=%d %s\n", type, name[mode],
		       ret, suspended, acked, cmd_sent, recoveries, ok ? "ok" : "WRONG");
		bad += !ok;
	}
	return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "credit"
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-value", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
                    "-x", "c", "-o", exe, "-"], input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
