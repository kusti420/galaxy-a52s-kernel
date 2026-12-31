#!/usr/bin/env python3
"""A new connection cancels the scans of all interfaces before it starts, a disconnect only its own.

Runs the real cm_connect_start_req() and the cancel functions against a list of running scans of a station, a Wi-Fi Direct
device and a hotspot. Then the same with planted mistakes, each of them has to be found.
Usage: test-connect-scan-cancel.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, optional=False):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}[^\n;]*\n", text, re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


def run(functions):
    """every call and constant the model does not define does nothing or is just a distinct number"""
    code = re.sub(r"/\*.*?\*/|\"[^\"]*\"", "", functions, flags=re.S)
    known = set(re.findall(r"\w+", MODEL)) | {"NULL", "CHECK", "if", "for", "while", "switch", "return", "sizeof", "defined"}
    own = set(re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+(\w+)\([^;{]*\)\n\{", code, re.M))
    calls = sorted(set(re.findall(r"\b([A-Za-z_]\w*)\(", code)) - known - own)
    names = sorted(set(re.findall(r"\b(e[A-Z]\w+|[A-Z][A-Z0-9_]{3,})\b(?!\()", code + re.sub(r"\"[^\"]*\"", "", TAIL))) - known)
    names = [n for n in names if not re.fullmatch("E[A-Z]+", n)]   # errno.h
    stubs = "".join(f"#define {n}(...) 0\n" for n in calls)
    if names:
        stubs += "enum { stub_first = 1000, " + ", ".join(names) + " };\n"
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "t.c"
        c.write_text(MODEL + stubs + functions + TAIL)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        "-o", Path(t) / "t", c], check=True)
        p = subprocess.run([Path(t) / "t"], capture_output=True, text=True, env={"ASAN_OPTIONS": "detect_leaks=0"})
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout

U = "qca-wifi-host-cmn/umac/mlme/connection_mgr/core/src/"
MODEL = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAILURE };
enum scan_cancel_req_type { WLAN_SCAN_CANCEL_SINGLE, WLAN_SCAN_CANCEL_VDEV_ALL, WLAN_SCAN_CANCEL_PDEV_ALL, WLAN_SCAN_CANCEL_HOST_VDEV_ALL };
#define INVAL_VDEV_ID 0xFFFFFFFF
#define INVAL_SCAN_ID 0xFFFFFFFF
struct wlan_objmgr_pdev { int id; };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; };
struct wlan_objmgr_vdev { int id; struct wlan_objmgr_pdev *pdev; struct cnx_mgr *cm; };
struct wlan_cm_connect_req { int is_non_assoc_link; };
struct cm_connect_req { struct wlan_cm_connect_req req; };
struct cm_req { struct cm_connect_req connect_req; };
struct scan_cancel_request { struct wlan_objmgr_vdev *vdev; struct { uint32_t scan_id, vdev_id, pdev_id; enum scan_cancel_req_type req_type; } cancel_req; };
static struct { uint32_t vdev, pdev; bool running; } scans[4];
static int live, fail_alloc, allocs, scan_fails, running_at_connect, connects, bad_req, failures, checks;
static void *mem(size_t n) { if (++allocs == fail_alloc) return NULL; live++; return calloc(1, n); }
#define qdf_mem_malloc(n) mem(n)
#define qdf_mem_free(p) (live--, free(p))
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define cm_get_cm_ctx(v) ((v)->cm)
#define wlan_vdev_get_pdev(v) ((v)->pdev)
#define wlan_vdev_get_id(v) ((v)->id)
#define wlan_objmgr_pdev_get_pdev_id(p) ((p)->id)
#define cm_free_connect_req_mem(r) ((void)0)
#define mlme_err(...) ((void)0)
static int running(void) { int n = 0; for (int i = 0; i < 4; i++) n += scans[i].running; return n; }
static QDF_STATUS wlan_scan_cancel(struct scan_cancel_request *r)
{
	if (!r->vdev || r->cancel_req.scan_id != INVAL_SCAN_ID) bad_req++;
	for (int i = 0; i < 4 && !scan_fails; i++)
		if (r->cancel_req.pdev_id == scans[i].pdev &&
		    (r->cancel_req.req_type == WLAN_SCAN_CANCEL_PDEV_ALL ||
		     (r->cancel_req.req_type == WLAN_SCAN_CANCEL_VDEV_ALL && r->cancel_req.vdev_id == scans[i].vdev)))
			scans[i].running = false;
	qdf_mem_free(r);
	return scan_fails ? QDF_STATUS_E_FAILURE : QDF_STATUS_SUCCESS;
}
static QDF_STATUS cm_sm_deliver_event(struct wlan_objmgr_vdev *v, int e, int n, void *req)
{
	connects++; running_at_connect = running(); qdf_mem_free(req);
	return QDF_STATUS_SUCCESS;
}
"""
TAIL = r"""
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("line %d: %s\n", __LINE__, #x); } } while (0)
static struct wlan_objmgr_pdev pdev = { 1 };
static struct cnx_mgr cm;
static struct wlan_objmgr_vdev vdev = { 0, &pdev, &cm };
static void reset(void)
{
	/* station, Wi-Fi Direct listen, hotspot channel selection, and one of another radio */
	for (int i = 0; i < 4; i++) { scans[i].vdev = i; scans[i].pdev = i == 3 ? 2 : 1; scans[i].running = true; }
	cm.vdev = &vdev; allocs = fail_alloc = scan_fails = connects = bad_req = 0; running_at_connect = -1;
}
int main(void)
{
	struct wlan_cm_connect_req req = { 0 };
	reset();
	CHECK(cm_connect_start_req(&vdev, &req) == QDF_STATUS_SUCCESS);
	CHECK(connects == 1 && running_at_connect == 1 && scans[3].running && !bad_req && !live);
	reset(); fail_alloc = 1;	/* no memory for the cancel: the connection still goes on */
	CHECK(cm_connect_start_req(&vdev, &req) == QDF_STATUS_SUCCESS && connects == 1 && !live);
	reset(); scan_fails = 1;
	CHECK(cm_connect_start_req(&vdev, &req) == QDF_STATUS_SUCCESS && connects == 1 && !live);
	reset(); vdev.cm = NULL;
	CHECK(cm_connect_start_req(&vdev, &req) == QDF_STATUS_E_INVAL && running() == 4 && !connects && !live);
	vdev.cm = &cm;
	reset();
	cm_vdev_scan_cancel(&pdev, &vdev);	/* the cancel of a disconnect */
	CHECK(!scans[0].running && running() == 3 && !live);
	printf("SUMMARY checks=%d failures=%d\n", checks, failures);
	return failures != 0;
}
"""
functions = "\n".join([fn(U + "wlan_cm_util.c", "cm_vdev_scan_cancel"), fn(U + "wlan_cm_util.c", "cm_pdev_scan_cancel", True),
                       fn(U + "wlan_cm_connect.c", "cm_connect_start_req")])
# a disconnect and a queued connect stay with the scans of their own interface
assert (S / U / "wlan_cm_disconnect.c").read_text().count("cm_vdev_scan_cancel(") == 2
CALL = "cm_pdev_scan_cancel(wlan_vdev_get_pdev(cm_ctx->vdev), cm_ctx->vdev);"
mistakes = {
    "only the scans of the connecting interface": (CALL, CALL.replace("pdev_scan", "vdev_scan")),
    "one interface instead of all": ("WLAN_SCAN_CANCEL_PDEV_ALL;", "WLAN_SCAN_CANCEL_VDEV_ALL;"),
    "no scan cancelled": (CALL, ""),
    "another radio": ("INVAL_VDEV_ID;\n\treq->cancel_req.pdev_id = wlan_objmgr_pdev_get_pdev_id(pdev);", "INVAL_VDEV_ID;\n\treq->cancel_req.pdev_id = 2;"),
    "request leaks": ("status = wlan_scan_cancel(req);\n\t/* In success/failure case wlan_scan_cancel free the req memory */\n\tif (QDF_IS_STATUS_ERROR(status))\n\t\tmlme_err(\"pdev",
                      "status = 0;\n\tif (QDF_IS_STATUS_ERROR(status))\n\t\tmlme_err(\"pdev"),
}

rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit(1)
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
