#!/usr/bin/env python3
"""A packet sent at any step of a refused runtime suspend must reach the chip without waiting for another packet.
Usage: test-refused-runtime-suspend-flush.py SRC (the built source: bsp612/round/wlan/source.sh)
Runs the real pmo_core_psoc_bus_runtime_suspend(); the steps it calls and the Tx ring are models."""
import re, subprocess, sys, tempfile
s = open(sys.argv[1] + "/qcacld-3.0/components/pmo/core/src/wlan_pmo_suspend_resume.c").read()
m = re.search(r"^QDF_STATUS pmo_core_psoc_bus_runtime_suspend\(.*?^}\n", s, re.M | re.S)
assert m, "pmo_core_psoc_bus_runtime_suspend not found"
C = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
typedef int QDF_STATUS; typedef unsigned long qdf_time_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_BUSY, QDF_STATUS_E_AGAIN };
enum { ON, SUSPENDING, SUSPENDED };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define OL_TXRX_INVALID_PDEV_ID 255
#define PMO_WOW_INTERFACE_PAUSE_ENABLE 1
#define PMO_WOW_RESUME_TRIGGER_GPIO 1
#define QDF_RUNTIME_SUSPEND 1
#define HIF_PM_LINK_STATE_DOWN 0
#define HIF_PM_LINK_STATE_UP 1
#define HIF_PM_CE_WAKE 1
#define QDF_MODULE_ID_SOC 1
#define pmo_enter()
#define pmo_exit()
#define pmo_err(...)
#define pmo_debug(...)
struct pmo_wow_enable_params { int interface_pause, resume_trigger; };
struct pmo_psoc_priv_obj { int x; };
struct wlan_objmgr_psoc { int x; };
typedef int (*pmo_pld_auto_suspend_cb)(void);
static struct pmo_psoc_priv_obj obj;
static int state, link, fail, step, at, ring, hw, marked, bugs;
/* one packet at step "at", handled as dp_tx_ring_access_end_wrapper() does it with the state of that moment */
static int S(void) { if (++step == at) { ring++; if (state == ON) hw = ring; else marked = 1; } return 0; }
static int F(int n, int e) { S(); return fail == n ? e : 0; }
static void flush(void) { if (marked) { marked = 0; hw = ring; } }
#define PMO_CORE_PSOC_RUNTIME_PM_QDF_BUG(c) do { if (c) bugs++; } while (0)
#define pmo_psoc_get_ref(p) 0
#define pmo_psoc_put_ref(p) S()
#define pmo_core_psoc_get_hif_handle(p) ((void *)1)
#define pmo_core_psoc_get_dp_handle(p) ((void *)1)
#define pmo_core_psoc_get_txrx_handle(p) 0
#define pmo_core_psoc_get_htc_handle(p) ((void *)1)
#define qdf_status_from_os_return(r) ((r) ? QDF_STATUS_E_AGAIN : 0)
static int hif_pre_runtime_suspend(void *h) { S(); state = SUSPENDING; return S(); }
/* dp_runtime_suspend(): flushes by itself when it refuses */
static int cdp_runtime_suspend(void *d, int p) { S(); if (fail == 1) { flush(); S(); return QDF_STATUS_E_AGAIN; } return 0; }
#define htc_runtime_suspend(h) F(2, -EBUSY)
#define pmo_tgt_psoc_set_runtime_pm_inprogress(p, v) ((v) ? F(3, QDF_STATUS_E_AGAIN) : S())
#define pmo_core_psoc_configure_suspend(p, r) F(4, QDF_STATUS_E_AGAIN)
#define hif_pm_set_link_state(h, v) (link = (v), S())
#define pmo_core_psoc_bus_suspend_req(p, t, w) F(5, QDF_STATUS_E_AGAIN)
#define hif_runtime_suspend(h) F(6, -EBUSY)
#define pmo_core_txrx_suspend(p) F(7, QDF_STATUS_E_AGAIN)
#define cds_get_context(i) ((void *)1)
#define cdp_rx_get_pending(d) F(8, 3)
#define qdf_get_log_timestamp_usecs() 0UL
static int pld(void) { return F(9, -EBUSY); }
#define hif_pm_get_wake_irq_type(h) HIF_PM_CE_WAKE
#define hif_pm_runtime_suspend_lock(h) S()
#define hif_pm_runtime_suspend_unlock(h) S()
#define pmo_psoc_get_priv(p) (&obj)
#define pmo_core_get_wow_initial_wake_up(o) F(10, 1)
#define hif_process_runtime_suspend_success(h) (state = SUSPENDED)
#define hif_try_prevent_ep_vote_access(h) F(11, 1)
#define pmo_core_txrx_resume(p) S()
#define hif_runtime_resume(h) S()
#define pmo_core_psoc_bus_resume_req(p, t) S()
#define pmo_core_psoc_configure_resume(p, r) S()
#define htc_runtime_resume(h) S()
static int cdp_runtime_resume(void *d, int p) { S(); flush(); return S(); }
static void hif_process_runtime_suspend_failure(void *h) { S(); state = ON; S(); }
""" + m.group() + r"""
int main(void)
{
	static const char *n[] = { "", "data path", "htc", "in progress flag", "configure", "firmware refuses WoW", "hif",
				   "rx threads", "rx pending", "bus", "early wake up", "ep vote" };
	struct wlan_objmgr_psoc psoc;
	int bad = 0, sent = 0;

	for (fail = 1; fail <= 11; fail++) {
		int stuck = 0;
		for (at = 1; at < 40; at++) {
			state = step = ring = hw = marked = bugs = 0; link = 1;
			if (!pmo_core_psoc_bus_runtime_suspend(&psoc, pld) || bugs || state != ON || link != 1) {
				printf("FAIL %s: not refused, or the state is not back on\n", n[fail]); return 1;
			}
			sent += ring;
			stuck += ring != hw;
		}
		printf("%s %s: %d packets left in the ring\n", stuck ? "FAIL" : "PASS", n[fail], stuck);
		bad |= stuck;
	}
	state = step = marked = fail = 0; at = 99;
	if (pmo_core_psoc_bus_runtime_suspend(&psoc, pld) || state != SUSPENDED || link || sent < 11) {
		puts("FAIL an accepted suspend stays suspended"); bad = 1;
	} else puts("PASS an accepted suspend stays suspended");
	return !!bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["clang", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-value",
                    "-Wno-unused-but-set-variable", "-x", "c", "-", "-o", d + "/t"], input=C, text=True, check=True)
    sys.exit(subprocess.run([d + "/t"], timeout=20).returncode)
