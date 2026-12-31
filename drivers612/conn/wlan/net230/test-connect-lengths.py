"""test-connect-lengths.py WORK: connect elements, element stripping, the REASSOC text command and the avoid-frequency list. Red without qcacld-0045."""
import re, sys
from pathlib import Path
from lenhost import *
W = Path(sys.argv[1]); Q = W/'qcacld-3.0'; L = Q/'core/mac/src/pe/lim'
U = W/'qca-wifi-host-cmn/umac/cmn_services/utils/src/wlan_utility.c'; R = Q/'components/umac/mlme/connection_mgr/core/src/wlan_cm_roam_offload.c'
snd = (L/'lim_send_management_frames.c').read_text(); sme = L/'lim_process_sme_req_messages.c'; rso = R.read_text()
strip = cut(snd, '\t/* Strip and append HLP container IE only', '\tqdf_status = lim_fill_adaptive_11r_ie')
snd = snd[snd.index(strip):]
join = fn(sme, 'lim_fill_session_params'); re_ = fn(sme, 'lim_handle_reassoc_req')
# the 12 digit form: the array holds old stack bytes unless the driver clears it
G = W/'qca-wifi-host-cmn/umac/regulatory/dispatcher/inc/reg_services_public_struct.h'
mac = re.sub(r'(\tuint8_t +mac_addr\[18\];\n)', r'\1\tmemset(mac_addr, 0x34, 18);\n', fn(Q/'core/hdd/src/wlan_hdd_ioctl.c', '_hdd_parse_bssid_and_chan'))
run(r'''
#include <ctype.h>
#define hdd_err NOLOG
#define pe_err NOLOG
#define pe_debug NOLOG
#define mlme_err NOLOG
#define mlme_debug NOLOG
#define EINVAL 22
#define SPACE_ASCII_VALUE 32
#define WLAN_ELEMID_VENDOR 221
#define WLAN_MAC_EID_VENDOR 221
#define WLAN_ELEMID_FRAGMENT 242
#define WLAN_ELEMID_RSNXE 244
#define WLAN_ELEMID_EXTN_ELEM 255
#define WLAN_MAC_EID_EXT 255
#define WLAN_MAX_IE_LEN 255
#define MAX_VENDOR_IES_LEN 1532
#define SIR_FILS_HLP_IE_LEN 2048
#define SIR_FILS_HLP_OUI_TYPE "\x5"
#define SIR_FILS_HLP_OUI_LEN 1
#define MSCS_OUI_TYPE "\x58"
#define MSCS_OUI_SIZE 1
#define SIR_MAC_MBO_OUI "\x50\x6f\x9a\x16"
#define SIR_MAC_MBO_OUI_SIZE 4
#define DOT11F_IE_MBO_IE_MAX_LEN 293
#define ANI_AKM_TYPE_NONE 0
#define MAC_MAX_ADD_IE_LENGTH 2048
#define MAX_ASSOC_IE_LENGTH 1024
enum size_of_len_field { ONE_BYTE = 1, TWO_BYTE = 2 };
typedef uint32_t qdf_freq_t; struct wlan_objmgr_pdev { int x; };
static char *strnchr(const char *s, size_t n, int c) { return memchr(s, c, strnlen(s, n)); }
static int hex_to_bin(unsigned char c) { return isdigit(c) ? c - '0' : isxdigit(c) ? tolower(c) - 'a' + 10 : -1; }
static int kstrtos32(const char *s, int b, int *v) { *v = strtol(s, NULL, b); return 0; }
#define hdd_check_and_fill_freq(t, f, p) (*(f) = (t), true)
''' + fn(Q/'core/hdd/src/wlan_hdd_main.c', 'hdd_is_valid_mac_address') + mac + r'''
''' + fn(U, 'wlan_get_ie_ptr_from_eid_n_oui', 'wlan_get_ie_ptr_from_eid', 'wlan_get_vendor_ie_ptr_from_oui', 'wlan_get_ext_ie_ptr_from_ext_id')
 + fn(Q/'components/mlme/core/src/wlan_mlme_main.c', 'wlan_strip_ie') + r'''
#define lim_strip_ie(m, ...) wlan_strip_ie(__VA_ARGS__)
typedef struct { uint8_t b[24]; } tSirMacMgmtHdr; struct pe_session { int connected_akm; };
#define lim_get_vdev_rmf_capable(m, p) true
/* the driver strips add_ie and then appends the pieces to the frame; returns what was appended */
static uint8_t *out; static uint32_t outlen;
static void assoc(uint8_t *add_ie, uint16_t add_ie_len, bool frag_ie_present) {
    struct pe_session se = {1}, *pe_session = &se; uint8_t *fils_hlp_ie = NULL, *rsnx_ie = NULL, *mscs_ext_ie = NULL, *mbo_ie = NULL, *vendor_ies = NULL;
    uint16_t fils_hlp_ie_len = 0, current_len = 0, vendor_ie_len = 0; uint8_t rsnx_ie_len = 0, mscs_ext_ie_len = 0, mbo_ie_len = 0; bool is_open_auth = false, bss_mfp_capable; QDF_STATUS qdf_status; uint32_t payload = 0;
''' + strip + r'''
    outlen = fils_hlp_ie_len + rsnx_ie_len + mscs_ext_ie_len + vendor_ie_len + mbo_ie_len;
    uint8_t *frame = malloc(sizeof(tSirMacMgmtHdr) + outlen);
''' + cut(snd, '\tif (fils_hlp_ie && fils_hlp_ie_len) {', '\t/*\n\t * Copy the Vendor specific Adaptive 11r') + r'''
    out = frame + sizeof(tSirMacMgmtHdr); return;
end: outlen = -1; }
static uint8_t f[4000], x[4000]; static int n;
static void el(int id, int len, const char *oui, int ol) { f[n] = id; f[n + 1] = len; for (int i = 0; i < len; i++) f[n + 2 + i] = i < ol ? oui[i] : n / 7 + i; n += len + 2; }
static void appended(bool frag) { assoc(box(f, n), n, frag); CHECK(outlen == n && !memcmp(out, f, n)); }
static void strip(int want, int left, int len, enum size_of_len_field sz, const char *oui, int ol, int gotlen) {
    uint8_t *b = box(f, n); uint16_t l = n; uint8_t *e = malloc(60 + sz + 1);
    CHECK(wlan_strip_ie(b, &l, 221, sz, (uint8_t *)oui, ol, e, 60) == want); if (want) return;
    CHECK(l == left); CHECK(gotlen < 0 ? !e[0] : e[0] == 221 && e[1] == gotlen); }
struct element_info { uint32_t len; uint8_t *ptr; };
struct scan_cache_entry { int x; }; struct bss_description { int x; uint8_t ieFields[1]; };
struct cm_vdev_join_req { struct scan_cache_entry *entry; struct element_info assoc_ie, scan_ie; int cm_id; };
struct addie { uint16_t length; uint8_t addIEdata[2048 + 2]; };
struct join_req { struct addie addIEScan, addIEAssoc; };
enum { eSIR_SME_SUCCESS, eSIR_SME_INVALID_PARAMETERS };
struct se { struct join_req *lim_join_req; int cm_id; }; struct mac_context; struct mlme_legacy_priv; struct wlan_objmgr_vdev;
#define util_scan_entry_ie_len(e) 0
#define pe_session se
''' + join[:join.index('\tsession->lim_join_req = qdf_mem_malloc(')].replace('QDF_STATUS\nlim_fill', 'QDF_STATUS lim_fill') + r'''
    session->lim_join_req = pe_join_req = malloc(sizeof(*pe_join_req));
''' + cut(join, '\tqdf_mem_copy(pe_join_req->addIEAssoc', '\tmlme_priv = ') + r'''
    return QDF_STATUS_SUCCESS; }
static int reassoc(struct cm_vdev_join_req *req) { struct se s, *session_entry = &s; int ret_code = 0; uint32_t ie_len; struct join_req *reassoc_req = NULL;
''' + cut(re_, '\tsession_entry->cm_id = req->cm_id;', '\tbss_len = ') + '\treassoc_req = malloc(sizeof(*reassoc_req));\n' + cut(re_, '\tqdf_mem_copy(reassoc_req->addIEAssoc', '\tucast_cipher = ') + r'''
    CHECK(reassoc_req->addIEAssoc.length == req->assoc_ie.len);
end: return ret_code; }
static int join(int a, int s) { static struct scan_cache_entry e; struct se se = {0}; struct cm_vdev_join_req r = { &e, { a, box(x, a) }, { s, box(x, s) } };
    int ret = lim_fill_session_params(NULL, &se, &r); if (!ret) CHECK(se.lim_join_req->addIEAssoc.length == a && se.lim_join_req->addIEScan.length == s); return ret; }
static int rejoin(int a) { static struct scan_cache_entry e; struct cm_vdev_join_req r = { &e, { a, box(x, a) } }; return reassoc(&r); }
struct wlan_roam_scan_offload_params { uint32_t assoc_ie_length; uint8_t assoc_ie[MAX_ASSOC_IE_LENGTH]; };
struct rso_config { struct element_info assoc_ie; };
''' + fn(R, 'wlan_cm_append_assoc_ies') + r'''
static void rsocopy(struct wlan_roam_scan_offload_params *rso_mode_cfg, struct rso_config *rso_cfg) {
''' + cut(rso, '\tif (rso_cfg->assoc_ie.len > sizeof(rso_mode_cfg->assoc_ie)) {', '\tcm_roam_release_lock(vdev);') + r'''}
static void roam(int a, int want, int add, int want2) { struct rso_config c = { { a, box(x, a) } }; struct wlan_roam_scan_offload_params *p = calloc(1, sizeof(*p));
    rsocopy(p, &c); CHECK(p->assoc_ie_length == want); if (add >= 0) { wlan_cm_append_assoc_ies(p, 7, add, x); CHECK(p->assoc_ie_length == want2); } }
static void cmd(const char *s, int want, const char *b) { const uint8_t *p = (void *)strdup(s); uint8_t id[6]; qdf_freq_t fr = 0; int r = _hdd_parse_bssid_and_chan(&p, id, &fr, NULL);
    CHECK(r == want); if (!r) CHECK(!memcmp(id, b, 6) && fr == 36); }
#define hdd_enter_dev NOLOG
#define hdd_debug NOLOG
#define QDF_MODULE_ID_QDF_DEVICE 0
enum QDF_GLOBAL_MODE { QDF_GLOBAL_MISSION_MODE, QDF_GLOBAL_MONITOR_MODE, QDF_GLOBAL_FTM_MODE };
#define NUM_24GHZ_CHANNELS 14
#define NUM_5GHZ_CHANNELS 42 /* any number: the driver's own limit check is what is tested */
#define CH_AVOID_MAX_RANGE (NUM_5GHZ_CHANNELS + NUM_24GHZ_CHANNELS)
''' + struct(G, 'ch_avoid_freq_type') + struct(G, 'ch_avoid_ind_type') + r'''
struct hdd_context { void *psoc; }; struct wiphy { struct hdd_context c; }; struct wireless_dev { void *netdev; }; typedef void *qdf_device_t;
#define wiphy_priv(w) (&(w)->c)
#define cds_get_context(i) ((void *)1)
#define hdd_get_conparam() QDF_GLOBAL_MISSION_MODE
#define wlan_hdd_validate_context(h) 0
static struct ch_avoid_ind_type got; static int given;
static void ucfg_reg_ch_avoid(void *p, struct ch_avoid_ind_type *l) { got = *l; given++; }
''' + fn(Q/'core/hdd/src/wlan_hdd_cfg80211.c', '__wlan_hdd_cfg80211_avoid_freq') + r'''
/* len bytes with a range count of cnt; an accepted list must arrive as it was sent, the rest zero */
static void avoid(uint32_t cnt, int len, int want) { struct wiphy w = {}; struct wireless_dev d = {}; uint8_t *b = malloc(len); struct ch_avoid_ind_type z = {};
    for (int i = 0; i < len; i++) b[i] = i; memcpy(b, &cnt, 4); CHECK(__wlan_hdd_cfg80211_avoid_freq(&w, &d, b, len) == want); CHECK(given == !want);
    if (!want) { CHECK(!memcmp(&got, b, len) && !memcmp((uint8_t *)&got + len, &z, sizeof(z) - len)); } }
static void avoid_clear(void) { struct wiphy w = {}; struct wireless_dev d = {}; struct ch_avoid_ind_type z = {}; CHECK(!__wlan_hdd_cfg80211_avoid_freq(&w, &d, NULL, 0) && given == 1 && !memcmp(&got, &z, sizeof(z))); }
#define P2P "\x50\x6f\x9a\x09", 4
int main(void) {
    for (int i = 0; i < sizeof(x); i++) x[i] = i;
    T("valid: REASSOC text with colons", cmd("REASSOC 02:0a:0b:11:22:33 36", 0, "\x02\x0a\x0b\x11\x22\x33"););
    T("valid: REASSOC text without a channel", cmd("REASSOC 02:0a:0b:11:22:33", -EINVAL, ""););
    T("REASSOC text, 12 digits only", cmd("REASSOC 020a0b112233 36", 0, "\x02\xa0\x11\x23\xff\xff"););
    T("valid: strip a vendor element", el(1, 3, "", 0); el(221, 8, P2P); el(221, 9, "\x00\x50\xf2\x01", 4); strip(0, 16, 0, ONE_BYTE, P2P, 8););
    T("valid: strip without a match", el(1, 3, "", 0); el(221, 9, "\x00\x50\xf2\x01", 4); strip(0, 16, 0, ONE_BYTE, P2P, -1););
    T("valid: strip by element only, empty element", el(1, 3, "", 0); el(221, 0, "", 0); strip(0, 5, 0, ONE_BYTE, NULL, 0, 0););
    T("valid: strip with an element that is too long", el(221, 9, P2P); n -= 2; strip(QDF_STATUS_E_FAILURE, 0, 0, ONE_BYTE, P2P, 0););
    T("strip, 2 byte vendor element at the end", el(1, 3, "", 0); el(221, 2, P2P); strip(0, 9, 0, ONE_BYTE, P2P, -1););
    T("strip, 3 byte vendor element at the end", el(1, 3, "", 0); el(221, 3, P2P); strip(0, 10, 0, ONE_BYTE, P2P, -1););
    T("strip, empty vendor element at the end", el(1, 3, "", 0); el(221, 0, P2P); strip(0, 7, 0, ONE_BYTE, P2P, -1););
    T("valid: strip, 2 byte length field", memcpy(f, "\x01\x01\x00\x09\xdd\x04\x00\x50\x6f\x9a\x09", 11); n = 11; strip(0, 4, 0, TWO_BYTE, P2P, 4););
    T("strip, 2 byte length field, 2 bytes left", memcpy(f, "\x01\x01\x00\x09\xdd\x04", 6); n = 6; strip(0, 4, 0, TWO_BYTE, P2P, -1););
    T("valid: association with three vendor elements", el(221, 9, "\x00\x50\xf2\x04", 4); el(221, 30, "\x00\x10\x18\x02", 4); el(221, 7, "\x8c\xfd\xf0\x01", 4); appended(0););
    T("valid: association with RSNXE, vendor and MBO", el(244, 1, "\x20", 1); el(221, 30, "\x00\x10\x18\x02", 4); el(221, 7, SIR_MAC_MBO_OUI, 4); appended(0););
    T("valid: association with a fragmented HLP element", el(255, 255, "\x05", 1); el(242, 80, "", 0); appended(1););
    T("association with 1799 bytes of vendor elements", for (int i = 0; i < 7; i++) el(221, 255, "\x00\x10\x18\x02", 4); appended(0););
    T("association with 2050 bytes of HLP fragments", el(255, 255, "\x05", 1); for (int i = 0; i < 6; i++) el(242, 255, "", 0); el(242, 249, "", 0); appended(1););
    T("valid: join with 300 and 100 bytes", CHECK(!join(300, 100)););
    T("valid: join with 2050 bytes", CHECK(!join(2050, 2048)););
    T("join with 2051 bytes", CHECK(join(2051, 0)););
    T("join with 2051 scan bytes", CHECK(join(0, 2051)););
    T("valid: reassociation with 2050 bytes", CHECK(!rejoin(2050)););
    T("reassociation with 2304 bytes", CHECK(rejoin(2304)););
    T("valid: roam elements, 200 bytes and one more element", roam(200, 200, 2, 204););
    T("valid: roam elements, 1000 bytes and 22 more", roam(1000, 1000, 22, 1024););
    T("roam elements, 1000 bytes and 23 more", roam(1000, 1000, 23, 1000););
    T("roam elements, 1025 bytes", roam(1025, 0, 2, 4););
    T("valid: clear the avoid-frequency list", avoid_clear(););
    T("valid: avoid-frequency list, 2 ranges", avoid(2, 4 + 2 * 8, 0););
    T("valid: avoid-frequency list, all ranges", avoid(CH_AVOID_MAX_RANGE, 4 + CH_AVOID_MAX_RANGE * 8, 0););
    T("valid: avoid-frequency list, all ranges and 3 bytes more", avoid(CH_AVOID_MAX_RANGE, 4 + CH_AVOID_MAX_RANGE * 8 + 3, 0););
    T("valid: avoid-frequency list, one range too many", avoid(CH_AVOID_MAX_RANGE + 1, 4 + (CH_AVOID_MAX_RANGE + 1) * 8, -EINVAL););
    T("valid: avoid-frequency list, count does not fit the length", avoid(3, 4 + 2 * 8, -EINVAL););
    T("avoid-frequency list, 256 values more than the count", avoid(1, 4 + (256 + 2) * 4, -EINVAL););
    T("avoid-frequency list, longest attribute", avoid(CH_AVOID_MAX_RANGE, 4 + (63 * 256 + 2 * CH_AVOID_MAX_RANGE) * 4, -EINVAL););
    return !!bad; }
''')
