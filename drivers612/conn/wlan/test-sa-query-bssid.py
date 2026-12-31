#!/usr/bin/env python3
"""A station which loses its AP in the SA query after a channel switch sends the deauth to that AP and avoids that AP.

Runs the real functions from the firmware event to the frame and the reject list. The other reasons keep the address which
they bring. Then the same with planted mistakes, each of them has to be found.
Usage: test-sa-query-bssid.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qcacld-3.0"


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    return re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)[0]


WMA = "core/wma/src/wma_scan_roam.c"
sender = fn(WMA, "wma_handle_disconnect_reason") + fn(WMA, "cm_handle_disconnect_reason")
functions = fn("core/mac/src/pe/lim/lim_link_monitoring_algo.c", "lim_delete_sta_context")

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
typedef int QDF_STATUS;
typedef uint8_t tSirMacAddr[6];
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, QDF_MODULE_ID_WMA, LOGE, SIR_LIM_DELETE_STA_CONTEXT_IND };
enum { HAL_DEL_STA_REASON_CODE_KEEP_ALIVE = 1, HAL_DEL_STA_REASON_CODE_TIM_BASED, HAL_DEL_STA_REASON_CODE_RA_BASED,
       HAL_DEL_STA_REASON_CODE_UNKNOWN_A2, HAL_DEL_STA_REASON_CODE_BTM_DISASSOC_IMMINENT,
       HAL_DEL_STA_REASON_CODE_SA_QUERY_TIMEOUT, HAL_DEL_STA_REASON_CODE_XRETRY };
enum { CM_DISCONNECT_REASON_CSA_SA_QUERY_TIMEOUT = 1, CM_DISCONNECT_REASON_MOVE_TO_CELLULAR };
enum wlan_reason_code { REASON_DISASSOC_DUE_TO_INACTIVITY, REASON_SA_QUERY_TIMEOUT, REASON_PEER_XRETRY_FAIL, REASON_PEER_INACTIVITY,
	REASON_CLASS3_FRAME_FROM_NON_ASSOC_STA, REASON_DISASSOC_BSS_TRANSITION };
enum { DPH_STA_HASH_INDEX_PEER, eLIM_LINK_MONITORING_DEAUTH, DRIVER_AVOID_TYPE, REASON_STA_KICKOUT, ADDED_BY_DRIVER };
#define QDF_MAC_ADDR_SIZE 6
struct qdf_mac_addr { uint8_t bytes[6]; };
typedef struct { bool is_tdls; uint8_t vdev_id; uint16_t assocId; tSirMacAddr bssId, addr2; uint16_t reasonCode; int8_t rssi; }
	tDeleteStaContext, *tpDeleteStaContext;
struct scheduler_msg { void *bodyptr; };
struct pe_session { tSirMacAddr bssId; int sta, peSessionId; struct { int dphHashTable; } dph; };
struct mac_context { void *pdev; };
struct reject_ap_info { struct qdf_mac_addr bssid; int reject_ap_type, reject_reason, source; };
struct vdev_disconnect_event_data { int vdev_id, reason; };
typedef void *tp_wma_handle;
typedef int *tpDphHashNode;
static struct pe_session session = { .bssId = { 2, 1, 1, 1, 1, 1 } };
static struct mac_context mac;
static uint8_t deauth[6], avoided[6];
static int deauths, avoids, teardown, node, bad;
#define pe_err(...) ((void)0)
#define QDF_ASSERT(x) ((void)0)
#define cds_get_context(m) ((void *)&mac)
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free(p) free(p)
#define qdf_mem_copy(d, s, n) memcpy(d, s, n)
#define qdf_mem_zero(d, n) memset(d, 0, n)
static bool qdf_is_macaddr_zero(struct qdf_mac_addr *a) { static const uint8_t z[6]; return !memcmp(a, z, 6); }
#define pe_find_session_by_vdev_id(m, v) (&session)
#define LIM_IS_STA_ROLE(s) ((s)->sta)
#define lim_is_sb_disconnect_allowed(s) true
#define dph_get_hash_entry(m, i, t) (&node)
#define lim_send_deauth_mgmt_frame(m, r, addr, s, ack) (memcpy(deauth, addr, 6), deauths++)
#define lim_tear_down_link_with_ap(m, id, r, t) (teardown = (r))
#define wlan_blm_add_bssid_to_reject_list(p, i) (memcpy(avoided, &(i)->bssid, 6), avoids++)
#define lim_delete_sta_util(m, msg, s) ((void)0)
#define lim_print_mac_addr(m, a, l) ((void)0)
static void lim_delete_sta_context(struct mac_context *mac_ctx, struct scheduler_msg *lim_msg);
static void wma_send_msg(void *w, int type, void *body, int val) { struct scheduler_msg m = { body }; lim_delete_sta_context(&mac, &m); }
@SENDER@
static @FUNCTIONS@
static void check(bool ok, const char *what) { if (!ok) { printf("FAIL %s\n", what); bad = 1; } }
int main(void)
{
	struct vdev_disconnect_event_data e = { 0, CM_DISCONNECT_REASON_CSA_SA_QUERY_TIMEOUT };
	static const uint8_t other[6] = { 2, 9, 9, 9, 9, 9 };
	const int kick[] = { HAL_DEL_STA_REASON_CODE_KEEP_ALIVE, HAL_DEL_STA_REASON_CODE_XRETRY };

	session.sta = 1;
	cm_handle_disconnect_reason(&e);
	check(deauths == 1 && !memcmp(deauth, session.bssId, 6), "SA query timeout: the deauth does not go to the AP");
	check(avoids == 1 && !memcmp(avoided, session.bssId, 6), "SA query timeout: the AP is not avoided");
	check(teardown == REASON_SA_QUERY_TIMEOUT, "SA query timeout: wrong reason");
	for (int i = 0; i < 2; i++) {
		tpDeleteStaContext c = calloc(1, sizeof(*c));

		c->reasonCode = kick[i]; memcpy(c->addr2, other, 6);
		wma_send_msg(NULL, 0, c, 0);
		check(!memcmp(deauth, other, 6) && !memcmp(avoided, other, 6), "kickout: the address of the firmware was replaced");
	}
	puts("SUMMARY");
	return bad;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@SENDER@", sender).replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("the AP is not told")
mistakes = {
    "every address is replaced": ("if (qdf_is_macaddr_zero(\n\t\t\t\t\t(struct qdf_mac_addr *)msg->addr2))", "if (1)"),
    "the address is never filled in": ("if (qdf_is_macaddr_zero(\n\t\t\t\t\t(struct qdf_mac_addr *)msg->addr2))", "if (0)"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
