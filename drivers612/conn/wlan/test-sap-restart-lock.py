#!/usr/bin/env python3
"""a hotspot restart for a new country must hold the SAP lock from the stop to the start"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth or not need, name
    return found[nth] if len(found) > nth else ""


COMMON = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_MAC_ADDR_FMT "%s"
#define QDF_MAC_ADDR_REF(a) ""
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free free
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
static int bad, cases;
#define check(c, ...) do { cases++; if (!(c)) { bad = 1; printf("FAIL "); printf(__VA_ARGS__); puts(""); } } while (0)
"""

code = fn("qcacld-3.0/core/hdd/src/wlan_hdd_regulatory.c", "hdd_restart_sap_with_new_phymode")
HARNESS = r'''
typedef int eCsrPhyMode; enum { SOFTAP_BSS_STARTED, SME_CMD_STOP_BSS_TIMEOUT, SME_CMD_START_BSS_TIMEOUT };
struct mutex { int n; }; struct hdd_context { struct mutex sap_lock; };
struct hdd_hostapd_state { int qdf_stop_bss_event, qdf_event; }; struct sap_context { int x; };
struct hdd_adapter { unsigned long event_flags; void *dev; struct hdd_hostapd_state st; struct sap_context c; };
struct sap_config { int sap_orig_hw_mode, SapHw_mode, chan_freq; };
static struct hdd_context h; static int fail, stops, starts;
#define WLAN_HDD_GET_HOSTAP_STATE_PTR(a) (&(a)->st)
#define WLAN_HDD_GET_SAP_CTX_PTR(a) (&(a)->c)
#define mutex_lock(m) check((m)->n++ == 0, "deadlock")
#define mutex_unlock(m) check(--(m)->n == 0, "unlock without a lock")
#define held(what) check(h.sap_lock.n == 1, "%s without the SAP lock", what)
static int test_bit(int b, unsigned long *f) { held("the state is read"); return *f >> b & 1; }
#define qdf_event_reset(e)
static int wlansap_stop_bss(void *c) { held("stop"); stops++; return fail == 1; }
static int wlansap_start_bss(void *c, void *cb, struct sap_config *s, void *d) { held("start"); starts++; return fail == 3; }
static int qdf_wait_single_event(int *e, int t) { held("wait"); return fail == (t == SME_CMD_STOP_BSS_TIMEOUT ? 2 : 4); }
#define wlansap_get_safe_channel_from_pcl_and_acs_range(c) 5180
#define hdd_hostapd_sap_event_cb NULL
#define hdd_err(...)
@CODE@
int main(void)
{
	for (fail = 0; fail < 6; fail++) {
		struct hdd_adapter a = { fail != 5 }; struct sap_config s = { 0, 7 };
		stops = starts = 0; hdd_restart_sap_with_new_phymode(&h, &a, &s, 9);
		check(!h.sap_lock.n, "exit %d keeps the lock", fail); h.sap_lock.n = 0;
		check(stops == (fail != 5) && starts == (fail == 0 || fail > 2 && fail < 5), "exit %d: %d stops, %d starts", fail, stops, starts);
		check(s.SapHw_mode == (fail == 1 || fail == 2 ? 7 : 9), "exit %d: wrong mode", fail);
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "the failed stop keeps the lock": ('\t\tmutex_unlock(&hdd_ctx->sap_lock);\n\t\thdd_err("SAP Stop Bss fail");', '\t\thdd_err("SAP Stop Bss fail");'),
    "the stop timeout keeps the lock": ('\t\tmutex_unlock(&hdd_ctx->sap_lock);\n\t\thdd_err("SAP Stop timeout");', '\t\thdd_err("SAP Stop timeout");'),
    "the lock comes after the check": ("\tmutex_lock(&hdd_ctx->sap_lock);\n\tif (!test_bit(SOFTAP_BSS_STARTED, &adapter->event_flags)) {", "\tif (!test_bit(SOFTAP_BSS_STARTED, &adapter->event_flags)) {\n\tmutex_lock(&hdd_ctx->sap_lock);"),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(COMMON + HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("a stop AP can come between stop and start")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
