#!/usr/bin/env python3
"""The timers which a connection waits for expire in time on an idle CPU; every other LIM timer stays deferrable.

Runs the real creation of all LIM timers down to the flags of the kernel timer. TIMER_DEFERRABLE means that an idle CPU does
not wake up for it. Then the same with planted mistakes, each of them has to be found.
Usage: test-connect-timers.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])
LIM = "qcacld-3.0/core/mac/src/pe/lim/"
SYS = "qcacld-3.0/core/mac/src/sys/legacy/src/platform/"
CONNECT = ["gLimJoinFailureTimer", "gLimPeriodicJoinProbeReqTimer", "g_lim_periodic_auth_retry_timer", "gLimAssocFailureTimer",
           "gLimAuthFailureTimer", "sae_auth_timer", "gLimReassocFailureTimer", "gLimFTPreAuthRspTimer"]
# hotspot, QoS, heartbeat, disconnect: OLBC is periodic and would wake the CPU for as long as the hotspot is on
OTHER = ["gLimAddtsRspTimer", "gLimProbeAfterHBTimer", "gLimUpdateOlbcCacheTimer", "gLimDisassocAckTimer", "gLimDeauthAckTimer"]


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    return re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}", text, re.M | re.S)[0] + "\n"


header = (S / SYS / "inc/sys_wrapper.h").read_text(errors="replace")
macros = re.search(r"^#ifdef TIMER_MANAGER\n#define  tx_timer_create.*?(?=^/\*-{20})", header, re.M | re.S)[0]
functions = macros + "\n".join([fn("qca-wifi-host-cmn/qdf/linux/src/qdf_mc_timer.c", "qdf_mc_timer_setup"), "@INIT@",
                                fn(SYS + "src/sys_wrapper.c", "tx_timer_create_intern_debug"),
                                fn(LIM + "lim_assoc_utils.c", "lim_init_pre_auth_timer_table"),
                                fn(LIM + "lim_roam_timer_utils.c", "lim_create_timers_host_roam"),
                                fn(LIM + "lim_timer_utils.c", "lim_create_non_ap_timers"), fn(LIM + "lim_timer_utils.c", "lim_create_timers")])

INIT = r'''
static int qdf_mc_timer_init_debug(qdf_mc_timer_t *t, QDF_TIMER_TYPE type, void *cb, void *data, char *file, uint32_t line)
{
	qdf_mc_timer_setup(t, type);
	return 0;
}
'''
HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#define TIMER_MANAGER 1
#define TIMER_DEFERRABLE 0x80000
#define TIMER_NAME ""
typedef int QDF_STATUS;
typedef enum { QDF_TIMER_TYPE_SW, QDF_TIMER_TYPE_WAKE_APPS } QDF_TIMER_TYPE;
struct timer_list { uint32_t flags; };
typedef struct { struct { struct timer_list timer; } platform_info; } qdf_mc_timer_t;
typedef struct { uint32_t expireInput; uint64_t tmrSignature; void (*pExpireFunc)(void *, uint32_t);
	uint64_t initScheduleTimeInMsecs, rescheduleTimeInMsecs; qdf_mc_timer_t qdf_timer; void *mac; } TX_TIMER;
enum { QDF_STATUS_SUCCESS, QDF_MODULE_ID_SYS, QDF_TRACE_LEVEL_ERROR, QDF_TRACE_LEVEL_DEBUG };
enum { TX_SUCCESS, TX_TIMER_ERROR, TX_TICK_ERROR, TX_NO_ACTIVATE = 0 };
enum { SIR_LIM_JOIN_FAIL_TIMEOUT, SIR_LIM_PERIODIC_JOIN_PROBE_REQ_TIMEOUT, SIR_LIM_AUTH_RETRY_TIMEOUT, LIM_ASSOC, LIM_REASSOC,
       SIR_LIM_ADDTS_RSP_TIMEOUT, SIR_LIM_AUTH_FAIL_TIMEOUT, SIR_LIM_PROBE_HB_FAILURE_TIMEOUT, SIR_LIM_AUTH_SAE_TIMEOUT,
       SIR_LIM_UPDATE_OLBC_CACHEL_TIMEOUT, SIR_LIM_DISASSOC_ACK_TIMEOUT, SIR_LIM_DEAUTH_ACK_TIMEOUT, SIR_LIM_FT_PREAUTH_RSP_TIMEOUT,
       eLIM_AP_ROLE, eLIM_STA_ROLE };
#define LIM_AUTH_RETRY_TIMER_MS 60
#define LIM_AUTH_SAE_TIMER_MS 5000
#define SYS_MS_TO_TICKS(x) ((x) / 10)
#define TX_MSECS_IN_1_TICK 10
#define TX_AIRGO_TMR_SIGNATURE 0xDEADBEEF
#define QDF_TRACE(...) ((void)0)
#define QDF_ASSERT(x) ((void)0)
#define pe_err(...) ((void)0)
#define pe_debug(...) ((void)0)
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free(p) free(p)
#define timer_setup(t, cb, f) ((t)->flags = (f))
#define tx_timer_activate(t) abort()
#define tx_timer_delete(t) ((void)(t))
#define lim_delete_timers_host_roam(m) ((void)0)
static void handler(void *m, uint32_t p) { }
#define lim_timer_handler handler
#define lim_assoc_failure_timer_handler handler
#define lim_addts_response_timer_handler handler
#define lim_cnf_wait_tmer_handler handler
#define lim_update_olbc_cache_timer_handler handler
#define lim_auth_response_timer_handler handler
#define tx_main_timer_func NULL
typedef struct { TX_TIMER timer; uint8_t authNodeIdx, fFree; } tLimPreAuthNode;
typedef struct { uint32_t numEntry; tLimPreAuthNode **pTable; } tLimPreAuthTable, *tpLimPreAuthTable;
struct cfg { struct { uint32_t join_failure_timeout, probe_req_retry_timeout, assoc_failure_timeout, addts_rsp_timeout, auth_failure_timeout,
	probe_after_hb_fail_timeout, olbc_detect_timeout, reassoc_failure_timeout, auth_rsp_timeout; } timeouts;
	struct { uint32_t wait_cnf_timeout; } sta; struct { uint32_t max_num_pre_auth; } lfr; };
struct mac_context { struct cfg *mlme_cfg; struct { int gLimSystemRole, maxStation; tLimPreAuthTable gLimPreAuthTimerTable;
	struct { TX_TIMER gpLimCnfWaitTimer[4], @TIMERS@; } lim_timers; } lim; };
@FUNCTIONS@
static struct cfg cfg = { { 3000, 200, 2000, 1000, 1000, 70, 10000, 1000, 1000 }, { 1000 }, { 3 } };
static struct mac_context mac = { &cfg, { .gLimSystemRole = eLIM_STA_ROLE, .maxStation = 3 } };
static int bad;
static void check(TX_TIMER *t, const char *name, bool in_time)
{
	if (t->tmrSignature != TX_AIRGO_TMR_SIGNATURE) { printf("FAIL %s was not created\n", name); bad = 1; }
	else if (!(t->qdf_timer.platform_info.timer.flags & TIMER_DEFERRABLE) != in_time) {
		printf("FAIL %s %s\n", name, in_time ? "waits until something else wakes the CPU" : "wakes an idle CPU"); bad = 1;
	}
	if (in_time && t->rescheduleTimeInMsecs) { printf("FAIL %s is periodic\n", name); bad = 1; }
}
int main(void)
{
	if (lim_create_timers(&mac) != TX_SUCCESS)
		return 3;
@CHECKS@
	for (int i = 0; i < 4; i++) check(&mac.lim.lim_timers.gpLimCnfWaitTimer[i], "gpLimCnfWaitTimer", false);
	for (int i = 0; i < 3; i++) check(&mac.lim.gLimPreAuthTimerTable.pTable[i]->timer, "pre-auth node timer", false);
	puts("SUMMARY");
	return bad;
}
'''


def run(text):
    checks = "\n".join(f'\tcheck(&mac.lim.lim_timers.{n}, "{n}", {str(n in CONNECT).lower()});' for n in CONNECT + OTHER)
    code = HARNESS.replace("@TIMERS@", ", ".join(CONNECT + OTHER)).replace("@CHECKS@", checks).replace("@FUNCTIONS@", text.replace("@INIT@", INIT))
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(code)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a timer has the wrong type")
sae = "tx_timer_create_wake(mac,\n\t\t&mac->lim.lim_timers.sae_auth_timer"
olbc = "tx_timer_create(mac, &mac->lim.lim_timers.gLimUpdateOlbcCacheTimer"
mistakes = {
    "the SAE timer is deferrable": (sae, sae.replace("_wake", "")),
    "the periodic hotspot timer wakes the CPU": (olbc, olbc.replace("create(", "create_wake(")),
    "the type is not passed on": ("&timer_ptr->qdf_timer, timer_type,", "&timer_ptr->qdf_timer, QDF_TIMER_TYPE_SW,"),
    "every timer wakes the CPU": ("&timer_ptr->qdf_timer, timer_type,", "&timer_ptr->qdf_timer, QDF_TIMER_TYPE_WAKE_APPS,"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
