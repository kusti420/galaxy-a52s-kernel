"""test-fils-refused-connection.py ROOT: a FILS group key over 48 bytes ends in one clean failed connection for each
access point, then the connection manager stops. Red without qcacld-0046.
ROOT holds qcacld-3.0 and qca-wifi-host-cmn of the 6.12 driver (5.4 has another connection manager).
Real code: the check of the association response, the failure branch and assocReject of the response handler, the reason
for the connection manager and its choice of the next candidate. Stand-ins: the message queue between them, the peer."""
import re, sys
from pathlib import Path
from lenhost import *
R = Path(sys.argv[1]); P = R/'qcacld-3.0/core/mac/src/pe'; C = R/'qca-wifi-host-cmn/umac'; M = C/'mlme/connection_mgr/core'
hdr = (P/'include/lim_fils_defs.h').read_text(); glob = (C/'cmn_services/crypto/inc/wlan_crypto_global_def.h').read_text()
defs = '\n'.join(re.findall(r'(?m)^#define (?:KDE_|GTK_|IGTK_|IPN_|DATA_TYPE_|MAX_IGTK_|MAX_GTK_)\w*\s+\S.*$', hdr) + re.findall(r'(?m)^#define WLAN_CRYPTO_(?:KEY|MIC)BUF_SIZE\s.*$', glob)
                 + re.findall(r'(?m)^#define CM_MAX_(?:CONNECT_ATTEMPTS|CANDIDATE_RETRIES) .*$', (M/'src/wlan_cm_main.h').read_text()))
asr = (P/'lim/lim_process_assoc_rsp_frame.c').read_text()
branch = cut(asr, '\tif (!lim_verify_fils_params_assoc_rsp(', '\n\tif (assoc_rsp->QosMapSet.present)')
reject = cut(asr, 'assocReject:\n', '\n}\n')
why = fn(P/'lim/lim_send_sme_rsp_messages.c', 'lim_cm_get_fail_reason_from_result_code')
codes = sorted(set(re.findall(r'\beSIR_SME_\w+', why + branch + reject)))
cm = [fn(M/'src/wlan_cm_connect.c', n) for n in ('cm_is_time_allowed_for_connect_attempt', 'cm_get_valid_candidate', 'cm_try_next_candidate')]
src = (M/'src/wlan_cm_connect.c').read_text()
same = cut(src, 'static bool cm_is_retry_with_same_candidate(', '\n}\n') + '\n}\n'
active = re.search(r'(?m)^#define CM_CONNECT_MAX_ACTIVE_TIME .*$', src)[0]
run(defs + '\n' + active + '\nenum { eSIR_SME_SUCCESS, ' + ', '.join(c for c in codes if c != 'eSIR_SME_SUCCESS') + ' };\ntypedef int tSirResultCodes;\n' + r'''
#define QDF_STATUS_E_NOSUPPORT 99
/* everything the driver allocates here must be gone at the end */
static int live;
#define qdf_mem_malloc(n) (live++, calloc(1, n))
#define qdf_mem_free(p) do { void *old = (p); if (old) live--; free(old); } while (0)
#define pe_err NOLOG
#define pe_debug NOLOG
#define mlme_err NOLOG
#define mlme_info NOLOG
#define mlme_debug NOLOG
#define MTRACE(x)
#define lim_fils_data_dump(...)
#define DOT11F_IE_FILS_SESSION_MAX_LEN 8
enum { STATUS_SUCCESS, STATUS_UNSPECIFIED_FAILURE, STATUS_INVALID_PMKID = 53, REASON_UNSPEC_FAILURE = 1 };
enum { LIM_ASSOC, LIM_REASSOC, LIM_MLM_ASSOC_CNF, LIM_MLM_REASSOC_CNF, eLIM_MLM_IDLE_STATE, eLIM_MLM_WT_ASSOC_RSP_STATE, eLIM_MLM_WT_FT_REASSOC_RSP_STATE };
enum wlan_cm_connect_fail_reason { CM_NONE, CM_JOIN_TIMEOUT, CM_AUTH_TIMEOUT, CM_ASSOC_TIMEOUT, CM_AUTH_FAILED, CM_ASSOC_FAILED, CM_JOIN_FAILED };
enum { WLAN_CRYPTO_KEY_MGMT_SAE = 8, WLAN_CRYPTO_KEY_MGMT_FT_SAE = 9, WLAN_CRYPTO_KEY_MGMT_FILS_SHA256 = 14, WLAN_CRYPTO_PARAM_KEY_MGMT };
enum { WLAN_CM_SM_EV_CONNECT_FAILURE };
struct mac_context { int x; };
struct pe_fils_session { bool is_fils_connection; uint8_t fils_session[8], key_auth_len, ap_key_auth_data[32], ap_key_auth_len, gtk_len, gtk[MAX_GTK_LEN], igtk_len, igtk[MAX_IGTK_LEN], ipn[IPN_LEN]; };
struct pe_session { struct pe_fils_session *fils_info; int limMlmState, peSessionId; void *pLimMlmJoinReq, *limAssocResponseData; };
typedef struct { uint8_t present, session[8]; } tDot11fIEfils_session;
typedef struct { uint8_t present, num_key_auth, key_auth[255]; } tDot11fIEfils_key_confirmation;
typedef struct { tDot11fIEfils_session fils_session; tDot11fIEfils_key_confirmation fils_key_auth; struct { uint8_t present, num_kde_list, kde_list[255]; } fils_kde;
    uint8_t dst_mac, src_mac, *hlp_data; int hlp_data_len; struct { void *gtk, *igtk; } sha384_ft_subelem; } *tpSirAssocRsp;
typedef struct { tSirResultCodes resultCode; uint16_t protStatusCode; uint8_t sessionId; } tLimMlmAssocCnf;
#define lim_is_fils_connection(s) ((s)->fils_info->is_fils_connection)
#define lim_update_fils_hlp_data(...) ((void)0)
#define lim_check_if_vendor_oui_match(m, oui, n, ie, len) ((ie)[0] == 0xdd && !memcmp((ie) + 2, oui, n))
static int disassoc, posted; static tLimMlmAssocCnf cnf;
static void lim_send_disassoc_mgmt_frame(struct mac_context *m, int reason, uint8_t *peer, struct pe_session *s, bool wait) { CHECK(s->limMlmState == eLIM_MLM_WT_ASSOC_RSP_STATE); disassoc++; }
static void lim_post_sme_message(struct mac_context *m, int type, uint32_t *msg) { CHECK(type == LIM_MLM_ASSOC_CNF); posted++; memcpy(&cnf, msg, sizeof(cnf)); }
static void lim_restore_pre_reassoc_state(struct mac_context *m, int a, int b, struct pe_session *s) { CHECK(0); }
''' + fn(P/'lim/lim_process_fils.c', 'lim_parse_kde_elements', 'lim_verify_fils_params_assoc_rsp') + r'''
/* the response handler from the FILS check on; the good path is the stand-in in the middle */
static void handler(struct mac_context *mac_ctx, struct pe_session *session_entry, tpSirAssocRsp assoc_rsp, int subtype) {
    struct { uint8_t sa[6]; } h = {{2}}, *hdr = &h; void *beacon = qdf_mem_malloc(8); tLimMlmAssocCnf assoc_cnf = { .sessionId = 1 };
''' + branch + r'''
    assoc_cnf.resultCode = eSIR_SME_SUCCESS; qdf_mem_free(session_entry->pLimMlmJoinReq); session_entry->pLimMlmJoinReq = NULL;
    lim_post_sme_message(mac_ctx, LIM_MLM_ASSOC_CNF, (uint32_t *)&assoc_cnf);
    qdf_mem_free(beacon); qdf_mem_free(assoc_rsp); return;
''' + reject + '\n}\n' + why + r'''
/* ---- connection manager */
typedef int qdf_freq_t; typedef unsigned long qdf_time_t; typedef uint32_t wlan_cm_id;
typedef struct node { struct node *next; } qdf_list_node_t; typedef struct { qdf_list_node_t *front; int size; } qdf_list_t;
struct qdf_mac_addr { uint8_t bytes[6]; };
struct scan_cache_entry { struct { uint32_t key_mgmt; } neg_sec_info; struct { int chan_freq; } channel; struct qdf_mac_addr bssid; int key, tried; };
struct scan_cache_node { qdf_list_node_t node; struct scan_cache_entry *entry; };
struct wlan_objmgr_vdev { int id; }; struct wlan_objmgr_psoc { int id; };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; uint8_t max_connect_attempts; };
struct cm_connect_req { wlan_cm_id cm_id; qdf_list_t *candidate_list; struct scan_cache_node *cur_candidate; uint8_t cur_candidate_retries, connect_attempts; qdf_time_t connect_active_time; };
struct cm_req { wlan_cm_id cm_id; struct cm_connect_req connect_req; };
struct wlan_cm_connect_resp { int vdev_id; wlan_cm_id cm_id; struct qdf_mac_addr bssid; enum wlan_cm_connect_fail_reason reason; int status_code; };
static struct cm_req req; static struct wlan_objmgr_psoc soc; static qdf_time_t now; static int failure_events, told, selected;
#define wlan_vdev_get_id(v) ((v)->id)
#define wlan_vdev_get_pdev(v) (v)
#define wlan_pdev_get_psoc(p) (&soc)
#define wlan_vdev_get_psoc(v) (&soc)
#define qdf_list_size(l) ((l)->size)
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define qdf_list_peek_next(l, n, out) (*(out) = (n)->next)
#define qdf_list_peek_front(l, out) (*(out) = (l)->front)
#define qdf_mc_timer_get_system_time() now
#define policy_mgr_will_freq_lead_to_mcc(p, f) false
#define wlan_mlme_get_sae_assoc_retry_count(p, c) (*(c) = 1)
#define mlme_get_reconn_after_assoc_timeout_flag(p, v) true
#define cm_if_mgr_validate_candidate(c, e) QDF_STATUS_SUCCESS
#define cm_is_any_other_vdev_connecting_disconnecting(c, r) false
#define util_scan_entry_single_pmk(p, e) false
#define QDF_HAS_PARAM(v, b) ((v) & (1 << (b)))
#define wlan_crypto_get_param(v, p) (1 << WLAN_CRYPTO_KEY_MGMT_FILS_SHA256)
#define cm_delete_pmksa_for_single_pmk_bssid(c, b) ((void)0)
#define cm_get_req_by_cm_id(c, id) ((id) == req.cm_id ? &req : NULL)
#define mlme_cm_osif_failed_candidate_ind(v, r) (told++)
#define cm_update_ser_timer_for_new_candidate(c, id) ((void)0)
#define cm_send_bss_select_ind(c, r) (selected++, QDF_STATUS_SUCCESS)
#define cm_update_vdev_mlme_macaddr(c, r) ((void)0)
#define cm_create_bss_peer(c, r) ((void)0)
#define cm_sm_deliver_event_sync(c, ev, n, r) (failure_events++, QDF_STATUS_SUCCESS)
''' + same + '\n' + '\n'.join([active] + cm) + r'''
/* associate with the current candidate: a response with a good session and key confirmation and its group key */
static int associate(struct scan_cache_entry *ap, struct pe_fils_session *f) {
    struct mac_context m; struct pe_session s = { f, eLIM_MLM_WT_ASSOC_RSP_STATE, 1, qdf_mem_malloc(40) }; tpSirAssocRsp a = qdf_mem_malloc(sizeof(*a));
    uint8_t *k = a->fils_kde.kde_list; int body = 4 + GTK_OFFSET + ap->key;
    memset(f, 0, sizeof(*f)); f->is_fils_connection = true; f->key_auth_len = f->ap_key_auth_len = 32; memset(f->fils_session, 7, 8); memset(f->ap_key_auth_data, 9, 32);
    a->fils_session.present = 1; memset(a->fils_session.session, 7, 8); a->fils_key_auth.num_key_auth = 32; memset(a->fils_key_auth.key_auth, 9, 32);
    k[0] = 0xdd; k[1] = body; k[2] = 0; k[3] = 0x0f; k[4] = 0xac; k[5] = DATA_TYPE_GTK; memset(k + 6 + GTK_OFFSET, 0x5a, ap->key); a->fils_kde.num_kde_list = 2 + body;
    int before = posted; handler(&m, &s, a, LIM_ASSOC); CHECK(posted == before + 1); CHECK(!s.pLimMlmJoinReq); ap->tried++; now += 200;
    if (cnf.resultCode == eSIR_SME_SUCCESS) return 1;
    CHECK(s.limMlmState == eLIM_MLM_IDLE_STATE); CHECK(cnf.protStatusCode == STATUS_UNSPECIFIED_FAILURE); return 0; }
/* n access points with the group key lengths of key[]; returns the one that is connected, or 0 */
static int attempts;
static int connect_to(int n, const int *key) {
    struct scan_cache_node *c = calloc(n, sizeof(*c)); struct scan_cache_entry *e = calloc(n, sizeof(*e)); qdf_list_t list = { &c[0].node, n };
    struct wlan_objmgr_vdev v = {0}; struct cnx_mgr m = { &v, CM_MAX_CONNECT_ATTEMPTS }; struct pe_fils_session *f = calloc(1, sizeof(*f)); int up = 0, steps = 0;
    for (int i = 0; i < n; i++) { c[i].entry = e + i; c[i].node.next = i + 1 < n ? &c[i+1].node : NULL; e[i].key = key[i]; e[i].neg_sec_info.key_mgmt = 1 << WLAN_CRYPTO_KEY_MGMT_FILS_SHA256; }
    req = (struct cm_req){ .cm_id = 5, .connect_req = { .cm_id = 5, .candidate_list = &list, .connect_active_time = now } };
    CHECK(!cm_get_valid_candidate(&m, &req, NULL, NULL));
    while (!failure_events && !up) { struct scan_cache_node *cur = req.connect_req.cur_candidate; CHECK(cur && ++steps < 20);
        if (associate(cur->entry, f)) { up = 1 + (int)(cur - c); break; }
        struct wlan_cm_connect_resp r = { 0, 5, .reason = lim_cm_get_fail_reason_from_result_code(cnf.resultCode), .status_code = cnf.protStatusCode };
        CHECK(r.reason == CM_ASSOC_FAILED); cm_try_next_candidate(&m, &r); }
    attempts = steps; for (int i = 0; i < n; i++) CHECK(e[i].tried <= 1);
    /* connected means that the group key fits its slot */
    if (up) CHECK(f->gtk_len == key[up-1] && f->gtk_len <= WLAN_CRYPTO_KEYBUF_SIZE + WLAN_CRYPTO_MICBUF_SIZE); else CHECK(!f->gtk_len);
    free(c); free(e); free(f); return up; }
static void clean(int fails, int ended) { CHECK(disassoc == fails); CHECK(failure_events == ended); CHECK(posted == attempts); CHECK(!live); }
#define L(...) (const int[]){__VA_ARGS__}
int main(void) {
    T("valid: group key of 16 bytes connects at once", CHECK(connect_to(1, L(16)) == 1); clean(0, 0););
    T("valid: group key of 48 bytes connects at once", CHECK(connect_to(1, L(48)) == 1); clean(0, 0););
    T("one access point, 49 bytes: one attempt, one goodbye, one failure", CHECK(!connect_to(1, L(49))); CHECK(attempts == 1); clean(1, 1););
    T("one access point, 200 bytes: one attempt, one goodbye, one failure", CHECK(!connect_to(1, L(200))); CHECK(attempts == 1); clean(1, 1););
    T("the next access point with a good key is used", CHECK(connect_to(3, L(64, 32, 16)) == 2); CHECK(attempts == 2); clean(1, 0););
    T("three bad access points: each tried once, then the end", CHECK(!connect_to(3, L(49, 64, 200))); CHECK(attempts == 3); clean(3, 1););
    T("eight bad access points: the end after five attempts", CHECK(!connect_to(8, L(49, 50, 51, 52, 53, 54, 55, 56))); CHECK(attempts == 5); clean(5, 1););
    return !!bad; }
''')
