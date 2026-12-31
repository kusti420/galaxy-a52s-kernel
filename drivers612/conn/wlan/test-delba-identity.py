#!/usr/bin/env python3
"""a DELBA completion may change only the RX block ack session its own frame was sent for

Real code from the 2K jump, the 64/256 window change and the firmware request through cds, wma and lim to the frame
descriptor and back through the completion. All event orders up to a depth on one TID, then random ones on two peers
with two TIDs. The model knows for which peer, TID and session every frame was sent; the driver does not see it. A DELBA
that never becomes a frame (limit for some APs, no memory, a full message queue) must not stay pending."""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""          # "red": show how the source fails, without the mistakes


def fn(path, name, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) == 1 or (not need and not found), (name, len(found))
    return found[0] if found else ""


C, Q = "qca-wifi-host-cmn/", "qcacld-3.0/"
PEER, ERR, M = C + "dp/wifi3.0/dp_peer.c", C + "dp/wifi3.0/dp_rx_err.c", C + "umac/cmn_services/mgmt_txrx/"
LIM, WMA = Q + "core/mac/src/pe/lim/", Q + "core/wma/src/wma_data.c"
ids = "\n".join(re.findall(r"^#define DP_DELBA_ID_.*$|^static qdf_atomic_t dp_delba_seq;$", (S / PEER).read_text(errors="replace"), re.M))
real = [fn(C + "dp/inc/cdp_txrx_cmn.h", "cdp_delba_tx_completion"),
        fn(PEER, "dp_rx_tid_delba_start", False), fn(PEER, "dp_rx_tid_delba_not_sent", False), fn(PEER, "dp_teardown_256_ba_sessions"), fn(PEER, "dp_check_ba_buffersize"),
        fn(PEER, "dp_addba_requestprocess_wifi3"), fn(PEER, "dp_addba_resp_tx_completion_wifi3"),
        fn(PEER, "dp_delba_process_wifi3"), fn(PEER, "dp_delba_tx_completion_wifi3"), fn(PEER, "dp_rx_delba_ind_handler"),
        fn(ERR, "dp_2k_jump_handle"), fn(Q + "core/cds/src/cds_api.c", "cds_send_delba"),
        fn(Q + "core/wma/src/wma_main.c", "wma_send_msg_by_priority"), fn(Q + "core/wma/src/wma_main.c", "wma_send_msg_high_priority"),
        fn(WMA, "wma_drop_delba"), fn(WMA, "wma_dp_send_delba_ind"),
        fn(M + "core/src/wlan_mgmt_txrx_main.c", "wlan_mgmt_txrx_desc_get"), fn(M + "core/src/wlan_mgmt_txrx_main.c", "wlan_mgmt_txrx_desc_put"),
        fn(M + "dispatcher/src/wlan_mgmt_txrx_utils_api.c", "wlan_mgmt_txrx_mgmt_frame_tx"),
        fn(M + "dispatcher/src/wlan_mgmt_txrx_tgt_api.c", "tgt_mgmt_txrx_tx_completion_handler"),
        fn(LIM + "lim_send_management_frames.c", "lim_delba_tx_complete_cnf"),
        fn(LIM + "lim_send_management_frames.c", "lim_send_delba_action_frame"),
        fn(LIM + "lim_link_monitoring_algo.c", "lim_req_send_delba_ind_process")]
# wma_tx_packet() is too large to run: its real head and its real call into the frame layer, with the PMF copy in between
wma = fn(WMA, "wma_tx_packet")
head = wma[:wma.index("\n{\n")]
calls = re.findall(r"\tstatus = wlan_mgmt_txrx_mgmt_frame_tx\(.*?\);\n", wma, re.S)
assert len(calls) == 1
types = (S / (Q + "core/wma/inc/wma_types.h")).read_text(errors="replace")
macro = re.search(r"^#define wma_tx_frameWithTxComplete\(.*?[^\\]\n", types, re.M | re.S).group(0)
proto = "".join(re.sub(r"^static inline ", "static ", t[:t.index("\n{\n")]) + ";\n" for t in real if t) + head + ";\n"
CODE = ids + "\n" + macro + "\n".join(real) + head + r"""
{
	tp_wma_handle wma_handle = wma_context; struct wlan_objmgr_peer *peer = &W.obj; int status;
	struct wmi_mgmt_params mgmt_param = { .vdev_id = vdev_id };
	tpSirMacMgmtHdr h = (void *)((qdf_nbuf_t)tx_frame)->data;

	if (W.refuse_tx) { cds_packet_free(tx_frame); return QDF_STATUS_E_FAILURE; }
	if (h->fc.wep) {                                 /* PMF: a new buffer, an empty CCMP header before the body */
		uint8_t *f; void *p;
		cds_packet_alloc(frmLen + 16, (void **)&f, &p); memset(f, 0, frmLen + 16);
		memcpy(f, h, sizeof(*h)); memcpy(f + sizeof(*h) + 8, (uint8_t *)pData + sizeof(*h), frmLen - sizeof(*h));
		cds_packet_free(tx_frame); tx_frame = p;
	}
""" + calls[0] + r"""	if (status) { cds_packet_free(tx_frame); return QDF_STATUS_E_FAILURE; }
	return QDF_STATUS_SUCCESS;
}
"""

PRE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <errno.h>
typedef int QDF_STATUS; typedef int qdf_atomic_t; typedef unsigned long qdf_time_t; typedef int qdf_spinlock_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM, QDF_STATUS_E_NULL_VALUE, QDF_STATUS_E_RESOURCES };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_MAC_ADDR_FMT "%s"
#define QDF_MAC_ADDR_REF(a) ""
#define QDF_MAC_ADDR_SIZE 6
#define QDF_BUG(x) abort()
#define qdf_assert_always(c) do { if (!(c)) abort(); } while (0)
#define qdf_mem_copy memcpy
#define qdf_mem_zero(p, n) memset(p, 0, n)
#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_inc_return(p) (*(p) = (int)((unsigned)*(p) + 1))
#define qdf_min(a, b) ((a) < (b) ? (a) : (b))
#define NOLOG(...) do { } while (0)
#define dp_peer_debug NOLOG
#define dp_peer_info NOLOG
#define dp_peer_err NOLOG
#define dp_info NOLOG
#define dp_err NOLOG
#define dp_info_rl NOLOG
#define dp_rx_err_info_rl NOLOG
#define dp_cdp_debug NOLOG
#define wma_err NOLOG
static int recovering;
#define qdf_is_recovering() recovering
#define wma_debug NOLOG
#define pe_err NOLOG
#define pe_warn NOLOG
#define pe_debug NOLOG
#define mgmt_txrx_err NOLOG
#define MTRACE(x)
#define DP_STATS_INC(...)
enum { DP_RX_BA_INACTIVE, DP_RX_BA_ACTIVE, DP_RX_BA_IN_PROGRESS };
enum { DP_MOD_ID_CDP, DP_MOD_ID_HTT, DP_MOD_ID_RX_ERR, WLAN_MGMT_NB_ID, WLAN_MLME_CM_ID, WLAN_UMAC_COMP_MGMT_TXRX, WLAN_UMAC_COMP_MLME };
enum { QDF_MODULE_ID_SOC, QDF_MODULE_ID_WMA, QDF_MODULE_ID_PE };
enum cdp_delba_rcode { CDP_DELBA_REASON_NONE, CDP_DELBA_2K_JUMP };
enum { DP_MAX_TIDS = 17, IEEE80211_SEQ_MAX = 4096, DP_MAX_DELBA_RETRY = 3, DP_RX_BA_SESSION_DISABLE = 1, IEEE80211_STATUS_SUCCESS = 0,
	IEEE80211_STATUS_REFUSED = 37, IEEE80211_REASON_QOS_SETUP_REQUIRED = 38, FRAME_MASK_IPV4_ARP = 1, CDP_DELBA_INTERVAL_MS = 1000,
	WLAN_UMAC_VDEV_ID_MAX = 0xff, MGMT_DESC_POOL_MAX = 8, SIR_HAL_REQ_SEND_DELBA_REQ_IND = 1 };
enum { WMI_MGMT_TX_COMP_TYPE_COMPLETE_OK, WMI_MGMT_TX_COMP_TYPE_DISCARD };
enum { ACTION_CATEGORY_BACK = 3, DELBA = 2, SIR_MAC_MGMT_FRAME = 0, SIR_MAC_MGMT_ACTION = 13, HAL_USE_BD_RATE2_FOR_MANAGEMENT_FRAME = 0x40,
	QDF_P2P_CLIENT_MODE = 1, QDF_P2P_GO_MODE = 2, ANI_TXDIR_TODS = 1 };
typedef enum { TXRX_FRM_802_11_MGMT } eFrameType; typedef int eFrameTxDir; enum rateid { RATEID_DEFAULT };
enum wlan_umac_comp_id { COMP0 };
typedef struct nbuf { bool used; uint32_t len; uint8_t data[64]; } *qdf_nbuf_t;
#define qdf_nbuf_data(b) ((b)->data)
typedef uint8_t tSirMacAddr[6];
typedef struct { struct { uint8_t wep, subType; } fc; uint16_t dur; uint8_t da[6], sa[6], bssId[6]; uint16_t seq; } tSirMacMgmtHdr, *tpSirMacMgmtHdr;
struct sDot11fdelba_req { struct { int category; } Category; struct { int action; } Action; struct { int initiator, tid; } delba_param_set; struct { int code; } Reason; };
#define DOT11F_FAILED(s) ((s) != 0)
#define DOT11F_WARNED(s) 0
struct mac_context { int x; };
struct pe_session { uint8_t self_mac_addr[6], bssId[6]; int curr_op_freq, opmode, peSessionId; };
struct lim_delba_req_info { uint8_t vdev_id; tSirMacAddr peer_macaddr; uint8_t tid; uint8_t reason_code; uint32_t delba_id; };
struct scheduler_msg { void *bodyptr; int type; uint32_t bodyval; void *flush_callback; };
#define wma_discard_fw_event NULL
struct wmi_mgmt_params { void *tx_frame; uint8_t vdev_id; uint16_t desc_id; };
struct wlan_objmgr_psoc { int x; }; struct wlan_objmgr_pdev { int x; }; struct wlan_objmgr_vdev { int x; }; struct wlan_objmgr_peer { int refs; };
struct cdp_ctrl_objmgr_psoc; struct mgmt_txrx_desc_elem_t; struct mgmt_txrx_priv_pdev_context; struct cdp_soc_t; struct dp_peer; struct dp_soc; struct dp_rx_tid;
typedef struct cdp_soc_t *ol_txrx_soc_handle;
typedef struct wma { struct wlan_objmgr_psoc *psoc; void *mac_context; } *tp_wma_handle;
typedef void (*wma_tx_dwnld_comp_callback)(void *, qdf_nbuf_t, uint32_t);
typedef QDF_STATUS (*wma_tx_ota_comp_callback)(void *, qdf_nbuf_t, uint32_t, void *);
typedef void (*mgmt_tx_download_comp_cb)(void *, qdf_nbuf_t, uint32_t);
typedef QDF_STATUS (*mgmt_ota_comp_cb)(void *, qdf_nbuf_t, uint32_t, void *);
@PROTO@
typedef __typeof__(cds_send_delba) send_delba_fn; typedef __typeof__(dp_delba_tx_completion_wifi3) completion_fn;
struct ol_if_ops { send_delba_fn *send_delba; };
struct cdp_cmn_ops { completion_fn *delba_tx_completion; }; struct cdp_ops { struct cdp_cmn_ops *cmn_drv_ops; };
struct cdp_soc_t { struct ol_if_ops *ol_ops; struct cdp_ops *ops; };
struct dp_soc { struct cdp_soc_t cdp_soc; void *ctrl_psoc; int per_tid_basize_max_tid; };
struct pdev { struct dp_soc *soc; }; struct vdev { struct pdev *pdev; int vdev_id; };
struct dp_rx_tid { int tid_lock, num_of_addba_req, num_of_delba_req, num_addba_rsp_failed, num_addba_rsp_success, ba_status, rx_ba_win_size_override,
	ba_win_size, dialogtoken, startseqnum, statuscode, userstatuscode, delba_tx_fail_cnt, delba_tx_success_cnt;
	uint8_t delba_tx_status, delba_tx_retry, delba_rcode; uint32_t delba_tx_id; void *hw_qdesc_vaddr_unaligned; };
struct dp_peer { struct dp_rx_tid rx_tid[DP_MAX_TIDS]; struct vdev *vdev; union { uint8_t raw[6]; } mac_addr;
	int active_ba_session_cnt, hw_buffer_size, kill_256_sessions, is_default_route_set, serial; };
typedef struct node { struct node *next; } qdf_list_node_t; typedef struct { qdf_list_node_t *head; int count, max_size; } qdf_list_t;
struct mgmt_txrx_desc_elem_t { qdf_list_node_t entry; mgmt_tx_download_comp_cb tx_dwnld_cmpl_cb; mgmt_ota_comp_cb tx_ota_cmpl_cb; qdf_nbuf_t nbuf;
	uint32_t desc_id; struct wlan_objmgr_peer *peer; void *context; uint8_t vdev_id; bool in_use; };
struct mgmt_txrx_priv_pdev_context { struct { qdf_list_t free_list; struct mgmt_txrx_desc_elem_t *pool; int desc_pool_lock; } mgmt_desc_pool; int wakelock_tx_cmp, wakelock_tx_runtime_cmp; };
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define qdf_wake_lock_timeout_acquire(...)
#define qdf_wake_lock_release(...)
#define qdf_runtime_pm_prevent_suspend(...)
#define qdf_runtime_pm_allow_suspend(...)

enum { FRAMES = 16, PEERS = 2, TIDS = 2 };
static const int tidno[TIDS] = { 5, 0 };
enum { QUEUED, INFLIGHT, DONE };
enum { LOSE_NOTHING, NO_POST, NO_MEMORY, LIMIT, LOSSES };          /* what happens to a DELBA before it is a frame */
struct frame { int where, peer, serial, tid, session, desc; struct lim_delba_req_info *req; };
static struct world {
	struct dp_soc soc; struct pdev pd; struct vdev v; struct dp_peer peer[PEERS]; int peer_refs, setup_fail, refuse_tx, pmf, serial, lose; unsigned long clk, last_sent; uint32_t newer;
	struct mgmt_txrx_priv_pdev_context ctx; struct mgmt_txrx_desc_elem_t pool[MGMT_DESC_POOL_MAX]; struct wlan_objmgr_peer obj;
	struct nbuf nb[MGMT_DESC_POOL_MAX + 4]; struct { bool used; struct lim_delba_req_info r; } req[FRAMES];
	struct frame f[FRAMES]; int nf, last_desc;
	/* the model: which frame may end the session of this TID, its retries, number of the session */
	struct { int state, want, retry, session, response; } m[PEERS][TIDS];
} W;
static struct mac_context the_mac; static struct wlan_objmgr_psoc the_psoc; static struct wlan_objmgr_pdev the_pdev; static struct wlan_objmgr_vdev the_vdev;
static struct wma the_wma = { &the_psoc, &the_mac }; static struct pe_session the_session;
static struct ol_if_ops the_ol; static struct cdp_cmn_ops the_cmn; static struct cdp_ops the_ops = { &the_cmn };
static long lost, cases, stale, own, refusals, retries, pmfs, replaced, restarts, bad; static char trace[4000]; static int tlen;
#define check(c, ...) do { cases++; if (!(c)) { if (bad++ < 3) { printf("FAIL "); printf(__VA_ARGS__); printf("\n  after:%.*s\n", tlen, trace); } } } while (0)
#define qdf_spin_lock_bh(l) check((*(l))++ == 0, "lock taken twice")
#define qdf_spin_unlock_bh(l) check(--(*(l)) == 0, "unlock without a lock")

static void *cds_get_context(int id) { return id == QDF_MODULE_ID_SOC ? (void *)&W.soc : id == QDF_MODULE_ID_WMA ? (void *)&the_wma : (void *)&the_mac; }
static struct dp_peer *find(const uint8_t *mac) { W.peer_refs++; return &W.peer[mac[5]]; }
#define dp_peer_get_tgt_peer_hash_find(s, mac, a, v, m) find(mac)
static struct dp_peer *dp_peer_get_ref_by_id(struct dp_soc *s, int id, int m) { W.peer_refs++; return &W.peer[id]; }
#define dp_peer_unref_delete(p, m) (W.peer_refs--)
#define dp_rx_tid_update_wifi3(...) 0
static int dp_rx_tid_setup_wifi3(struct dp_peer *p, int tid, uint32_t win, uint32_t ssn)
{
	struct dp_rx_tid *t = &p->rx_tid[tid];
	if (W.setup_fail) return QDF_STATUS_E_FAILURE;
	t->ba_win_size = win;
	if (!t->hw_qdesc_vaddr_unaligned) { t->hw_qdesc_vaddr_unaligned = &W; t->delba_tx_status = 0; }
	return 0;
}
#define dp_rx_deliver_special_frame(...) false
#define qdf_nbuf_free(b) cds_packet_free(b)
#define cds_packet_free(b) do { check(((qdf_nbuf_t)(b))->used, "buffer freed twice"); ((qdf_nbuf_t)(b))->used = false; } while (0)
static int cds_packet_alloc(int n, void **data, void **pkt)
{
	for (unsigned i = 0; i < sizeof(W.nb) / sizeof(W.nb[0]); i++) if (!W.nb[i].used) {
		W.nb[i].used = true; W.nb[i].len = n; *data = W.nb[i].data; *pkt = &W.nb[i]; return 0; }
	abort();
}
static void *qdf_mem_malloc(size_t n)
{
	if (W.lose == NO_MEMORY) return NULL;
	for (int i = 0; i < FRAMES; i++) if (!W.req[i].used) { W.req[i].used = true; memset(&W.req[i].r, 0, n); return &W.req[i].r; }
	abort();
}
static void qdf_mem_free(void *p) { for (int i = 0; i < FRAMES; i++) if (p == &W.req[i].r) { check(W.req[i].used, "request freed twice"); W.req[i].used = false; } }
#define qdf_mc_timer_get_system_time() W.clk
#define wlan_objmgr_get_vdev_by_id_from_psoc(...) (&the_vdev)
#define wlan_objmgr_vdev_release_ref(...)
#define wlan_mlme_is_ba_2k_jump_iot_ap(v) (W.lose == LIMIT)
#define wlan_mlme_get_last_delba_sent_time(v) W.last_sent
#define wlan_mlme_set_last_delba_sent_time(v, t) (W.last_sent = (t))
#define wlan_reg_is_5ghz_ch_freq(f) true
#define wlan_reg_is_6ghz_chan_freq(f) false
#define pe_find_session_by_vdev_id(m, v) (&the_session)
#define lim_populate_mac_header(m, f, t, s, to, from) memcpy(((tpSirMacMgmtHdr)(f))->da, to, 6)
#define sir_copy_mac_addr(a, b)
#define lim_set_protected_bit(m, s, p, h) ((h)->fc.wep = W.pmf)
static uint32_t dot11f_get_packed_delba_req_size(void *m, struct sDot11fdelba_req *f, uint32_t *n) { *n = 6; return 0; }
static uint32_t dot11f_pack_delba_req(void *m, struct sDot11fdelba_req *f, uint8_t *b, uint32_t n, uint32_t *used)
{ b[0] = f->Category.category; b[1] = f->Action.action; b[2] = 0; b[3] = f->delba_param_set.tid << 4; b[4] = f->Reason.code; b[5] = 0; return 0; }
static uint32_t dot11f_unpack_delba_req(void *m, uint8_t *b, uint32_t n, struct sDot11fdelba_req *f, bool a)
{ f->Category.category = b[0]; f->Action.action = b[1]; f->delba_param_set.tid = b[3] >> 4; f->Reason.code = b[4]; return 0; }
static int qdf_list_peek_front(qdf_list_t *l, qdf_list_node_t **n) { *n = l->head; return l->head ? 0 : 1; }
static int qdf_list_remove_node(qdf_list_t *l, qdf_list_node_t *n) { l->head = n->next; l->count--; return 0; }
static void qdf_list_insert_front(qdf_list_t *l, qdf_list_node_t *n) { n->next = l->head; l->head = n; l->count++; }
#define wlan_objmgr_peer_try_get_ref(p, m) ((p)->refs++, 0)
#define wlan_objmgr_peer_release_ref(p, m) ((p)->refs--)
#define wlan_peer_get_vdev(p) (&the_vdev)
#define wlan_vdev_get_psoc(v) (&the_psoc)
#define wlan_vdev_get_pdev(v) (&the_pdev)
#define wlan_vdev_get_id(v) 0
#define wlan_objmgr_pdev_get_comp_private_obj(p, c) ((void *)&W.ctx)
#define iot_sim_mgmt_tx_update(...) 0
static int mgmt_tx_send(struct wlan_objmgr_vdev *v, qdf_nbuf_t b, uint32_t id, void *p) { W.last_desc = id; return 0; }
struct wlan_lmac_if_tx_ops { struct { __typeof__(mgmt_tx_send) *mgmt_tx_send; } mgmt_txrx_tx_ops; };
static struct wlan_lmac_if_tx_ops the_tx = { { mgmt_tx_send } };
#define wlan_psoc_get_lmac_if_txops(p) (&the_tx)
static int slot(int tid) { return tid == tidno[0] ? 0 : tid == tidno[1] ? 1 : (abort(), 0); }
/* the scheduler: the model notes here for which session the DELBA is */
static QDF_STATUS scheduler_post_msg_by_priority(int module, struct scheduler_msg *msg, bool high)
{
	struct lim_delba_req_info *r = msg->bodyptr; int p = r->peer_macaddr[5], t = slot(r->tid);
	check(high && msg->type == SIR_HAL_REQ_SEND_DELBA_REQ_IND, "another message");
	if (W.newer) { struct dp_rx_tid *x = &W.peer[p].rx_tid[r->tid]; qdf_spin_lock_bh(&x->tid_lock); W.newer = dp_rx_tid_delba_start(x, r->tid); qdf_spin_unlock_bh(&x->tid_lock); }
	if (W.lose == NO_POST) return QDF_STATUS_E_RESOURCES;
	if (W.nf == FRAMES) abort();
	check(W.m[p][t].want < 0, "a second DELBA while one is pending");
	W.f[W.nf] = (struct frame){ QUEUED, p, W.peer[p].serial, t, W.m[p][t].session, -1, r }; W.m[p][t].want = W.nf++;
	return 0;
}
@CODE@
"""

MAIN = r"""
static void fresh_peer(int p)
{
	memset(&W.peer[p], 0, sizeof(W.peer[p])); W.peer[p].vdev = &W.v; W.peer[p].mac_addr.raw[5] = p; W.peer[p].is_default_route_set = 1;
	W.peer[p].serial = ++W.serial;
	for (int t = 0; t < TIDS; t++) { int s = W.m[p][t].session; memset(&W.m[p][t], 0, sizeof(W.m[p][t])); W.m[p][t].want = -1; W.m[p][t].session = s + 1; }
}
static void frame_layer(void)
{
	memset(&W.ctx, 0, sizeof(W.ctx)); memset(W.pool, 0, sizeof(W.pool)); W.ctx.mgmt_desc_pool.pool = W.pool;
	W.ctx.mgmt_desc_pool.free_list.max_size = MGMT_DESC_POOL_MAX;
	for (int i = MGMT_DESC_POOL_MAX - 1; i >= 0; i--) { W.pool[i].desc_id = i; qdf_list_insert_front(&W.ctx.mgmt_desc_pool.free_list, &W.pool[i].entry); }
}
static void start(int pmf)
{
	memset(&W, 0, sizeof(W)); the_ol.send_delba = cds_send_delba; the_cmn.delba_tx_completion = dp_delba_tx_completion_wifi3;
	W.soc.cdp_soc.ol_ops = &the_ol; W.soc.cdp_soc.ops = &the_ops; W.pd.soc = &W.soc; W.v.pdev = &W.pd; W.pmf = pmf;
	frame_layer(); for (int p = 0; p < PEERS; p++) fresh_peer(p);
	tlen = 0;
}
/* everything the driver knows about its sessions is what the model expects */
static void compare(const char *what)
{
	for (int p = 0; p < PEERS; p++) {
		int active = 0;
		for (int t = 0; t < TIDS; t++) {
			struct dp_rx_tid *r = &W.peer[p].rx_tid[tidno[t]]; __typeof__(W.m[0][0]) *m = &W.m[p][t];
			active += m->state == DP_RX_BA_ACTIVE;
			check(r->ba_status == m->state, "%s: peer %d TID %d session %d is in state %d, not %d", what, p, tidno[t], m->session, r->ba_status, m->state);
			check(r->delba_tx_status == (m->want >= 0), "%s: peer %d TID %d DELBA pending %d, not %d", what, p, tidno[t], r->delba_tx_status, m->want >= 0);
			check(r->delba_tx_retry == m->retry, "%s: peer %d TID %d retry %d, not %d", what, p, tidno[t], r->delba_tx_retry, m->retry);
			check(!r->tid_lock, "%s: lock kept", what);
		}
		check(W.peer[p].active_ba_session_cnt == active, "%s: %d sessions counted, not %d", what, W.peer[p].active_ba_session_cnt, active);
	}
	check(!W.peer_refs, "%s: peer reference kept", what);
}
enum { ADDBA, ADDBA64, ADDBA_SETUP_FAILS, RESPONSE_OK, RESPONSE_FAILS, JUMP, FW_DELBA, PEER_DELBA, NEW_PEER, RESTART, SEND, SEND_FAILS, OK, FAILS, KINDS };
enum { IN_RECOVERY = 99 };
static const char *const kind[] = { "ADDBA", "ADDBA64", "ADDBA-setup-fails", "response-ok", "response-fails", "2k-jump", "fw-delba", "peer-delba", "new-peer",
	"restart", "send", "send-fails", "ok", "fails" };
/* the model of a completion, before the driver runs; the number of frames that must follow */
static int completed(int n, int failed)
{
	struct frame *f = &W.f[n]; __typeof__(W.m[0][0]) *m = &W.m[f->peer][f->tid];
	f->where = DONE;
	if (f->serial != W.peer[f->peer].serial || m->want != n) { stale++; replaced += m->state != DP_RX_BA_INACTIVE; return 0; }
	own++; check(f->session == m->session, "the model mixes sessions"); m->want = -1;
	if (!failed) { m->state = DP_RX_BA_INACTIVE; m->retry = 0; }
	else if (m->retry >= DP_MAX_DELBA_RETRY) m->retry = 0;
	else if (W.lose) { m->retry = 0; lost++; }                   /* the retry never becomes a frame */
	else { m->retry++; retries++; return 1; }
	return 0;
}
static void complete(int n, int failed)
{
	struct wmi_mgmt_params p = { 0 }; int sent = W.nf + completed(n, failed);

	pmfs += W.pmf;
	check(tgt_mgmt_txrx_tx_completion_handler(&the_pdev, W.f[n].desc, failed, &p) == 0, "no descriptor for the completion");
	check(W.nf == sent, "completion of #%d: %d frames, not %d", n, W.nf, sent);
}
static bool possible(int e, int p, int t, int n)
{
	__typeof__(W.m[0][0]) *m = &W.m[p][t];
	switch (e) {
	case RESPONSE_OK: case RESPONSE_FAILS: return m->response == m->session && m->state == DP_RX_BA_IN_PROGRESS;
	case JUMP: return m->state == DP_RX_BA_ACTIVE;
	case FW_DELBA: return m->state != DP_RX_BA_INACTIVE;
	case PEER_DELBA: return m->state == DP_RX_BA_ACTIVE;
	case SEND: case SEND_FAILS: return n < W.nf && W.f[n].where == QUEUED;
	case OK: case FAILS: return n < W.nf && W.f[n].where == INFLIGHT;
	}
	return true;
}
static void event(int e, int p, int t, int n, int lose)
{
	__typeof__(W.m[0][0]) *m = &W.m[p][t]; uint8_t mac[6] = { 0, 0, 0, 0, 0, p }; struct nbuf nb = { true }; struct scheduler_msg msg; int rc;
	if (tlen < (int)sizeof(trace) - 60) tlen += e >= SEND ? sprintf(trace + tlen, " %s(#%d)", kind[e], n) : sprintf(trace + tlen, " %s(%d/%d)", kind[e], p, tidno[t]);
	if (lose && tlen < (int)sizeof(trace) - 60) tlen += sprintf(trace + tlen, "[%s]", lose == NO_POST ? "no post" : lose == NO_MEMORY ? "no memory" : "limit");
	W.lose = lose; W.clk += 10; if (lose == LIMIT) W.last_sent = W.clk - 5;
	switch (e) {
	case ADDBA: case ADDBA64: case ADDBA_SETUP_FAILS: {
		int refused = m->state == DP_RX_BA_IN_PROGRESS; uint32_t id = W.peer[p].rx_tid[tidno[t]].delba_tx_id;
		W.setup_fail = e == ADDBA_SETUP_FAILS;
		if (refused) refusals++;
		else { m->want = -1; m->retry = 0; m->session++; m->state = W.setup_fail ? DP_RX_BA_INACTIVE : DP_RX_BA_IN_PROGRESS; m->response = m->session; }
		rc = dp_addba_requestprocess_wifi3(&W.soc.cdp_soc, mac, 0, 1, tidno[t], 0, e == ADDBA64 ? 64 : 256, 100);
		check(!rc == (!refused && !W.setup_fail), "ADDBA answered with %d", rc);
		check(!refused || id == W.peer[p].rx_tid[tidno[t]].delba_tx_id, "a refused ADDBA changes the pending DELBA");
		W.setup_fail = 0; break; }
	case RESPONSE_OK: case RESPONSE_FAILS: {
		int before = W.nf;
		m->state = e == RESPONSE_OK ? DP_RX_BA_ACTIVE : DP_RX_BA_INACTIVE; m->response = 0;
		dp_addba_resp_tx_completion_wifi3(&W.soc.cdp_soc, mac, 0, tidno[t], e == RESPONSE_FAILS);
		for (; before < W.nf; before++) W.m[p][W.f[before].tid].retry++;            /* the 64/256 change ended others */
		break; }
	case JUMP: rc = W.nf + (m->want < 0 && !lose); if (m->want < 0) { if (lose) lost++; else m->retry++; }
		dp_2k_jump_handle(&W.soc, &nb, NULL, p, tidno[t]); check(W.nf == rc, "2K jump: %d frames, not %d", W.nf, rc); break;
	case FW_DELBA: if (lose && m->want < 0) lost++; dp_rx_delba_ind_handler(&W.soc, p, tidno[t], 63); W.peer[p].rx_tid[tidno[t]].rx_ba_win_size_override = 0; break;
	case PEER_DELBA: m->state = DP_RX_BA_INACTIVE; dp_delba_process_wifi3(&W.soc.cdp_soc, mac, 0, tidno[t], 1); break;
	case NEW_PEER: fresh_peer(p); break;
	case RESTART:                                    /* recovery completes all frames as not sent and none is repeated, drops the queue, new peers */
		restarts++; recovering = 1; W.lose = IN_RECOVERY;
		for (int i = 0; i < W.nf; i++) if (W.f[i].where == INFLIGHT && (n & 1)) complete(i, 1);
		for (int q = 0; q < PEERS; q++) fresh_peer(q);
		for (int i = 0; i < W.nf; i++) {
			if (W.f[i].where == INFLIGHT) complete(i, 1);
			if (W.f[i].where == QUEUED) { qdf_mem_free(W.f[i].req); W.f[i].where = DONE; }
		}
		frame_layer(); recovering = 0; break;
	case SEND: W.f[n].where = INFLIGHT; msg.bodyptr = W.f[n].req; lim_req_send_delba_ind_process(&the_mac, &msg); W.f[n].desc = W.last_desc; break;
	case SEND_FAILS: W.refuse_tx = 1; msg.bodyptr = W.f[n].req; rc = W.nf + completed(n, 1); lim_req_send_delba_ind_process(&the_mac, &msg);
		W.refuse_tx = 0; check(W.nf == rc, "failed send of #%d: %d frames, not %d", n, W.nf, rc); break;
	case OK: complete(n, 0); break;
	case FAILS: complete(n, 1); break;
	}
	compare(kind[e]); W.lose = 0;
}
static long orders;
/* one TID: at most three ADDBA, one new peer, one restart and five frames in one order */
static void every_order(int depth, int addba, int fresh, int restart, int losses)
{
	static const int first[] = { ADDBA, RESPONSE_OK, JUMP, FW_DELBA, PEER_DELBA, NEW_PEER, RESTART };
	struct world *save; int len = tlen;
	if (!depth || bad) { orders++; return; }
	save = malloc(sizeof(W)); memcpy(save, &W, sizeof(W));
	for (unsigned i = 0; i < sizeof(first) / sizeof(first[0]); i++) {
		int e = first[i];
		if ((e == ADDBA && !addba) || (e == NEW_PEER && !fresh) || (e == RESTART && !restart) || !possible(e, 0, 0, 0)) continue;
		if ((e == JUMP || e == FW_DELBA) && (W.nf > 3 || W.m[0][0].want >= 0)) continue;
		for (int l = 0; l < (losses && (e == JUMP || e == FW_DELBA) ? e == JUMP ? LOSSES : LIMIT : 1); l++) {
			event(e, 0, 0, 0, l); every_order(depth - 1, addba - (e == ADDBA), fresh - (e == NEW_PEER), restart - (e == RESTART), losses - !!l);
			memcpy(&W, save, sizeof(W)); tlen = len;
		}
	}
	for (int n = 0; n < W.nf; n++) for (int e = SEND; e <= FAILS; e++) {
		if (!possible(e, 0, 0, n) || ((e == FAILS || e == SEND_FAILS) && W.nf > 4)) continue;
		for (int l = 0; l < (losses && (e == FAILS || e == SEND_FAILS) ? LIMIT : 1); l++) {
			event(e, 0, 0, n, l); every_order(depth - 1, addba, fresh, restart, losses - !!l);
			memcpy(&W, save, sizeof(W)); tlen = len;
		}
	}
	free(save);
}
static unsigned seed; static unsigned rnd(unsigned n) { seed = seed * 1103515245u + 12345; return (seed >> 16) % n; }
static void any_order(unsigned s)
{
	seed = s; start(s & 1);
	for (int i = 0; i < 60 && W.nf < FRAMES - 3 && !bad; i++) {
		int e = rnd(KINDS), n = W.nf ? rnd(W.nf) : 0, p = rnd(PEERS), t = rnd(TIDS), busy = 0;
		if ((e == NEW_PEER || e == RESTART) && rnd(4)) continue;
		for (int k = 0; k < W.nf; k++) busy += W.f[k].where == INFLIGHT;
		if (possible(e, p, t, n) && !(e == SEND && busy >= MGMT_DESC_POOL_MAX)) event(e, p, t, n, rnd(3) ? 0 : e == JUMP ? rnd(LOSSES) : e == RESTART ? 0 : rnd(LIMIT));
	}
}
/* an AP with the limit and a 2K jump every 100 ms: one DELBA a second, a dropped one does not move the next one */
static void limit(void)
{
	unsigned long last = 0; int sent = 0;
	start(0); W.clk = 5000; event(ADDBA, 0, 0, 0, 0); event(RESPONSE_OK, 0, 0, 0, 0);
	for (int i = 0; i < 100 && !bad; i++) {
		struct nbuf nb = { true }; int n = W.nf; W.clk += 100; W.lose = LIMIT; dp_2k_jump_handle(&W.soc, &nb, NULL, 0, tidno[0]);
		if (W.nf == n) { check(sent && W.clk - last < CDP_DELBA_INTERVAL_MS, "no DELBA %lu ms after the last one", W.clk - last); lost++; continue; }
		check(!sent || W.clk - last >= CDP_DELBA_INTERVAL_MS, "a DELBA %lu ms after the last one", W.clk - last); last = W.clk; sent++; W.lose = 0; W.m[0][0].retry = 1;
		event(SEND, 0, 0, n, 0); event(OK, 0, 0, n, 0); event(ADDBA, 0, 0, 0, 0); event(RESPONSE_OK, 0, 0, 0, 0); W.nf = 0;
	}
	check(sent >= 8, "only %d DELBA in ten seconds", sent);
}
/* another context starts a new DELBA before the old one is refused */
static void newer(void)
{
	struct nbuf nb = { true }; struct dp_rx_tid *r = &W.peer[0].rx_tid[tidno[0]];
	start(0); event(ADDBA, 0, 0, 0, 0); event(RESPONSE_OK, 0, 0, 0, 0); W.lose = NO_POST; W.newer = 1; dp_2k_jump_handle(&W.soc, &nb, NULL, 0, tidno[0]);
	check(W.newer > 1 && r->delba_tx_status && r->delba_tx_id == W.newer, "a refused DELBA forgets a newer one"); W.newer = 0;
}
int main(int argc, char **argv)
{
	int depth = atoi(argv[1]); unsigned runs = atoi(argv[2]);
	for (int pmf = 0; pmf < 2; pmf++) { start(pmf); every_order(depth, 3, 1, 1, 0); start(pmf); every_order(depth - 1, 2, 0, 0, 2); }
	limit(); newer();
	for (unsigned s = 1; s <= runs && !bad; s++) any_order(s);
#ifdef DP_DELBA_ID_VALID
	for (int k = -40; k < 40; k++) {                                     /* the number runs over: no id is 0, the TID stays */
		struct dp_rx_tid r = { 0 }; dp_delba_seq = (int)((1u << 27) + k);
		for (int t = 0; t < DP_MAX_TIDS; t++) { uint32_t id = dp_rx_tid_delba_start(&r, t); check(id && (id & DP_DELBA_ID_TID_MASK) == (unsigned)t && id == r.delba_tx_id && r.delba_tx_status, "id 0x%x of TID %d", id, t); }
	}
#endif
	printf("SUMMARY checks=%ld orders=%ld own completions=%ld stale=%ld of them with a newer session=%ld refused ADDBA=%ld retries=%ld with PMF=%ld restarts=%ld lost before the frame=%ld failures=%ld\n",
	       cases, orders, own, stale, replaced, refusals, retries, pmfs, restarts, lost, bad);
	return !!bad;
}
"""
clear = "\trx_tid->delba_tx_status = 0;\n\trx_tid->delba_tx_retry = 0;\n"
refused = "\tif (rx_tid->ba_status == DP_RX_BA_IN_PROGRESS) {\n\t\tqdf_spin_unlock_bh(&rx_tid->tid_lock);\n\t\tstatus = QDF_STATUS_E_FAILURE;\n\t\tgoto fail;\n\t}\n\n"
mistakes = {
    "a dropped DELBA is told as sent": ("\t\treturn -EBUSY;\n", "\t\treturn 0;\n"),
    "a DELBA without memory is told as sent": ("\treq = qdf_mem_malloc(sizeof(*req));\n\tif (!req)\n\t\treturn -ENOMEM;\n\treq->vdev_id = vdev_id;", "\treq = qdf_mem_malloc(sizeof(*req));\n\tif (!req)\n\t\treturn 0;\n\treq->vdev_id = vdev_id;"),
    "a DELBA that is not posted is told as sent": ("\t\t\t\t\t(void *)req, 0)))\n\t\treturn -ENOMEM;\n", "\t\t\t\t\t(void *)req, 0)))\n\t\treturn 0;\n"),
    "a failed post is no error": ("\t\t\tqdf_mem_free(body_ptr);\n\t}\n\n\treturn status;\n", "\t\t\tqdf_mem_free(body_ptr);\n\t}\n\n\treturn 0;\n"),
    "a drop moves the limit": ("\t} else {\n\t\twlan_mlme_set_last_delba_sent_time(vdev, ts);\n\t}\n", "\t}\n\twlan_mlme_set_last_delba_sent_time(vdev, ts);\n"),
    "the 2K jump forgets the refusal": ("\t\t\tif (soc->cdp_soc.ol_ops->send_delba(\n", "\t\t\tif (0 & soc->cdp_soc.ol_ops->send_delba(\n"),
    "the firmware request forgets the refusal": ("\t\t\tif (soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t    soc->", "\t\t\tif (soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t    0 & soc->"),
    "the retry forgets the refusal": ("\n\t\t\tif (peer->vdev->pdev->soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t    peer->", "\n\t\t\tif (peer->vdev->pdev->soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t    0 & peer->"),
    "the 64/256 change forgets the refusal": ("\n\t\t\t\t\tif (peer->vdev->pdev->soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t\t\t    peer->", "\n\t\t\t\t\tif (peer->vdev->pdev->soc->cdp_soc.ol_ops->send_delba &&\n\t\t\t\t\t    0 & peer->"),
    "a refusal ends any DELBA": ("rx_tid->delba_tx_status && rx_tid->delba_tx_id == delba_id", "rx_tid->delba_tx_status"),
    "a refusal keeps the retries": ("\t\trx_tid->delba_tx_retry = 0;\n\t\trx_tid->delba_tx_fail_cnt++;\n", "\t\trx_tid->delba_tx_fail_cnt++;\n"),
    "the id is not compared": (" || rx_tid->delba_tx_id != delba_id", ""),
    "a retry is sent with the id of the first frame": ("\t\t\tdelba_id = dp_rx_tid_delba_start(rx_tid, tid);\n\t\t\tqdf_spin", "\t\t\tdp_rx_tid_delba_start(rx_tid, tid);\n\t\t\tqdf_spin"),
    "a new peer counts from the start": ("uint32_t seq = qdf_atomic_inc_return(&dp_delba_seq);", "uint32_t seq = ((rx_tid->delba_tx_id & ~DP_DELBA_ID_VALID) >> DP_DELBA_ID_TID_BITS) + 1;"),
    "the id does not name the TID": ("(seq << DP_DELBA_ID_TID_BITS) | tid;", "(seq << DP_DELBA_ID_TID_BITS);"),
    "the id can be 0": ("rx_tid->delba_tx_id = DP_DELBA_ID_VALID |", "rx_tid->delba_tx_id ="),
    "a refused ADDBA forgets the DELBA": (refused, refused.replace("\t\tqdf_spin", clear + "\t\tqdf_spin", 1)),
    "a new session keeps the DELBA of the old one": (clear + "\n\tif (rx_tid->rx_ba_win", "\tif (rx_tid->rx_ba_win"),
    "a new session keeps the retries of the old one": ("\trx_tid->delba_tx_retry = 0;\n\n\tif (rx_tid->rx_ba_win", "\n\tif (rx_tid->rx_ba_win"),
    "the frame gets the mac context": ("ota_comp_ctx ? ota_comp_ctx :", ""),
    "lim sends the frame without the id": ("(void *)(uintptr_t)delba_id);", "NULL);"),
    "a failed send reports no id": ("req->vdev_id, req->delba_id,", "req->vdev_id, 0,"),
    "wma loses the id": ("\treq->delba_id = delba_id;\n", ""),
    "the 2K jump sends an old id": ("CDP_DELBA_2K_JUMP, delba_id))", "CDP_DELBA_2K_JUMP, delba_id - 32))"),
    "the firmware request has no new id": ("\t\t\tdelba_id = dp_rx_tid_delba_start(rx_tid, tid);\n\n", "\t\t\trx_tid->delba_tx_status = 1; delba_id = rx_tid->delba_tx_id;\n\n"),
    "the 64/256 change sends an old id": ("\t\t\t\t\t\t\tdelba_id))", "\t\t\t\t\t\t\tdelba_id - 32))"),
    "the lock is kept for a stale completion": ("\t\t\trx_tid->delba_tx_success_cnt++;\n\t\tqdf_spin_unlock_bh(&rx_tid->tid_lock);\n", "\t\t\trx_tid->delba_tx_success_cnt++;\n"),
}


def run(code, depth, runs):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(PRE.replace("@PROTO@", proto).replace("@CODE@", code) + MAIN)
        subprocess.run(["gcc", "-std=gnu11", "-O2", "-fsanitize=undefined", "-fno-sanitize=shift", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t", str(depth), str(runs)], capture_output=True, text=True, timeout=900)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, (p.returncode, p.stdout, p.stderr)
    return p.returncode, p.stdout


rc, out = run(CODE, 10, 100000)
print(out, end="")
if rc:
    sys.exit("a DELBA completion changes a session it was not sent for, or a DELBA is forgotten")
n = {k: int(v) for k, v in re.findall(r"([\w ]+)=(\d+)", out)}
assert min(v for k, v in n.items() if k.strip() != "failures") > 1000, "too few events of one kind: " + out
if ONLY != "red":
    for name, (old, new) in mistakes.items():
        assert CODE.count(old) == 1, (name, CODE.count(old))
        rc, out = run(CODE.replace(old, new), 8, 20000)
        print(f"{'found' if rc else 'MISSED'}: {name}")
        if not rc:
            sys.exit(1)
print("ok")
