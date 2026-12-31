#!/usr/bin/env python3
"""The answer of the firmware to the WoW request: a refusal must reach the waiting suspend and hold no lock of its own.
Usage: test-wow-refusal.py SRC (the built source: bsp612/round/wlan/source.sh)"""
import re, subprocess, sys, tempfile
s = open(sys.argv[1] + "/qcacld-3.0/components/pmo/core/src/wlan_pmo_suspend_resume.c").read()
m = re.search(r"^void pmo_core_psoc_target_suspend_acknowledge\(.*?^}\n", s, re.M | re.S)
e = re.search(r"if \(pmo_core_get_wow_nack\(psoc_ctx\)\) \{.*?\n\t}", s, re.S)
assert m and e and "status = QDF_STATUS_E_AGAIN;" in e.group() and "goto out;" in e.group(), "a refusal must fail the suspend"
C = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, OL_TXRX_PDEV_ID = 0, PMO_WAKE_LOCK_TIMEOUT = 1000 };
struct pmo_psoc_priv_obj { struct { int target_suspend, wow_wake_lock; } wow; } ctx;
struct wlan_objmgr_psoc { int x; } P;
static int refs, set, nack, reason, acks, rtpm; static long lock;
#define pmo_enter() ((void)0)
#define pmo_exit() ((void)0)
#define pmo_err(...) ((void)0)
#define pmo_core_psoc_get_dp_handle(p) ((void *)(p))
#define pmo_psoc_get_ref(p) (refs++, 0)
#define pmo_psoc_put_ref(p) (refs--)
#define pmo_psoc_get_priv(p) (&ctx)
#define pmo_core_set_wow_nack(c, n, r) (nack = (n), reason = (r))
#define qdf_event_set(e) (set++)
#define pmo_tgt_psoc_get_runtime_pm_in_progress(p) (rtpm)
#define qdf_wake_lock_timeout_acquire(l, t) (lock = (t))
#define cdp_process_wow_ack_rsp(d, i) (acks++)
""" + m.group() + r"""
static int bad;
static void check(int ok, const char *w) { printf("%s %s\n", ok ? "PASS" : "FAIL", w); bad |= !ok; }
#define RUN(p, n, r) (refs = set = nack = acks = lock = 0, pmo_core_psoc_target_suspend_acknowledge(p, n, r))
int main(void)
{
	RUN(&P, true, 7); check(set == 1 && nack && reason == 7 && !acks && !refs, "refusal: the waiting suspend gets it with the reason");
	check(!lock, "refusal: no lock of 1 s");
	RUN(&P, false, 0); check(set == 1 && !nack && acks == 1 && !lock && !refs, "accepted: data path told");
	rtpm = 1; RUN(&P, false, 0); check(set == 1 && !acks && !lock, "accepted in runtime suspend: data path not told");
	RUN(&P, true, 0); check(set == 1 && nack && !lock, "refusal in runtime suspend: no lock");
	RUN(NULL, true, 0); check(!set && !lock, "no device: nothing");
	return bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["clang", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-variable", "-x", "c", "-", "-o", d + "/t"], input=C, text=True, check=True)
    sys.exit(subprocess.run([d + "/t"], timeout=20).returncode)
