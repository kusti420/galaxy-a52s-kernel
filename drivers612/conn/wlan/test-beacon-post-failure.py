#!/usr/bin/env python3
"""a beacon that cannot be posted must be freed by its sender"""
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

code = fn("qcacld-3.0/core/mac/src/pe/sch/sch_api.c", "sch_send_beacon_req")
HARNESS = r'''
enum { WMA_SEND_BEACON_REQ, SIR_MAX_BEACON_SIZE = 64 }; enum sir_bcn_update_reason { R };
struct scheduler_msg { int type, reserved, bodyval; void *bodyptr; };
typedef struct { uint8_t bssId[6], beacon[64]; int timIeOffset, csa_count_offset, ecsa_count_offset, vdev_id, reason, p2pIeOffset; uint32_t beaconLength; } tSendbeaconParams, *tpSendbeaconParams;
struct pe_session { uint8_t bssId[6]; int DefProbeRspIeBitmap[1], schBeaconOffsetBegin, dfsIncludeChanSwIe, smeSessionId, peSessionId; void *vdev; };
struct mac_context { struct { int beacon_changed, csa_count_offset, ecsa_count_offset, p2p_ie_offset; } sch; };
static int alive, refuse; static void *queued;
#undef qdf_mem_malloc
#undef qdf_mem_free
#define qdf_mem_malloc(n) (alive++, calloc(1, n))
#define qdf_mem_free(p) (alive--, free(p))
#define pe_debug(...)
#define pe_err(...)
#define QDF_ASSERT(x)
#define MTRACE(x)
#define LIM_IS_AP_ROLE(s) 1
#define lim_send_probe_rsp_template_to_hal(...) 0
#define lim_send_fils_discovery_template(...) 0
#define lim_update_sch_mlo_partner(...)
#define wlan_vdev_mlme_is_mlo_ap(v) 0
#define lim_notify_link_info(s)
#define lim_ap_mlme_vdev_rnr_notify(s)
static int wma_post_ctrl_msg(struct mac_context *m, struct scheduler_msg *q) { if (refuse) return QDF_STATUS_E_FAILURE; queued = q->bodyptr; return 0; }
@CODE@
int main(void)
{
	struct mac_context m = { 0 }; struct pe_session s = { 0 }; uint8_t b[128] = { 0 };
	for (refuse = 0; refuse < 2; refuse++) for (int big = 0; big < 2; big++) {
		alive = 0; queued = NULL;
		int rc = sch_send_beacon_req(&m, b, big ? 65 : 40, &s, R);
		check(!!rc == (refuse || big), "status %d", rc);
		check(alive == !!queued, "post %s, size %s: %d buffers without an owner", refuse ? "refused" : "taken", big ? "too big" : "good", alive - !!queued);
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "a queued beacon is freed": ("\tif (QDF_STATUS_SUCCESS != retCode) {\n", "\tif (1) {\n"),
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
    sys.exit("the beacon leaks or is freed twice")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
