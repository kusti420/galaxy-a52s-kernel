#!/usr/bin/env python3
"""test-lock-refs.py SRC : locks and references on the paths of cmn-0909..0911, qcacld-0053 and qcacld-0054.
SRC is the built source (host.sh or bsp612/round/wlan/source.sh). The real functions run on the PC with locks that
notice a second lock by the same owner and peers that are really taken off the list by the last release.
exit 0 = all right, 1 = a path is wrong, 2 = the test could not be built."""
import re, subprocess, sys, tempfile
from pathlib import Path
S = Path(sys.argv[1])
CMN, QCA = S/'qca-wifi-host-cmn', S/'qcacld-3.0'

def stop(why):
    print('CANNOT TEST:', why); sys.exit(2)

def func(path, name):
    m = re.search(r'^(?:static |struct |QDF_STATUS|int |void )[^;{}()]*?\b' + name + r'\([^;{]*?\)\n\{.*?^\}\n', path.read_text(), re.M | re.S)
    return m.group(0) if m else stop(f'no {name} in {path}')

def cut(path, a, b):
    s = path.read_text()
    if s.count(a) != 1: stop(f'{path.name}: {s.count(a)} times: {a}')
    i = s.index(a); return s[i:s.index(b, i)]

HEAD = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#define BAD(...) do { printf(__VA_ARGS__); puts(""); exit(1); } while (0)
typedef enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, QDF_STATUS_E_FAULT, QDF_STATUS_E_NULL_VALUE, QDF_STATUS_E_INVAL, QDF_STATUS_E_RESOURCES } QDF_STATUS;
static void lock(int *l) { if (*l) BAD("lock taken twice"); *l = 1; }
static void unlock(int *l) { if (!*l) BAD("unlock of an open lock"); *l = 0; }
"""
OBJ = CMN/'umac/cmn_services/obj_mgr/src/wlan_objmgr_vdev_obj.c'
objmgr = HEAD + r"""
#define obj_mgr_err(...) do { } while (0)
#define WLAN_OBJ_STATE_CREATED 1
#define WLAN_ADDR_EQ(a, b) memcmp(a, b, 6)      /* 0 = equal, as in the driver */
typedef int wlan_objmgr_ref_dbgid;
struct wlan_objmgr_peer { int ref, state; uint8_t mac[6]; struct wlan_objmgr_peer *next; };
typedef struct { struct wlan_objmgr_peer *head; } qdf_list_t;
struct wlan_objmgr_vdev { int lock, ref, obj_state; struct { qdf_list_t wlan_peer_list; } vdev_objmgr; } V;
typedef void (*wlan_objmgr_vdev_op_handler)(struct wlan_objmgr_vdev *, void *, void *);
static int gone, seen, race;
#define wlan_vdev_obj_lock(v) lock(&(v)->lock)
#define wlan_vdev_obj_unlock(v) unlock(&(v)->lock)
#define wlan_vdev_get_id(v) 0
#define wlan_objmgr_vdev_get_ref(v, i) ((v)->ref++)
#define wlan_objmgr_vdev_release_ref(v, i) ((v)->ref--)
#define wlan_vdev_peer_list_peek_head(l) ((l)->head)
#define wlan_peer_get_next_peer_of_vdev(l, p) ((p)->next)
#define wlan_peer_get_macaddr(p) ((p)->mac)
static void wlan_objmgr_peer_release_ref(struct wlan_objmgr_peer *p, int id) {
    struct wlan_objmgr_peer **q;
    if (p->ref <= 0) BAD("release of a free peer");
    if (--p->ref) return;
    lock(&V.lock);
    for (q = &V.vdev_objmgr.wlan_peer_list.head; *q && *q != p; q = &(*q)->next);
    if (!*q) BAD("peer not in the list");
    *q = p->next; p->next = (void *)-1; gone++;
    unlock(&V.lock);
}
static void delete_peer(struct wlan_objmgr_peer *p) { p->state = 0; p->ref--; }  /* another CPU; ours is not the last */
static QDF_STATUS wlan_objmgr_peer_try_get_ref(struct wlan_objmgr_peer *p, int id) {
    if (p->state != 1) return QDF_STATUS_E_RESOURCES;
    p->ref++;
    if (race) delete_peer(p);
    return QDF_STATUS_SUCCESS;
}
""" + func(OBJ, 'wlan_objmgr_iterate_peerobj_list') + func(OBJ, 'wlan_objmgr_vdev_find_peer_by_mac') + r"""
static struct wlan_objmgr_peer P[5];
static void fill(void) {
    memset(&V, 0, sizeof V); V.ref = 1; V.obj_state = 1; gone = seen = race = 0;
    for (int i = 0; i < 5; i++) { P[i] = (struct wlan_objmgr_peer){ 1, 1, { i }, i < 4 ? &P[i + 1] : NULL }; }
    V.vdev_objmgr.wlan_peer_list.head = P;
}
static void visit(struct wlan_objmgr_vdev *v, void *p, void *mask) {
    if (!v->lock) BAD("handler without the vdev lock");
    seen++; if (*(int *)mask >> ((struct wlan_objmgr_peer *)p)->mac[0] & 1) delete_peer(p);
}
int main(void) {
    for (int mask = 0; mask < 32; mask++) for (int dead = -1; dead < 5; dead++) {
        fill(); if (dead >= 0) { P[dead].state = 0; P[dead].ref = 1; }
        if (wlan_objmgr_iterate_peerobj_list(&V, visit, &mask, 0)) BAD("iterate failed");
        int m = dead >= 0 ? mask & ~(1 << dead) : mask;
        if (V.lock || V.ref != 1) BAD("vdev lock %d, references %d", V.lock, V.ref);
        if (seen != (dead < 0 ? 5 : 4) || gone != __builtin_popcount(m)) BAD("mask %d: %d seen, %d gone", mask, seen, gone);
        for (int i = 0; i < 5; i++) if (P[i].ref != !(m >> i & 1)) BAD("peer %d has %d references", i, P[i].ref);
    }
    for (int i = 0; i < 6; i++) for (int r = 0; r < 2; r++) {
        uint8_t mac[6] = { i }; fill(); race = r;
        struct wlan_objmgr_peer *p = wlan_objmgr_vdev_find_peer_by_mac(&V, mac, 0);
        if (p != (i < 5 ? &P[i] : NULL)) BAD("wrong peer");
        if (V.lock || V.ref != 1) BAD("find: vdev lock %d, references %d", V.lock, V.ref);
        if (p) wlan_objmgr_peer_release_ref(p, 0);
        for (int k = 0; k < 5; k++) if (P[k].ref != !(r && k == i)) BAD("find: peer %d has %d references", k, P[k].ref);
    }
}
"""
clear = HEAD + r"""
struct cdp_soc_t { int x; }; struct dp_soc { int x; }; struct qdf_mac_addr { uint8_t bytes[6]; };
struct dp_peer { int ref, valid; } P;
#define cdp_soc_t_to_dp_soc(s) ((struct dp_soc *)(s))
#define DP_VDEV_ALL 0
#define DP_MOD_ID_CDP 0
static bool found; static int cleared;
static struct dp_peer *dp_peer_find_hash_find(struct dp_soc *s, uint8_t *m, int a, int b, int c) { if (!found) return NULL; P.ref++; return &P; }
#define dp_peer_unref_delete(p, m) ((p)->ref--)
#define dp_clear_peer_internal(s, p) (cleared++)
""" + func(CMN/'dp/wifi3.0/dp_peer.c', 'dp_clear_peer') + r"""
int main(void) {
    struct qdf_mac_addr m = { { 0 } };
    for (int i = 0; i < 3; i++) {
        found = i; P.valid = i == 2; P.ref = 1; cleared = 0;
        QDF_STATUS s = dp_clear_peer(NULL, 0, m);
        if (P.ref != 1) BAD("%d references left", P.ref - 1);
        if (cleared != (i == 2) || (s == QDF_STATUS_SUCCESS) != (i == 2)) BAD("wrong result");
    }
}
"""
defrag = HEAD + r"""
struct tid { int tid_lock; uint32_t defrag_timeout_ms; };
struct dp_peer { int ref; struct tid rx_tid[1]; };
struct dp_soc { struct { struct { uint32_t timeout_ms; } defrag; } rx; }; struct dp_pdev { struct dp_soc *soc; };
static struct dp_peer *waiting;
#define qdf_system_ticks() 5
#define qdf_system_ticks_to_msecs(x) (x)
#define DP_MOD_ID_RX_ERR 0
#define dp_rx_defrag_waitlist_add(p, t) (waiting = (p))
static void dp_peer_unref_delete(struct dp_peer *p, int m) { if (!--p->ref) memset(p, 0x6b, sizeof *p); }
static void qdf_spin_unlock_bh(int *l) { if (*l != 1) BAD("the lock was unlocked after its peer was given back"); *l = 0; }
static QDF_STATUS part(struct dp_peer *peer, struct dp_pdev *pdev, struct tid *rx_tid, int tid, bool all_frag_present) {
""" + cut(CMN/'dp/wifi3.0/dp_rx_defrag.c', '\t/* Yet to receive more fragments for this sequence number */\n\tif (!all_frag_present) {', '\tQDF_TRACE(QDF_MODULE_ID_TXRX, QDF_TRACE_LEVEL_DEBUG,\n\t\t  "All fragments received') + r"""
    return QDF_STATUS_E_FAILURE;
}
int main(void) {
    struct dp_soc s = { { { 100 } } }; struct dp_pdev d = { &s }; struct dp_peer p = { 1, { { 1 } } };
    if (part(&p, &d, p.rx_tid, 0, false) || p.ref == 1 || !waiting) BAD("reference kept");
}
"""
roam = HEAD + r"""
struct completion { int done; };
struct hdd_context { void *pdev; }; struct hdd_adapter { int vdev_id; struct { bool is_disabled; struct completion disable_lfr_event; } lfr_fw_status; } A;
#define INIT_COMPLETION(c) ((c).done = 0)
#define hdd_err(...) do { } while (0)
#define ucfg_is_rso_enabled(p, v) true
#define hdd_cm_is_vdev_associated(a) true
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == QDF_STATUS_SUCCESS)
#define qdf_status_to_os_return(s) ((s) ? -5 : 0)
#define msecs_to_jiffies(x) (x)
#define WAIT_TIME_RSO_CMD_STATUS 1
#define ETIMEDOUT 110
#define EBUSY 16
static bool answer;
static QDF_STATUS ucfg_user_space_enable_disable_rso(void *p, int v, uint32_t on) {
    if (answer && !on) { A.lfr_fw_status.is_disabled = true; A.lfr_fw_status.disable_lfr_event.done++; }
    return QDF_STATUS_SUCCESS;
}
static unsigned long wait_for_completion_timeout(struct completion *c, int t) { if (!c->done) return 0; c->done--; return 1; }
static int set(struct hdd_context *hdd_ctx, struct hdd_adapter *adapter, uint32_t is_fast_roam_enabled) {
    int ret; QDF_STATUS qdf_status; unsigned long rc; bool roaming_enabled;
""" + cut(QCA/'core/hdd/src/wlan_hdd_cfg80211.c', '\troaming_enabled = ucfg_is_rso_enabled(hdd_ctx->pdev, adapter->vdev_id);\n\n', '\thdd_exit();') + r"""
    return ret;
}
int main(void) {
    struct hdd_context c = { 0 };
    answer = true; if (set(&c, &A, 0)) BAD("the answer of the firmware was lost");
    A.lfr_fw_status.disable_lfr_event.done = 1; answer = false;      /* a late answer of the request before */
    if (set(&c, &A, 0) != -ETIMEDOUT) BAD("an old answer was taken for the new one");
    if (set(&c, &A, 1)) BAD("enable waits");
}
"""
CP = QCA/'components/cp_stats/dispatcher/src/wlan_cp_stats_mc_ucfg_api.c'
cp = HEAD + r"""
struct wlan_objmgr_psoc { int x; } PS; struct wlan_objmgr_vdev { int lock; } V;
struct wake_lock_stats { uint32_t icmpv4_count, icmpv6_count, ipv6_mcast_ra_stats, ipv6_mcast_ns_stats, ipv6_mcast_na_stats, bcast_wake_up_count, ipv4_mcast_wake_up_count, ipv6_mcast_wake_up_count, ucast_wake_up_count; };
struct psoc_mc_cp_stats { struct wake_lock_stats wow_stats; } M; struct psoc_cp_stats { int l; void *obj_stats; } C;
enum qdf_proto_subtype { QDF_PROTO_ICMP_REQ, QDF_PROTO_ICMP_RES, QDF_PROTO_ICMPV6_REQ, QDF_PROTO_ICMPV6_RES, QDF_PROTO_ICMPV6_RS, QDF_PROTO_ICMPV6_RA, QDF_PROTO_ICMPV6_NS, QDF_PROTO_ICMPV6_NA };
#define QDF_BCAST_MAC_ADDR 0xff
#define QDF_MCAST_IPV4_MAC_ADDR 1
#define QDF_MCAST_IPV6_MAC_ADDR 0x33
#define cp_stats_err(...) do { } while (0)
#define wlan_cp_stats_get_psoc_stats_obj(p) (&C)
#define wlan_cp_stats_psoc_obj_lock(p) lock(&(p)->l)
#define wlan_cp_stats_psoc_obj_unlock(p) unlock(&(p)->l)
#define wlan_vdev_obj_lock(v) lock(&(v)->lock)
#define wlan_vdev_obj_unlock(v) unlock(&(v)->lock)
#define wlan_vdev_get_psoc(v) (&PS)
#define qdf_mem_copy memcpy
""" + ''.join(func(CP, 'ucfg_mc_cp_stats_' + n) for n in ('inc_wake_lock_stats_by_protocol', 'inc_wake_lock_stats_by_dst_addr', 'get_vdev_wake_lock_stats')) + r"""
int main(void) {
    struct wake_lock_stats o; uint8_t mac[6] = { 0 };
    for (int i = 0; i < 2; i++) {
        QDF_STATUS want = i ? QDF_STATUS_SUCCESS : QDF_STATUS_E_NULL_VALUE; C.obj_stats = i ? &M : NULL;
        if (ucfg_mc_cp_stats_inc_wake_lock_stats_by_protocol(&PS, 0, QDF_PROTO_ICMP_REQ) != want || C.l) BAD("by_protocol: lock %d", C.l);
        if (ucfg_mc_cp_stats_inc_wake_lock_stats_by_dst_addr(&PS, 0, mac) != want || C.l) BAD("by_dst_addr: lock %d", C.l);
        if (ucfg_mc_cp_stats_get_vdev_wake_lock_stats(&V, &o) != want || C.l) BAD("get_vdev: lock %d", C.l);
    }
}
"""
bad = 0
with tempfile.TemporaryDirectory() as t:
    for name, code in ('objmgr', objmgr), ('clear peer', clear), ('defrag', defrag), ('roam stop', roam), ('cp_stats', cp):
        c = Path(t)/'t.c'; c.write_text(code)
        r = subprocess.run(['cc', '-O1', '-w', '-Werror=implicit-function-declaration', '-fsanitize=undefined', '-o', t + '/t', str(c)], capture_output=True, text=True)
        if r.returncode: stop(name + ': ' + r.stderr[:2000])
        r = subprocess.run([t + '/t'], capture_output=True, text=True, timeout=20)
        print('ok  ' if not r.returncode else 'FAIL', name, (r.stdout + r.stderr).strip())
        bad |= r.returncode != 0
sys.exit(bad)
