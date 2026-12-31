#!/usr/bin/env python3
"""A packet sent at any step of a refused bus suspend must reach the chip without waiting for another packet.
Usage: test-refused-suspend-flush.py SRC (the built source: bsp612/round/wlan/source.sh)
Runs the real __wlan_hdd_bus_suspend(); the steps it calls and the Tx ring are models."""
import re, subprocess, sys, tempfile
s = open(sys.argv[1] + "/qcacld-3.0/core/hdd/src/wlan_hdd_driver_ops.c").read()
m = re.search(r"^static int __wlan_hdd_bus_suspend\(.*?^}\n", s, re.M | re.S)
assert m, "__wlan_hdd_bus_suspend not found"
C = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_AGAIN, QDF_STATUS_E_BUSY };
enum { ON, SUSPENDING, SUSPENDED };
enum { QDF_MODULE_ID_HDD, QDF_MODULE_ID_HIF, QDF_MODULE_ID_SOC, OL_TXRX_PDEV_ID = 0, DRIVER_MODULES_ENABLED,
       QDF_RESUME_TIMEOUT, BBM_NON_PERSISTENT_POLICY, BBM_APPS_SUSPEND };
enum qdf_suspend_type { QDF_SYSTEM_SUSPEND };
struct wow_enable_params { int x; }; struct pmo_wow_enable_params { int x; };
struct bbm_params { int policy; struct { int flag; } policy_info; };
struct hdd_context { int driver_status; void *parent_dev, *pdev, *psoc; } H = { DRIVER_MODULES_ENABLED };
static int state, fail, step, at, ring, hw, marked, recovered;
/* dp_tx_ring_access_end_wrapper(): a packet while the bus is not ON only marks the ring */
static void tx(void) { ring++; if (state != ON) marked = 1; else hw = ring; }
static int S(void) { if (++step == at) tx(); return 0; }
static int F(int n, int e) { S(); return fail == n ? e : 0; }
#define hdd_is_recovery_failed(h) 0
#define QDF_IS_STATUS_ERROR(x) ((x) != 0)
#define hdd_info(...) ((void)0)
#define hdd_debug(...) ((void)0)
#define hdd_err(...) ((void)0)
#define cds_get_context(id) ((void *)&H)
#define wlan_hdd_validate_context(c) 0
#define pld_is_low_power_mode(d) 0
#define hdd_to_pmo_wow_enable_params(a, b) (memset(b, 0, sizeof(*(b))), 0)
#define cdp_bus_suspend(d, p) F(1, QDF_STATUS_E_AGAIN)
#define ucfg_ipa_is_tx_pending(p) F(2, 1)
#define hif_bus_early_suspend(h) F(3, -EBUSY)
#define ucfg_pmo_psoc_bus_suspend_req(p, t, w) (state = SUSPENDING, F(4, QDF_STATUS_E_AGAIN))
#define hif_bus_suspend(h) F(5, -EBUSY)
#define ucfg_pmo_core_txrx_suspend(p) F(6, QDF_STATUS_E_AGAIN)
#define cdp_rx_get_pending(d) F(7, 1)
#define hif_try_prevent_ep_vote_access(h) F(8, 1)
#define hdd_bbm_apply_independent_policy(c, p) ((void)(p))
#define ucfg_pmo_core_txrx_resume(p) S()
#define hif_bus_resume(h) S()
#define ucfg_pmo_psoc_bus_resume_req(p, t) S()
#define hif_bus_late_resume(h) S()
#define wlan_hdd_trigger_cds_recovery(r) (recovered++)
#define hif_system_pm_set_state_suspended(h) (state = SUSPENDED)
#define hif_system_pm_set_state_on(h) (state = ON)
static int qdf_status_to_os_return(QDF_STATUS s) { return s ? -EAGAIN : 0; }
/* dp_bus_resume(): writes the head of a marked ring; a packet can come right after it */
static int cdp_bus_resume(void *d, int p) { S(); if (marked) { marked = 0; hw = ring; } return S(); }
""" + m.group() + r"""
int main(void)
{
	static const char *n[] = { "", "Tx pending", "IPA pending", "early hif", "firmware refuses WoW", "hif",
				   "rx threads", "rx pending", "ep vote" };
	struct wow_enable_params w = {0};
	int bad = 0, sent = 0;

	for (fail = 2; fail <= 8; fail++) {
		int stuck = 0;
		for (at = 1; at < 30; at++) {
			state = step = ring = hw = marked = recovered = 0;
			if (!__wlan_hdd_bus_suspend(w, QDF_SYSTEM_SUSPEND) || recovered || state != ON) {
				printf("FAIL %s: not refused, or the bus is not back on\n", n[fail]); return 1;
			}
			sent += ring;
			stuck += ring != hw;
		}
		printf("%s %s: %d packets left in the ring\n", stuck ? "FAIL" : "PASS", n[fail], stuck);
		bad |= stuck;
	}
	state = step = marked = fail = 0; at = 99;
	if (__wlan_hdd_bus_suspend(w, QDF_SYSTEM_SUSPEND) || state != SUSPENDED || sent < 7) {
		puts("FAIL an accepted suspend stays suspended"); bad = 1;
	} else puts("PASS an accepted suspend stays suspended");
	return !!bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["clang", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-value",
                    "-Wno-unused-but-set-variable", "-x", "c", "-", "-o", d + "/t"], input=C, text=True, check=True)
    sys.exit(subprocess.run([d + "/t"], timeout=20).returncode)
