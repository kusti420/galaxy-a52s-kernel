#!/usr/bin/env python3
"""every connect that ends must give the kernel one event, the one that fits what it was told before

A failed result does not end an older connection, which then refuses every later connect; a disconnect is no answer for a
station that was not connected. All event orders up to a length, with the event work of the kernel at any later time."""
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

CM = "qca-wifi-host-cmn/umac/mlme/connection_mgr/core/src/"
OS = "qca-wifi-host-cmn/os_if/linux/mlme/src/"
NOTIFY = """static void cm_notify_connect_complete(struct cnx_mgr *cm, struct wlan_cm_connect_resp *r) { osif_connect_handler(cm->vdev, r); }
static void cm_notify_disconnect_complete(struct cnx_mgr *cm, struct wlan_cm_discon_rsp *r) { osif_disconnect_handler(cm->vdev, r); }
"""
code = "\n".join([fn(CM + "wlan_cm_util.c", "cm_set_send_disconnect", need=False),
                  fn(OS + "osif_cm_util.c", "osif_cm_reset_id_and_src_no_lock"), fn(OS + "osif_cm_util.c", "osif_cm_is_kernel_connected", need=False),
                  fn(OS + "osif_cm_util.c", "osif_cm_osif_priv_init"),
                  fn(OS + "osif_cm_disconnect_rsp.c", "osif_cm_indicate_disconnect", 2), fn(OS + "osif_cm_disconnect_rsp.c", "osif_validate_disconnect_and_reset_src_id"),
                  fn(OS + "osif_cm_disconnect_rsp.c", "osif_is_disconnect_locally_generated"), fn(OS + "osif_cm_disconnect_rsp.c", "osif_disconnect_handler"),
                  fn(OS + "osif_cm_connect_rsp.c", "osif_validate_connect_and_reset_src_id"),
                  fn(OS + "osif_cm_connect_rsp.c", "osif_connect_handler"), NOTIFY, fn(CM + "wlan_cm_util.c", "cm_handle_connect_flush"),
                  fn(CM + "wlan_cm_connect.c", "cm_connect_complete")])
HARNESS = r"""
typedef unsigned char u8; typedef int gfp_t; typedef uint32_t wlan_cm_id;
#define LINUX_VERSION_CODE 0x60c00
#define KERNEL_VERSION(a, b, c) (((a) << 16) + ((b) << 8) + (c))
enum ieee80211_reasoncode { WLAN_REASON_UNSPECIFIED = 1 }; enum qca_disconnect_reason_codes { QCA_NONE };
enum wlan_cm_sm_state { WLAN_CM_S_INIT, WLAN_CM_S_CONNECTED }; enum QDF_OPMODE { QDF_STA_MODE, QDF_P2P_CLIENT_MODE };
enum { SCAN_ENTRY_CON_STATE_NONE, SCAN_ENTRY_CON_STATE_ASSOC, CM_GENERIC_FAILURE, CM_ABORT_DUE_TO_NEW_REQ_RECVD,
	OSIF_NOT_HANDLED, OSIF_PRE_USERSPACE_UPDATE, OSIF_POST_USERSPACE_UPDATE, CM_SOURCE_INVALID = 0, CM_ID_INVALID = -1 };
enum wlan_cm_source { CM_OSIF_CONNECT = 1, CM_OSIF_CFG_CONNECT, CM_PEER_DISCONNECT, CM_SB_DISCONNECT, CM_OSIF_DISCONNECT, CM_INTERNAL_DISCONNECT };
struct qdf_mac_addr { uint8_t bytes[6]; };
struct ssid { int length; char ssid[33]; };
/* what net/wireless/core.h queues in wdev->event_list and cfg80211_event_work() handles later, in order */
enum { EV_OK = 1, EV_FAIL, EV_DISC_LOCAL, EV_DISC_AP };
struct wireless_dev { bool connected; struct net_device *netdev; int q[16], n; };
struct net_device { struct wireless_dev *w; };
struct vdev_osif_priv { struct wireless_dev *wdev; struct { wlan_cm_id last_id; int last_source; int cmd_id_lock; bool kernel_connected; } cm_info; };
struct wlan_objmgr_vdev { struct vdev_osif_priv p; };
struct wlan_cm_connect_resp { uint8_t vdev_id; uint8_t is_reassoc:1, send_disconnect:1; wlan_cm_id cm_id; struct qdf_mac_addr bssid; struct ssid ssid;
	int freq, connect_status, reason, status_code; };
struct wlan_cm_discon_rsp { struct { wlan_cm_id cm_id; struct { int vdev_id, source, reason_code; struct qdf_mac_addr bssid; } req; } req; struct { u8 *ptr; int len; } ap_discon_ie; };
struct wlan_cm_connect_req { struct qdf_mac_addr prev_bssid; };
struct cm_req { wlan_cm_id cm_id; bool failed_req; struct { struct wlan_cm_connect_req req; } connect_req; };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; struct cm_req *req; int state; };
struct bss_info { struct qdf_mac_addr bssid; int freq; struct ssid ssid; }; struct mlme_info { int assoc_state; };
static bool qdf_is_macaddr_zero(struct qdf_mac_addr *a) { static const uint8_t z[6]; return !memcmp(a, z, 6); }
#define qdf_copy_macaddr(d, s) (*(d) = *(s))
#define osif_nofl_info(...)
#define osif_debug(...)
#define osif_err(...)
#define pr_info(...)
#define mlme_debug(...)
#define qdf_spinlock_create(l)
#define qdf_spinlock_acquire(l)
#define qdf_spinlock_release(l)
#define wlan_vdev_mlme_get_opmode(v) QDF_STA_MODE
#define wlan_vdev_get_ospriv(v) (&(v)->p)
#define osif_cm_unlink_bss(...)
#define osif_check_and_unlink_bss(...)
#define osif_cm_connect_comp_ind(...)
#define osif_cm_disconnect_comp_ind(...)
#define osif_indicate_reassoc_results(v, p, r) put((p)->wdev, EV_FAIL)
#define osif_cm_indicate_qca_reason(...)
#define osif_cm_get_disconnect_reason(p, r) (r)
#define osif_cm_mac_to_qca_reason(r) QCA_NONE
#define qdf_mem_malloc_flags() 0
static void put(struct wireless_dev *w, int e) { if (w->n >= 16) abort(); w->q[w->n++] = e; }
static void osif_indcate_connect_results(struct wlan_objmgr_vdev *v, struct vdev_osif_priv *p, struct wlan_cm_connect_resp *r)
{ put(p->wdev, r->connect_status ? EV_FAIL : EV_OK); }
static void cfg80211_disconnected(struct net_device *d, int reason, const u8 *ie, size_t l, bool local, gfp_t g)
{ put(d->w, local ? EV_DISC_LOCAL : EV_DISC_AP); }
static struct cm_req *cm_get_req_by_cm_id(struct cnx_mgr *cm, wlan_cm_id id) { return cm->req && cm->req->cm_id == id ? cm->req : NULL; }
#define cm_get_state(c) (c)->state
#define cm_set_fils_connection(...)
#define cm_update_scan_db_on_connect_success(...)
#define cm_set_fils_wep_key(...)
#define cm_fill_connect_resp_from_req(...)
#define wlan_scan_update_mlme_by_bssinfo(...)
#define wlan_vdev_get_id(v) 0
#define cm_remove_cmd(c, id) ((c)->req = NULL)
static void cm_notify_connect_complete(struct cnx_mgr *cm, struct wlan_cm_connect_resp *r);
static void cm_notify_disconnect_complete(struct cnx_mgr *cm, struct wlan_cm_discon_rsp *r);
@CODE@
/* one STA: the kernel (sme.c), the driver and what is true */
struct world { struct wireless_dev w; struct vdev_osif_priv p; bool busy, busy_prev, link, told; wlan_cm_id id, next; };
static long orders, events, kinds[5], idle_prev, lost_disc, vdevs; static char trace[32];
static void work(struct world *s)
{
	for (int i = 0; i < s->w.n; i++) {                       /* __cfg80211_connect_result(), __cfg80211_disconnected() */
		if (s->w.q[i] == EV_OK) s->w.connected = true;
		if (s->w.q[i] >= EV_DISC_LOCAL) s->w.connected = false;
	}
	s->w.n = 0;
}
static bool step(struct world *s, char e)
{
	struct net_device nd = { &s->w }; s->w.netdev = &nd; s->p.wdev = &s->w;
	struct wlan_objmgr_vdev v = { s->p }; int before = s->w.n, want = 0;
	struct cm_req q = { s->id }; struct cnx_mgr cm = { &v, &q, WLAN_CM_S_INIT };
	struct wlan_cm_connect_resp r = { .cm_id = s->id };
	struct wlan_cm_discon_rsp d = { 0 };
	if (s->busy_prev) q.connect_req.req.prev_bssid.bytes[0] = 2;
	switch (e) {
	case 'c': case 'p':                                      /* cfg80211_connect(): connected needs PREV_BSSID, idle takes both */
		if (s->w.connected && e == 'c') return false;
		if (s->busy) {                                   /* the newer command is noted first, then the older one is flushed */
			v.p.cm_info.last_id = s->next; v.p.cm_info.last_source = CM_OSIF_CONNECT;
			cm_handle_connect_flush(&cm, &q);
		}
		if (e == 'p' && !s->w.connected) idle_prev++;
		lost_disc += s->link;                            /* the internal disconnect of the old AP is never reported */
		s->link = false; s->busy = true; s->busy_prev = e == 'p'; s->id = s->next++;
		v.p.cm_info.last_id = s->id; v.p.cm_info.last_source = CM_OSIF_CONNECT; break;
	case 'o': case 'f': case 'x':                            /* success, failure, failure of a command that was still waiting */
		if (!s->busy) return false;
		if (e == 'x') cm_handle_connect_flush(&cm, &q);
		else { r.connect_status = e == 'f'; if (e == 'o') cm.state = WLAN_CM_S_CONNECTED; cm_connect_complete(&cm, &r); }
		want = e == 'o' ? EV_OK : s->told ? EV_DISC_LOCAL : EV_FAIL;
		s->busy = false; s->link = s->told = e == 'o'; break;
	case 'a': case 'l': case 'd':                            /* the AP or the driver ends the link, userspace ends anything */
		if (e != 'd' && !s->link || e == 'd' && !s->link && !s->busy) return false;
		if (s->busy) { v.p.cm_info.last_id = CM_ID_INVALID; v.p.cm_info.last_source = CM_SOURCE_INVALID; cm_handle_connect_flush(&cm, &q); }
		d.req.cm_id = s->next++; d.req.req.source = e == 'a' ? CM_PEER_DISCONNECT : e == 'l' ? CM_SB_DISCONNECT : CM_OSIF_DISCONNECT;
		d.req.req.reason_code = 3; v.p.cm_info.last_id = d.req.cm_id; v.p.cm_info.last_source = d.req.req.source;
		cm_notify_disconnect_complete(&cm, &d);
		want = e == 'a' ? EV_DISC_AP : 0;                /* the others follow osif_is_disconnect_locally_generated() */
		if (!want) want = s->w.n > before ? s->w.q[s->w.n - 1] : -1;
		if (want > 0 && want < EV_DISC_LOCAL) want = EV_DISC_LOCAL;
		if (e == 'd' && want > 0) want = EV_DISC_LOCAL;
		s->busy = s->link = s->told = false; break;
	case 'w': if (!s->w.n) return false; work(s); return true;
	case 'v':                                                /* recovery: a new vdev, the kernel keeps what it has */
		if (s->busy || s->w.n) return false;
		memset(&v.p, 0, sizeof(v.p)); v.p.wdev = &s->w; osif_cm_osif_priv_init(&v); s->link = false; vdevs++; break;
	}
	s->p = v.p;
	check(s->w.n - before == !!want, "after %s: %d events instead of %d", trace, s->w.n - before, !!want);
	if (want && s->w.n > before) { check(s->w.q[s->w.n - 1] == want, "after %s: event %d instead of %d", trace, s->w.q[s->w.n - 1], want); kinds[want > 0 ? want : 0]++; events++; }
	struct world t = *s; work(&t);
	check(t.w.connected == s->told, "after %s: the kernel will be %sconnected", trace, t.w.connected ? "" : "not ");
	if (!s->busy && e != 'v' && !(s->told && !s->link)) check(t.w.connected == s->link, "after %s: the kernel and the link differ", trace);
	return true;
}
static void walk(struct world s, int depth)
{
	for (const char *e = "cpofxaldwv"; *e; e++) {
		struct world t = s; trace[depth] = *e; trace[depth + 1] = 0;
		if (bad || !step(&t, *e)) continue;
		orders++; if (depth + 1 < DEPTH) walk(t, depth + 1);
	}
	trace[depth] = 0;
}
int main(void)
{
	struct world s = { .next = 7 }; walk(s, 0);
	/* a roam that fails is told by its disconnect, a command that is not in the list any more was told before */
	struct wireless_dev w = { 0 }; struct wlan_objmgr_vdev v = { { &w, { 7 } } }; struct cm_req q = { 7 }; struct cnx_mgr cm = { &v, &q };
	struct wlan_cm_connect_resp r = { .cm_id = 7, .is_reassoc = 1, .connect_status = 1 };
	cm_connect_complete(&cm, &r); check(!w.n, "a failed roam is told as a connect result");
	cm.req = NULL; r.is_reassoc = 0; cm_connect_complete(&cm, &r); check(!w.n, "a removed command is told");
	printf("SUMMARY checks=%d orders=%ld events=%ld connected=%ld failed=%ld disconnected=%ld by the AP=%ld previous AP named while idle=%ld silent disconnects=%ld new vdevs=%ld\n",
	       cases, orders, events, kinds[EV_OK], kinds[EV_FAIL], kinds[EV_DISC_LOCAL], kinds[EV_DISC_AP], idle_prev, lost_disc, vdevs);
	return bad;
}
"""
END = "\t\tosif_priv->cm_info.kernel_connected =\n\t\t\tQDF_IS_STATUS_SUCCESS(rsp->connect_status);\n"
mistakes = {
    "the failure of an idle station ends a connection": ("else if (QDF_IS_STATUS_ERROR(rsp->connect_status) &&\n\t\t osif_priv->cm_info.kernel_connected)", "else if (QDF_IS_STATUS_ERROR(rsp->connect_status))"),
    "the old connection stays in the kernel": ("else if (QDF_IS_STATUS_ERROR(rsp->connect_status) &&\n\t\t osif_priv->cm_info.kernel_connected)", "else if (0)"),
    "a good result disconnects": ("else if (QDF_IS_STATUS_ERROR(rsp->connect_status) &&\n", "else if (\n"),
    "the AP is blamed": ("WLAN_REASON_UNSPECIFIED, true,", "WLAN_REASON_UNSPECIFIED, false,"),
    "the connect result is not noted": (END, "\t\t;\n"),
    "a failed connect is not noted": (END, "\t\tif (!rsp->connect_status) osif_priv->cm_info.kernel_connected = true;\n"),
    "a disconnect is not noted": ("\tosif_priv->cm_info.kernel_connected = false;\n", ""),
    "a new vdev forgets the kernel": ("\tosif_priv->cm_info.kernel_connected =\n\t\t\tosif_cm_is_kernel_connected(osif_priv->wdev);\n", ""),
    "a dropped result is noted": ("\tstatus = osif_validate_connect_and_reset_src_id(osif_priv, rsp);\n", "\tosif_priv->cm_info.kernel_connected = false;\n\tstatus = osif_validate_connect_and_reset_src_id(osif_priv, rsp);\n"),
    "the kernel is not told": ("\tcfg80211_disconnected(dev,", "\tif (0) cfg80211_disconnected(dev,"),
    "a flushed command is not told": ("\tcm_notify_connect_complete(cm_ctx, resp);\n\tqdf_mem_free(resp);", "\tqdf_mem_free(resp);"),
    "a failed roam is told": ("\t\tsend_ind = false;\n", "\t\t;\n"),
}


def run(text, depth=8):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(COMMON + HARNESS.replace("@CODE@", text).replace("DEPTH", str(depth)))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("the kernel hears the wrong end of a connect")
assert min(int(x) for x in re.findall(r"=(\d+)", out)) > 100, "too few events of one kind"
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new), 6)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
