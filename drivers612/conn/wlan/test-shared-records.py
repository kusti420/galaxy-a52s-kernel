#!/usr/bin/env python3
"""A record which two threads can reach stays valid for the one which reads it.

Runs the real functions of the source with address sanitizer. The other thread is played at every place where it could run:
at each lock, unlock and comparison outside of the lock, one place per run.
- the PMKSA table of a vdev: readers and writers against flush and replace,
- the pending OWE indication: PE releases its association request first, and every allocation fails once,
- the oldest cached station, which another path removes while a new one replaces it.
Then the same with planted mistakes, each of them has to be found.
Usage: test-shared-records.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

S = Path(sys.argv[1])
functions = {}


def fn(path, *names, optional=False):
    text = (S / path).read_text(errors="replace")
    for name in names:
        m = re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\s*\{\n.*?^\}\n", text, re.M | re.S)
        assert m or optional, name
        functions[name] = m.group() if m else ""


API = "qca-wifi-host-cmn/umac/cmn_services/crypto/src/wlan_crypto_global_api.c"
OBJ = "qca-wifi-host-cmn/umac/cmn_services/crypto/src/wlan_crypto_obj_mgr.c"
CM = "qcacld-3.0/components/umac/mlme/connection_mgr/core/src/wlan_cm_roam_offload.c"
CSR = "qcacld-3.0/core/sme/src/csr/csr_api_roam.c"
SAP = "qcacld-3.0/core/sap/src/"
HDD = "qcacld-3.0/core/hdd/src/"
fn(API, "wlan_crypto_pmksa_evict_slot", "wlan_crypto_is_same_pmk", "wlan_crypto_set_pmk_bssid", "wlan_crypto_is_pmksa_replaced", optional=True)
fn(API, "wlan_crypto_del_pmksa", "wlan_crypto_set_pmksa", "wlan_crypto_pmksa_flush")
fn(API, "wlan_crypto_find_pmksa", "wlan_crypto_find_peer_pmksa", optional=True)
fn(API, "wlan_crypto_get_peer_pmksa", "wlan_crypto_get_pmksa", "wlan_crypto_get_fils_pmksa")
fn(API, "wlan_crypto_copy_peer_pmksa", "wlan_crypto_copy_pmksa", optional=True)
fn(API, "wlan_crypto_set_del_pmksa", "wlan_crypto_update_pmk_cache_ft", "wlan_crypto_build_rsnie",
   "wlan_crypto_selective_clear_sae_single_pmk_entries", "wlan_crypto_set_sae_single_pmk_bss_cap", "wlan_crypto_set_sae_single_pmk_info")
fn(OBJ, "wlan_crypto_vdev_obj_create_handler", "wlan_crypto_vdev_obj_destroy_handler")
fn(CM, "cm_lookup_pmkid_using_bssid", "cm_store_sae_single_pmk_to_global_cache")
fn("qcacld-3.0/core/sme/src/common/sme_api.c", "sme_clear_sae_single_pmk_info")
fn("qcacld-3.0/core/mac/src/pe/lim/lim_process_sme_req_messages.c", "lim_fill_rsn_ie")
fn(HDD + "wlan_hdd_cfg80211.c", "wlan_hdd_set_pmksa_cache", "wlan_hdd_del_pmksa_cache", "wlan_hdd_flush_pmksa_cache")
fn(CSR, "csr_send_assoc_ind_to_upper_layer_cnf_msg", "csr_roam_chk_lnk_assoc_ind", "csr_update_owe_info")
fn(SAP + "sap_fsm.c", "sap_save_owe_pending_assoc_ind")
case = re.search(r"\n(\tcase eSAP_STA_ASSOC_IND:\n.*?)\tcase eSAP_START_BSS_EVENT:", (S / SAP / "sap_fsm.c").read_text(errors="replace"), re.S)
assert case
functions["indicate"] = '''static QDF_STATUS indicate(struct sap_context *sap_ctx, struct csr_roam_info *csr_roaminfo)
{
	struct sap_event *sap_ap_event = qdf_mem_malloc(sizeof(*sap_ap_event));
	struct sap_assoc_ind *assoc_ind;

	if (!sap_ap_event)
		return QDF_STATUS_E_NOMEM;
	switch (eSAP_STA_ASSOC_IND) {
''' + case.group(1) + "\t}\n\tqdf_mem_free(sap_ap_event);\n\treturn QDF_STATUS_SUCCESS;\n}\n"
fn(SAP + "sap_module.c", "wlansap_owe_cleanup", "wlansap_update_owe_info")
header = (S / HDD / "wlan_hdd_sta_info.h").read_text(errors="replace")
macros = "\n".join(re.findall(r"^#define (?:__hdd_is_station_valid|__hdd_take_ref_and_fetch_\w+_safe|hdd_for_each_sta_ref_safe)\((?:.*\\\n)*.*\n", header, re.M))
assert macros.count("#define") == 4
fn(HDD + "wlan_hdd_sta_info.c", "hdd_take_sta_info_ref", "hdd_put_sta_info_ref", "hdd_sta_info_attach", "hdd_sta_info_detach",
   "hdd_get_sta_info_by_mac", "hdd_get_front_sta_info_no_lock", "hdd_get_next_sta_info_no_lock", "hdd_clear_cached_sta_info")
fn(HDD + "wlan_hdd_hostapd.c", "hdd_fill_station_info")

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
typedef int QDF_STATUS;
typedef uint8_t u8;
typedef uint64_t qdf_time_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAILURE, QDF_STATUS_E_INVAL, QDF_STATUS_E_NOSUPPORT, QDF_STATUS_E_EXISTS,
	QDF_STATUS_E_NOENT, QDF_STATUS_E_FAULT };
#define QDF_IS_STATUS_SUCCESS(s) ((s) == QDF_STATUS_SUCCESS)
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define NONE(...) do { } while (0)
#define crypto_err NONE
#define crypto_debug NONE
#define mlme_err NONE
#define mlme_debug NONE
#define pe_err NONE
#define pe_debug NONE
#define sme_err NONE
#define sme_debug NONE
#define sap_err NONE
#define sap_debug NONE
#define hdd_err NONE
#define hdd_debug NONE
#define hdd_info NONE
#define hdd_nofl_debug NONE
static int controls, failures;
static void check(bool ok, const char *what) { controls++; if (!ok) { if (failures++ < 12) printf("FAIL %s\n", what); } }

/* the other thread runs once, at place number "at", unless the lock of the record is held */
typedef struct { bool made, held; } qdf_spinlock_t;
static void (*other_thread)(void);
static qdf_spinlock_t *guard;
static int at, place, locks;
static void other(void)
{
	void (*f)(void) = other_thread;

	if (!f || (guard && guard->held) || place++ != at) return;
	other_thread = NULL; f();
}
static void qdf_spinlock_create(qdf_spinlock_t *l) { l->made = true; l->held = false; locks++; }
static void qdf_spinlock_destroy(qdf_spinlock_t *l) { check(l->made && !l->held, "a lock is destroyed once and free"); l->made = false; locks--; }
static void qdf_spin_lock_bh(qdf_spinlock_t *l)
{
	other(); check(l->made, "a lock is created before use");
	if (l->held) { printf("FAIL a lock is taken twice\n"); exit(1); }
	l->held = true;
}
static void qdf_spin_unlock_bh(qdf_spinlock_t *l) { check(l->held, "only a held lock is given back"); l->held = false; other(); }

static int live, fail_at = -1;
static void *qdf_mem_malloc(size_t n) { if (!fail_at--) return NULL; live++; return calloc(1, n); }
static void qdf_mem_free(void *p) { if (p) { live--; free(p); } }
static void qdf_mem_copy(void *to, const void *from, size_t n) { other(); memcpy(to, from, n); }
/* byte by byte: the sanitizer sees every read */
static int differ(const volatile uint8_t *a, const volatile uint8_t *b, size_t n) { int r = 0; while (n--) r |= *a++ ^ *b++; return r; }
static int qdf_mem_cmp(const void *a, const void *b, size_t n) { int r; other(); r = differ(a, b, n); other(); return r; }
#define qdf_mem_zero(p, n) memset(p, 0, n)
#define QDF_MAC_ADDR_SIZE 6
struct qdf_mac_addr { uint8_t bytes[6]; };
typedef uint8_t tSirMacAddr[6];
#define QDF_MAC_ADDR_ZERO_INIT { { 0 } }
static bool qdf_is_macaddr_equal(const struct qdf_mac_addr *a, const struct qdf_mac_addr *b) { bool r; other(); r = !differ(a->bytes, b->bytes, 6); other(); return r; }
static bool qdf_is_macaddr_zero(const struct qdf_mac_addr *a) { struct qdf_mac_addr z = { { 0 } }; return !memcmp(a, &z, 6); }
#define qdf_copy_macaddr(a, b) (*(a) = *(b))
typedef struct qdf_node { struct qdf_node *next, *prev; } qdf_list_node_t;
typedef struct { qdf_list_node_t anchor; int count; } qdf_list_t;
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
static void qdf_list_create(qdf_list_t *l, int n) { l->anchor.next = l->anchor.prev = &l->anchor; l->count = 0; }
static void insert(qdf_list_t *l, qdf_list_node_t *n, qdf_list_node_t *p) { n->prev = p; n->next = p->next; p->next->prev = n; p->next = n; l->count++; }
static QDF_STATUS qdf_list_insert_front(qdf_list_t *l, qdf_list_node_t *n) { insert(l, n, &l->anchor); return 0; }
static int list_full;
static QDF_STATUS qdf_list_insert_back(qdf_list_t *l, qdf_list_node_t *n) { if (list_full) return QDF_STATUS_E_FAILURE; insert(l, n, l->anchor.prev); return 0; }
static QDF_STATUS qdf_list_remove_node(qdf_list_t *l, qdf_list_node_t *n) { n->prev->next = n->next; n->next->prev = n->prev; n->next = n->prev = NULL; l->count--; return 0; }
static QDF_STATUS qdf_list_peek_next(qdf_list_t *l, qdf_list_node_t *n, qdf_list_node_t **o) { *o = NULL; if (!n->next || n->next == &l->anchor) return QDF_STATUS_E_NOENT; *o = n->next; return 0; }
static QDF_STATUS qdf_list_peek_front(qdf_list_t *l, qdf_list_node_t **o) { return qdf_list_peek_next(l, &l->anchor, o); }
#define qdf_list_for_each(l, p, m) for (p = qdf_container_of((l)->anchor.next, __typeof__(*p), m); &p->m != &(l)->anchor; p = qdf_container_of(p->m.next, __typeof__(*p), m))

/* PMKSA table */
enum { WLAN_CRYPTO_MAX_PMKID = 4, MAX_PMK_LEN = 64, PMKID_LEN = 16, WLAN_CACHE_ID_LEN = 2, CACHE_ID_LEN = 2, WLAN_SSID_MAX_LEN = 32,
	QDF_STA_MODE = 1, QDF_SAP_MODE, QDF_P2P_GO_MODE, WLAN_UMAC_COMP_CRYPTO, WLAN_MLME_CM_ID, WLAN_CRYPTO_ID, WLAN_LEGACY_SME_ID, WLAN_OSIF_ID,
	WLAN_CRYPTO_PARAM_KEY_MGMT, WLAN_CRYPTO_KEY_MGMT_SAE, IS_SINGLE_PMK, DOT11F_IE_RSN_MAX_LEN = 114, DOT11F_IE_RSN_MIN_LEN = 8,
	WLAN_ELEMID_RSN = 48, ONE_BYTE = 1 };
struct wlan_crypto_pmksa { struct qdf_mac_addr bssid, pmk_bssid; uint8_t pmkid[PMKID_LEN], pmk[MAX_PMK_LEN], pmk_len, ssid_len, ssid[WLAN_SSID_MAX_LEN],
	cache_id[WLAN_CACHE_ID_LEN]; uint32_t pmk_lifetime; uint8_t pmk_lifetime_threshold; qdf_time_t pmk_entry_ts; bool single_pmk_supported;
	struct { uint8_t mdie_present; uint16_t mobility_domain; } mdid; };
struct wlan_crypto_params { struct wlan_crypto_pmksa *pmksa[WLAN_CRYPTO_MAX_PMKID]; };
struct wlan_crypto_comp_priv { struct wlan_crypto_params crypto_params; qdf_spinlock_t pmksa_lock; };
struct wlan_objmgr_pdev { int x; } pdev0;
struct wlan_objmgr_psoc { int x; } psoc0;
struct wlan_objmgr_vdev { int refs; struct wlan_crypto_comp_priv *crypto; } vdev0;
static QDF_STATUS attach_status;
static QDF_STATUS wlan_objmgr_vdev_component_obj_attach(struct wlan_objmgr_vdev *v, int c, void *p, int s) { if (!attach_status) v->crypto = p; return attach_status; }
#define wlan_objmgr_vdev_component_obj_detach(v, c, p) ((v)->crypto = NULL)
#define wlan_get_vdev_crypto_obj(v) ((v)->crypto)
#define wlan_vdev_get_pdev(v) (&pdev0)
#define wlan_pdev_obj_lock NONE
#define wlan_pdev_obj_unlock NONE
#define wlan_pdev_nif_fw_cap_get(p, c) 0
#define SET_CIPHER_CAP NONE
#define RESET_AUTHMODE NONE
#define RESET_UCAST_CIPHERS NONE
#define RESET_MCAST_CIPHERS NONE
#define RESET_MGMT_CIPHERS NONE
#define RESET_KEY_MGMT NONE
#define RESET_CIPHER_CAP NONE
#define wlan_crypto_register_all_ciphers NONE
#define wlan_crypto_free_key NONE
#define wlan_vdev_mlme_get_opmode(v) QDF_STA_MODE
#define wlan_vdev_get_id(v) 0
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, i, r) (vdev0.refs++, &vdev0)
#define wlan_objmgr_vdev_release_ref(v, r) ((v)->refs--)
/* the connected AP; its references are counted with those of the vdev */
static struct wlan_objmgr_peer { uint8_t mac[6]; } peer0 = { { 2, 1 } };
static struct wlan_objmgr_peer *wlan_objmgr_vdev_try_get_bsspeer(struct wlan_objmgr_vdev *v, int id) { other(); v->refs++; return &peer0; }
#define wlan_peer_get_macaddr(p) ((p)->mac)
#define wlan_objmgr_peer_release_ref(p, id) (vdev0.refs--)
static bool is(const uint8_t *p, int byte, int n) { while (n--) if (*p++ != byte) return false; return true; }
static uint8_t *wlan_crypto_build_rsnie_with_pmksa(struct wlan_objmgr_vdev *v, uint8_t *ie, struct wlan_crypto_pmksa *p)
{
	other(); memset(ie, 0, 20); if (p) memcpy(ie, p->pmkid, 16);
	return ie + 20;
}
struct cm_roam_values_copy { bool bool_value; };
struct mlme_pmk_info { uint8_t pmk[MAX_PMK_LEN], pmk_len; uint32_t spmk_timeout_period; qdf_time_t spmk_timestamp; };
#define wlan_crypto_get_param(v, p) (1 << WLAN_CRYPTO_KEY_MGMT_SAE)
#define QDF_HAS_PARAM(a, b) ((a) & (1 << (b)))
#define wlan_cm_roam_cfg_get_value(p, v, k, c) ((c)->bool_value = true)
static const struct qdf_mac_addr A = { { 2, 1 } }, B = { { 2, 2 } }, C = { { 2, 3 } };
#define wlan_vdev_get_bss_peer_mac(v, b) (*(b) = A)
#define wlan_cm_get_psk_pmk(p, v, k, l) (*(l) = 32, memset(k, 0xa1, 32))
static int used;
static void wlan_mlme_update_sae_single_pmk(struct wlan_objmgr_vdev *v, struct mlme_pmk_info *i)
{ used++; check((i->spmk_timestamp == 77 && i->spmk_timeout_period == 500) || !i->spmk_timestamp, "PMKSA: the lifetime of the entry"); }
static void csr_clear_sae_single_pmk(struct wlan_objmgr_psoc *p, int id, struct wlan_crypto_pmksa *k) { used++; check(k->pmk_len == 32 && is(k->pmk, 0xa1, 32), "PMKSA: the key to clear"); }
struct mac_context { struct wlan_objmgr_pdev *pdev; struct wlan_objmgr_psoc *psoc; } mac0 = { &pdev0, &psoc0 };
struct bss_description { struct { bool is_cache_id_present; uint8_t cache_id[2]; } fils_info_element; };
struct join_req { struct { uint16_t length; uint8_t rsnIEdata[128]; } rsnIE; struct bss_description bssDescription; };
struct pe_session { struct join_req *lim_join_req; struct { uint8_t length, ssId[32]; } ssId; tSirMacAddr bssId; struct wlan_objmgr_vdev *vdev; uint8_t vdev_id; };
struct cm_vdev_join_req { struct { uint32_t len; uint8_t *ptr; } assoc_ie; bool force_rsne_override; };
#define lim_strip_ie(...) QDF_STATUS_SUCCESS
static void wlan_cm_set_psk_pmk(void *p, int id, uint8_t *pmk, uint8_t len) { other(); used++; check(len == 32 && is(pmk, 0xa1, 32), "PMKSA: the key of the session"); }
static void lim_update_pmksa_to_profile(struct wlan_objmgr_vdev *v, struct wlan_crypto_pmksa *p) { other(); check(p->pmk_len == 32 && is(p->pmkid, 0xb1, 16), "PMKSA: the profile"); }
typedef void *mac_handle_t;
struct hdd_context { mac_handle_t mac_handle; } hdd0;
#define WLAN_HDD_GET_CTX(a) (&hdd0)
#define wlan_hdd_validate_context(h) 0
struct hdd_adapter;
#define hdd_objmgr_get_vdev_by_user(a, r) (vdev0.refs++, &vdev0)
#define hdd_objmgr_put_vdev_by_user(v, r) ((v)->refs--)
#define qdf_get_system_timestamp() 77
static void sme_roam_set_psk_pmk(mac_handle_t h, struct wlan_crypto_pmksa *p, int id, bool fw) { other(); used++; check(p->pmk_len == 32 && is(p->pmk, 0xa1, 32), "PMKSA: the key which was set"); }
#define sme_set_pmk_cache_ft NONE

/* OWE */
enum { eWNI_SME_UPPER_LAYER_ASSOC_CNF = 1, eSIR_SME_SUCCESS, eSIR_SME_ASSOC_REFUSED, MAX_ASSOC_REQ_IE_LEN = 2048, WLAN_UMAC_VDEV_ID_MAX = 255,
	STATUS_SUCCESS = 0, STATUS_UNSPECIFIED_FAILURE = 1, eCSR_AUTH_TYPE_OWE = 9, eSIR_TX_RX, eCSR_ROAM_INFRA_IND, eCSR_ROAM_RESULT_INFRA_ASSOCIATION_IND,
	DOT11F_PARSE_SUCCESS, eSAP_STA_ASSOC_IND };
enum wlan_status_code { X1 }; enum csr_akm_type { X2 }; enum QDF_OPMODE { X3 };
struct oem_channel_info { uint32_t mhz, info, nss, rate_flags; };
typedef struct { bool present; } tDot11fIEHTCaps, tDot11fIEVHTCaps, tDot11fIERSN;
typedef struct { uint16_t length; uint8_t rsnIEdata[64]; } rsn_t;
typedef struct { uint16_t length; uint8_t addIEdata[64]; } add_t;
#define COMMON int sessionId, staId, wmmEnabledSta, timingMeasCap, ecsa_capable, ampdu, sgi_enable, tx_stbc, rx_stbc, ch_width, mode, max_supp_idx, \
	max_ext_idx, max_mcs_idx, rx_mcs_map, tx_mcs_map, capability_info, he_caps_present, reassocReq; struct oem_channel_info chan_info; \
	tSirMacAddr bssId, peerMacAddr; rsn_t rsnIE; add_t addIE
struct assoc_ind { COMMON; int akm_type; tDot11fIEHTCaps HTCaps; tDot11fIEVHTCaps VHTCaps; uint32_t assocReqLength; uint8_t *assocReqPtr;
	bool need_assoc_rsp_tx_cb; const uint8_t *owe_ie; uint32_t owe_ie_len; uint16_t owe_status; };
typedef struct { COMMON; int messageType, length, status_code, aid; tDot11fIEHTCaps ht_caps; tDot11fIEVHTCaps vht_caps; uint8_t *ies; uint32_t ies_len; } tSirSmeAssocIndToUpperLayerCnf;
typedef struct { int x; } tSirSmeRsp;
struct csr_roam_session { int x; } session0;
struct csr_roam_info { uint32_t assocReqLength; uint8_t *assocReqPtr; int status_code, staId, rsnIELen, addIELen; uint8_t *prsnIE, *paddIE; struct qdf_mac_addr peerMac, bssid;
	int wmmEnabledSta, timingMeasCap, ecsa_capable, capability_info, he_caps_present; struct oem_channel_info chan_info; tDot11fIEHTCaps ht_caps; tDot11fIEVHTCaps vht_caps;
	bool fAuthRequired; struct assoc_ind *owe_pending_assoc_ind; };
struct scheduler_msg { int type; void *bodyptr; };
struct sap_context { qdf_list_t owe_pending_assoc_ind_list; } sap0;
struct owe_assoc_ind { qdf_list_node_t node; struct assoc_ind *assoc_ind; };
struct sap_assoc_ind { struct qdf_mac_addr staMac; int staId, status; uint32_t assocReqLength; uint8_t *assocReqPtr; int fWmmEnabled, ecsa_capable; };
struct sap_event { int sapHddEventCode; struct { struct sap_assoc_ind sapAssocIndication; } sapevt; };
#define csr_roam_get_session_id_from_bssid(m, b, i) (*(i) = 0, QDF_STATUS_SUCCESS)
#define CSR_GET_SESSION(m, i) (&session0)
#define csr_translate_akm_type(a) (a)
#define wlan_get_opmode_vdev_id(p, i) QDF_SAP_MODE
#define wlan_is_open_wep_cipher(p, i) false
#define csr_issue_set_context_req_helper NONE
#define dot11f_unpack_ie_rsn(m, p, l, o, x) DOT11F_PARSE_SUCCESS
#define csr_is_sae_akm_present(r) false
#define csr_is_sae_peer_allowed(...) true
#define wlansap_validate_owe_ies(i, l) true
#define sap_get_mac_context() (&mac0)
static uint8_t *request; static bool refused, no_element; static int confirmed;
#define sap_fill_owe_ie_in_assoc_ind(a, i) (!no_element)
/* PE answers the station and releases its request */
static QDF_STATUS csr_send_assoc_cnf_msg(struct mac_context *m, struct assoc_ind *i, QDF_STATUS s, int code) { qdf_mem_free(request); request = NULL; return s; }
static void sys_process_mmh_msg(struct mac_context *m, struct scheduler_msg *msg)
{
	tSirSmeAssocIndToUpperLayerCnf *c = msg->bodyptr;

	confirmed++; check(fail_at > -1000 || (c->ies_len == 90 && is(c->ies, 0x5a, 90)), "OWE: the request reaches the upper layer");
	check(!c->ies_len || is(c->ies, 0x5a, c->ies_len), "OWE: the bytes of the request");
	qdf_mem_free(c->ies); qdf_mem_free(c);
}
struct csr_roam_info;
static QDF_STATUS csr_roam_call_callback(struct mac_context *m, uint32_t id, struct csr_roam_info *i, uint32_t r, int u1, int u2);
#define sme_update_owe_info(m, i) csr_update_owe_info(m, i)

/* stations */
enum { STA_INFO_ATTACH_DETACH, STA_INFO_FILL_STATION_INFO, STA_INFO_CLEAR_CACHED_STA_INFO, STA_INFO_TEST, STA_INFO_ID_MAX, WLAN_MAX_STA_COUNT = 3,
	HDD_80211_MODE_AC = 0, HDD_80211_MODE_AX, HDD_80211_MODE_ABGN, DHCP_PHASE_ACK, DHCP_NEGO_STOP };
typedef int wlan_sta_info_dbgid, qdf_atomic_t;
#define qdf_atomic_read(a) (*(a))
#define qdf_atomic_inc(a) ((*(a))++)
#define qdf_atomic_dec(a) ((*(a))--)
#define qdf_atomic_init(a) (*(a) = 0)
#define QDF_BUG(x) check(x, "station: a reference is given back once")
#define qdf_system_time_after(a, b) ((int64_t)((b) - (a)) < 0)
#define qdf_system_ticks() 5
#define calcuate_max_phy_rate(...) 1
#define hdd_copy_vht_caps NONE
#define hdd_copy_ht_caps NONE
#define hdd_convert_dot11mode_from_phymode(x) 0
struct hdd_station_info { qdf_list_node_t sta_node; struct qdf_mac_addr sta_mac, mld_addr; uint16_t capability; int freq, sta_type, dot11_mode, nss, rate_flags, ampdu, sgi_enable,
	tx_stbc, rx_stbc, ch_width, mode, max_supp_idx, max_ext_idx, max_mcs_idx, rx_mcs_map, tx_mcs_map, max_phy_rate, ecsa_capable, vht_present, ht_present,
	vht_caps, ht_caps, support_mode, dhcp_phase, dhcp_nego_status, is_qos_enabled; qdf_time_t assoc_ts, disassoc_ts; struct { uint32_t len; uint8_t *ptr; } assoc_req_ies;
	bool is_attached; qdf_atomic_t ref_cnt, ref_cnt_dbgid[STA_INFO_ID_MAX]; };
struct hdd_sta_info_obj { qdf_list_t sta_obj; qdf_spinlock_t sta_obj_lock; };
struct hdd_adapter { uint8_t vdev_id; struct hdd_sta_info_obj sta_info_list, cache_sta_info_list; qdf_atomic_t cache_sta_count; } adapter0;
typedef struct { struct qdf_mac_addr staMac, sta_mld; uint16_t capability_info; struct oem_channel_info chan_info; int staType, ampdu, sgi_enable, tx_stbc, rx_stbc, ch_width, mode,
	max_supp_idx, max_ext_idx, max_mcs_idx, rx_mcs_map, tx_mcs_map, ecsa_capable, he_caps_present, wmmEnabled; tDot11fIEHTCaps ht_caps; tDot11fIEVHTCaps vht_caps;
	uint32_t ies_len; uint8_t *ies; } tSap_StationAssocReassocCompleteEvent;
void hdd_put_sta_info_ref(struct hdd_sta_info_obj *c, struct hdd_station_info **s, bool lock, wlan_sta_info_dbgid id);
QDF_STATUS hdd_get_front_sta_info_no_lock(struct hdd_sta_info_obj *c, struct hdd_station_info **o);
QDF_STATUS hdd_get_next_sta_info_no_lock(struct hdd_sta_info_obj *c, struct hdd_station_info *s, struct hdd_station_info **o);
@MACROS@
@FUNCTIONS@
static struct wlan_crypto_pmksa *entry(struct qdf_mac_addr bssid, int key, int ssid)
{
	struct wlan_crypto_pmksa *p = qdf_mem_malloc(sizeof(*p));

	p->bssid = bssid; p->pmk_len = 32; memset(p->pmk, 0xa0 + key, 32); memset(p->pmkid, 0xb0 + key, 16);
	p->pmk_lifetime = 1000; p->pmk_lifetime_threshold = 50; p->pmk_entry_ts = 77; p->single_pmk_supported = true;
	p->mdid.mdie_present = 1; p->mdid.mobility_domain = 7; p->ssid_len = 0;
	if (ssid) { memset(p->ssid, 's', 5); p->cache_id[0] = 3; }
	return p;
}
static void add(struct wlan_crypto_pmksa *p) { if (wlan_crypto_set_del_pmksa(&vdev0, p, true)) qdf_mem_free(p); }
static void flush(void) { wlan_crypto_set_del_pmksa(&vdev0, NULL, false); }
static void remove_one(void) { struct wlan_crypto_pmksa p = { A }; wlan_crypto_set_del_pmksa(&vdev0, &p, false); }
static void replace(void) { remove_one(); add(entry(A, 1, 1)); add(entry(B, 5, 0)); }
static struct wlan_crypto_pmksa ask;
static void op_lookup(void) { bool ok = cm_lookup_pmkid_using_bssid(&psoc0, 0, &ask); check(!ok || (is(ask.pmk, 0xa1, 32) && is(ask.pmkid, 0xb1, 16)), "PMKSA: lookup"); used += ok; }
static void op_store(void) { cm_store_sae_single_pmk_to_global_cache(&psoc0, &pdev0, &vdev0); }
static void op_clear(void) { sme_clear_sae_single_pmk_info(&psoc0, 0, &ask); }
static bool fils;
static void op_rsn(void)
{
	struct join_req j = { { 0 } }; struct cm_vdev_join_req r = { { 0 } };
	struct pe_session s = { &j, { 5, "sssss" }, { 2, 1 }, &vdev0, 0 };

	j.bssDescription.fils_info_element.is_cache_id_present = fils; j.bssDescription.fils_info_element.cache_id[0] = 3;
	check(!lim_fill_rsn_ie(&mac0, &s, &r) && j.rsnIE.length == 20 && (is(j.rsnIE.rsnIEdata, 0xb1, 16) || is(j.rsnIE.rsnIEdata, 0, 16)), "PMKSA: RSN element of the join");
}
static void op_fils(void) { fils = true; op_rsn(); fils = false; }
static void op_build(void) { uint8_t ie[32]; struct qdf_mac_addr a = A; check(wlan_crypto_build_rsnie(&vdev0, ie, &a) == ie + 20 && (is(ie, 0xb1, 16) || is(ie, 0, 16)), "PMKSA: RSN element"); used++; }
static void op_exists(void)
{
	struct qdf_mac_addr a = A; uint8_t id[2] = { 3 };

	used += !!wlan_crypto_get_pmksa(&vdev0, &a); wlan_crypto_get_peer_pmksa(&vdev0, &ask); wlan_crypto_get_fils_pmksa(&vdev0, id, (uint8_t *)"sssss", 5);
}
static void op_set(void) { struct wlan_crypto_pmksa p = ask; p.pmk_len = 32; memset(p.pmk, 0xa1, 32); p.bssid = C; wlan_hdd_set_pmksa_cache(&adapter0, &p); p.pmk_len = 31; p.bssid = A; wlan_hdd_del_pmksa_cache(&adapter0, &p); }
static void op_same(void) { add(entry(A, 1, 0)); used++; }
static void op_ft(void) { struct wlan_crypto_pmksa p = ask; p.mdid.mdie_present = 1; p.mdid.mobility_domain = 7; wlan_crypto_update_pmk_cache_ft(&vdev0, &p); used++; }
static void op_selective(void) { struct qdf_mac_addr a = A; wlan_crypto_selective_clear_sae_single_pmk_entries(&vdev0, &a); used++; }
static void op_cap(void) { struct qdf_mac_addr a = B; wlan_crypto_set_sae_single_pmk_bss_cap(&vdev0, &a, false); used++; }
static void op_info(void) { struct wlan_crypto_pmksa p = ask; p.bssid = B; p.single_pmk_supported = true; p.pmk_len = 32; wlan_crypto_set_sae_single_pmk_info(&vdev0, &p); used++; }

static void pmksa(void)
{
	void (*ops[])(void) = { op_lookup, op_store, op_clear, op_rsn, op_fils, op_build, op_exists, op_set, op_same, op_ft, op_selective, op_cap, op_info };
	void (*others[])(void) = { NULL, flush, replace, remove_one };
	int i, o, before = live;

	attach_status = QDF_STATUS_E_FAILURE;
	check(wlan_crypto_vdev_obj_create_handler(&vdev0, NULL) && live == before && !locks, "PMKSA: a failed attach leaves nothing");
	attach_status = 0;
	check(!wlan_crypto_vdev_obj_create_handler(&vdev0, NULL), "PMKSA: create");
	for (i = 0; i < sizeof(ops) / sizeof(ops[0]); i++)
		for (o = 0; o < 4; o++)
			for (at = 0; at < (o ? 60 : 1); at++) {
				struct wlan_crypto_pmksa *f;

				flush(); add(entry(B, 2, 0)); f = entry(A, 1, 1); add(f);
				if (ops[i] == op_fils || ops[i] == op_exists) f->ssid_len = 5;
				memset(&ask, 0, sizeof(ask)); ask.bssid = A; used = 0; place = 0;
				guard = &vdev0.crypto->pmksa_lock; if (guard->made) { } other_thread = others[o];
				ops[i]();
				other_thread = NULL;
				check(o || used, "PMKSA: undisturbed, the entry is used");
				check(!vdev0.refs && !guard->held, "PMKSA: nothing is held afterwards");
			}
	guard = NULL;
	check(!wlan_crypto_vdev_obj_destroy_handler(&vdev0, NULL) && live == before && !locks, "PMKSA: destroy releases everything");
}

static QDF_STATUS csr_roam_call_callback(struct mac_context *m, uint32_t id, struct csr_roam_info *i, uint32_t r, int u1, int u2) { return refused ? QDF_STATUS_E_FAILURE : indicate(&sap0, i); }
static void assoc(int id)
{
	struct assoc_ind *i = calloc(1, sizeof(*i)); int keep = fail_at;

	fail_at = -1000000; request = qdf_mem_malloc(90); fail_at = keep; memset(request, 0x5a, 90);
	i->akm_type = eCSR_AUTH_TYPE_OWE; i->peerMacAddr[0] = id; i->assocReqPtr = request; i->assocReqLength = 90;
	csr_roam_chk_lnk_assoc_ind(&mac0, (tSirSmeRsp *)i); free(i);
}
static void owe(void)
{
	uint8_t peer[6] = { 4 }; int before = live, n;

	qdf_list_create(&sap0.owe_pending_assoc_ind_list, 0);
	fail_at = -1000000; confirmed = 0;
	assoc(4); check(wlansap_update_owe_info(&sap0, peer, NULL, 0, 0) == 0 && confirmed == 1 && live == before, "OWE: the station is accepted");
	assoc(4); wlansap_update_owe_info(&sap0, peer, NULL, 0, 1); check(confirmed == 1 && live == before, "OWE: the station is refused");
	assoc(4); wlansap_owe_cleanup(&sap0); check(live == before && !sap0.owe_pending_assoc_ind_list.count, "OWE: SAP stops before the answer");
	refused = true; assoc(4); refused = false; qdf_mem_free(request); request = NULL; check(live == before, "OWE: SAP does not take the indication");
	no_element = true; assoc(4); no_element = false; qdf_mem_free(request); request = NULL; check(live == before, "OWE: no element");
	list_full = 1; assoc(4); list_full = 0; qdf_mem_free(request); request = NULL; check(live == before, "OWE: not saved");
	for (n = 0; n < 9; n++) {
		fail_at = n; assoc(4); wlansap_update_owe_info(&sap0, peer, NULL, 0, 0); fail_at = -1000000;
		qdf_mem_free(request); request = NULL; check(live == before, "OWE: a failed allocation");
	}
}

static struct hdd_station_info *station(struct hdd_sta_info_obj *l, int id, qdf_time_t left)
{
	struct hdd_station_info *s = qdf_mem_malloc(sizeof(*s));

	s->sta_mac.bytes[0] = id; s->disassoc_ts = left; hdd_sta_info_attach(l, s);
	return s;
}
static void remove_cached(void) { hdd_clear_cached_sta_info(&adapter0); }
static void remove_oldest(void)
{
	uint8_t mac[6] = { 12 }; struct hdd_station_info *s = hdd_get_sta_info_by_mac(&adapter0.cache_sta_info_list, mac, STA_INFO_TEST);

	if (s) { hdd_sta_info_detach(&adapter0.cache_sta_info_list, &s); hdd_put_sta_info_ref(&adapter0.cache_sta_info_list, &s, true, STA_INFO_TEST); }
}
static bool cached(int id)
{
	struct hdd_station_info *s;

	qdf_list_for_each(&adapter0.cache_sta_info_list.sta_obj, s, sta_node) if (s->sta_mac.bytes[0] == id) { check(s->ref_cnt == 1, "station: one reference is left"); return true; }
	return false;
}
static void stations(void)
{
	void (*others[])(void) = { NULL, remove_cached, remove_oldest };
	uint8_t ies[30]; tSap_StationAssocReassocCompleteEvent e = { { { 20 } } }; int o, before = live, order;

	memset(ies, 9, 30); e.ies = ies; e.ies_len = 30;
	qdf_list_create(&adapter0.sta_info_list.sta_obj, 0); qdf_list_create(&adapter0.cache_sta_info_list.sta_obj, 0);
	qdf_spinlock_create(&adapter0.sta_info_list.sta_obj_lock); qdf_spinlock_create(&adapter0.cache_sta_info_list.sta_obj_lock);
	for (order = 0; order < 3; order++) for (o = 0; o < 3; o++) for (at = 0; at < (o ? 40 : 1); at++) {
		static const int left[3][3] = { { 300, 100, 200 }, { 300, 100, 0 }, { 0, 0, 0 } }; struct hdd_station_info *s; int i;

		s = station(&adapter0.sta_info_list, 20, 0);
		for (i = 0; i < 3; i++) station(&adapter0.cache_sta_info_list, 11 + i, left[order][i]);
		adapter0.cache_sta_count = WLAN_MAX_STA_COUNT; place = 0; guard = &adapter0.cache_sta_info_list.sta_obj_lock; other_thread = others[o];
		hdd_fill_station_info(&adapter0, &e);
		other_thread = NULL;
		if (!o) check(cached(20) && cached(11) && cached(13) && cached(12) == (order == 2), "station: the oldest one is replaced");
		hdd_clear_cached_sta_info(&adapter0);
		hdd_sta_info_detach(&adapter0.sta_info_list, &s);
		check(live == before && !adapter0.cache_sta_info_list.sta_obj.count, "station: every reference is given back");
	}
	guard = NULL;
	qdf_spinlock_destroy(&adapter0.sta_info_list.sta_obj_lock); qdf_spinlock_destroy(&adapter0.cache_sta_info_list.sta_obj_lock);
}

int main(void)
{
	setbuf(stdout, NULL);
	fail_at = -1000000;
	pmksa(); owe(); stations();
	printf("SUMMARY controls=%d failures=%d\n", controls, failures);
	return !!failures;
}
'''


def run(mutated, name, folder):
    c = Path(folder) / (name + ".c"); exe = c.with_suffix("")
    c.write_text(HARNESS.replace("@MACROS@", macros).replace("@FUNCTIONS@", "\n".join(mutated.values())))
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w", "-o", exe, c], capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr[:3000]
    try:
        r = subprocess.run([exe], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    return r.returncode, r.stdout + r.stderr[:2500]


LOCK = r"\tqdf_spin_(?:un)?lock_bh\(&crypto_priv->pmksa_lock\);\n"
FREE = r"qdf_mem_free\((?:csr_roaminfo->\s*|roam_info->)?(?:owe_pending_assoc_ind->\s*|assoc_ind->)assocReqPtr\);\n"
PUT = r"hdd_put_sta_info_ref\(\s*sta_list,\s*&oldest_disassoc_sta_info,\s*true,\s*STA_INFO_FILL_STATION_INFO\);"
# name: (function, pattern, replacement, which match; None: all of them)
mistakes = {f"unlocked {n}": (n, LOCK, "", None) for n in (
    "wlan_crypto_set_del_pmksa", "wlan_crypto_update_pmk_cache_ft", "wlan_crypto_selective_clear_sae_single_pmk_entries",
    "wlan_crypto_set_sae_single_pmk_bss_cap", "wlan_crypto_set_sae_single_pmk_info", "wlan_crypto_get_pmksa",
    "wlan_crypto_get_peer_pmksa", "wlan_crypto_get_fils_pmksa", "wlan_crypto_copy_pmksa", "wlan_crypto_copy_peer_pmksa")}
mistakes |= {
    "lock kept for a known key": ("wlan_crypto_set_del_pmksa", LOCK, "", 1),
    "reference of the connected AP kept": ("wlan_crypto_set_del_pmksa", r"\t\t\twlan_objmgr_peer_release_ref\(.*\n", "", 0),
    "copy after the unlock": ("wlan_crypto_copy_pmksa", r"(\tif \(entry\)\n\t\t\*out = \*entry;\n)(" + LOCK + ")", r"\2\1", 0),
    "lock not destroyed": ("wlan_crypto_vdev_obj_destroy_handler", r"\tqdf_spinlock_destroy\(.*\n", "", 0),
    "lock not destroyed after a failed attach": ("wlan_crypto_vdev_obj_create_handler", r"\t\tqdf_spinlock_destroy\(.*\n", "", 0),
    "table entry used after it was added": ("wlan_hdd_set_pmksa_cache", r"sme_roam_set_psk_pmk\(mac_handle, pmk_cache", "sme_roam_set_psk_pmk(mac_handle, pmksa", 0),
    "request of PE kept": ("csr_roam_chk_lnk_assoc_ind", r"owe_ind->assocReqPtr = qdf_mem_malloc\(\s*pAssocInd->assocReqLength\);", "owe_ind->assocReqPtr = pAssocInd->assocReqPtr;", 0),
    "request without its length": ("csr_roam_chk_lnk_assoc_ind", r"owe_ind->assocReqLength =\s*pAssocInd->assocReqLength;", ";", 0),
    "request left after a refused station": ("csr_roam_chk_lnk_assoc_ind", FREE, "", 0),
    "request left without an element": ("indicate", FREE, "", 0),
    "request left when not saved": ("indicate", FREE, "", 1),
    "request left at the stop": ("wlansap_owe_cleanup", FREE, "", 0),
    "request left after the answer": ("wlansap_update_owe_info", FREE, "", 0),
    "replaced station keeps its reference": ("hdd_fill_station_info", PUT, ";", 0),
    "oldest station keeps its reference": ("hdd_fill_station_info", PUT, ";", 1),
}


def plant(name):
    where, pattern, new, which = mistakes[name]
    found = list(re.finditer(pattern, functions[where]))
    assert found and (which is None or which < len(found)), f"mistake cannot be planted: {name}"
    text = functions[where]
    for m in reversed(found if which is None else [found[which]]):
        text = text[:m.start()] + m.expand(new) + text[m.end():]
    return {**functions, where: text}


with tempfile.TemporaryDirectory() as folder:
    code, out = run(functions, "real", folder)
    print(out.strip())
    if code != 0:
        sys.exit("FAILED: the source")
    with ThreadPoolExecutor(6) as pool:
        results = dict(zip(mistakes, pool.map(lambda x: run(plant(x[1]), f"m{x[0]}", folder), enumerate(mistakes))))
    for name, (code, out) in results.items():
        if code is None:
            sys.exit(f"FAILED: does not compile with: {name}\n{out}")
        if code == 0:
            sys.exit(f"FAILED: not found: {name}")
    print(f"{len(mistakes)} planted mistakes found\nok")
