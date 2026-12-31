#!/usr/bin/env python3
"""the start of a NAN data interface sends no vdev up command, so it has to return the start lock itself"""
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

code = fn("qcacld-3.0/core/mac/src/pe/lim/lim_utils.c", "lim_ap_mlme_vdev_up_send")
HARNESS = r'''
enum { QDF_MODULE_ID_PE, QDF_MODULE_ID_WMA, SIR_HAL_SEND_AP_VDEV_UP, START_WAKELOCK };
struct scheduler_msg { int type, bodyval; };
struct vd { struct { int vdev_id; } vdev_objmgr; }; struct vdev_mlme_obj { struct vd *vdev; }; struct mac_context { int x; };
struct pe_session { int ndi, smeSessionId; };
static struct mac_context mac; static struct pe_session s; static int locked, posted, psoc;
#define LIM_IS_NDI_ROLE(s) ((s)->ndi)
#define cds_get_context(m) (&mac)
#define pe_find_session_by_vdev_id(m, i) (&s)
#define pe_err(...)
#define wlan_vdev_get_psoc(v) (&psoc)
static int target_if_wake_lock_timeout_release(int *p, int m) { check(p == &psoc && m == START_WAKELOCK, "wrong lock"); locked--; return 0; }
static int scheduler_post_message(int a, int b, int c, struct scheduler_msg *m) { posted++; return 0; }
@CODE@
int main(void)
{
	struct vd v = { { 1 } }; struct vdev_mlme_obj o = { &v };
	for (int ndi = 0; ndi < 2; ndi++) for (int data = 0; data < 2; data++) {
		s.ndi = ndi; locked = 1; posted = 0;
		check(!lim_ap_mlme_vdev_up_send(&o, 0, data ? &s : NULL), "error");
		check(posted == !ndi && locked == !ndi, "%s: %d up commands, start lock %s", ndi ? "NDI" : "AP", posted, locked ? "held" : "returned");
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "an AP returns it too early": ("\tif (LIM_IS_NDI_ROLE(session)) {", "\ttarget_if_wake_lock_timeout_release(wlan_vdev_get_psoc(vdev_mlme->vdev), START_WAKELOCK);\n\tif (LIM_IS_NDI_ROLE(session)) {"),
    "nobody returns it": ("\t\ttarget_if_wake_lock_timeout_release(\n\t\t\twlan_vdev_get_psoc(vdev_mlme->vdev), START_WAKELOCK);\n", ""),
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
    sys.exit("a NAN data interface blocks the runtime suspend")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
