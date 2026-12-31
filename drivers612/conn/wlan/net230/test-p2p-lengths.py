"""test-p2p-lengths.py WORK: P2P, TDLS, default scan elements, vendor data rules and the ACS channel list. Red without qcacld-0044."""
import re, sys
from pathlib import Path
from lenhost import *
W = Path(sys.argv[1]); Q = W/'qcacld-3.0'; P = Q/'components/p2p/core/src/wlan_p2p_off_chan_tx.c'
U = W/'qca-wifi-host-cmn/umac/cmn_services/utils/src/wlan_utility.c'
defs = '\n'.join(re.findall(r'(?m)^#define (?:P2P|PROBE_RSP)_[A-Z_]+ .*$', P.with_suffix('.h').read_text())) + '\n'
tdls = re.findall(r'\tif \(params->ext_capab_len\)\n.*?;\n', (Q/'os_if/tdls/src/wlan_cfg80211_tdls.c').read_text(), re.S)
assert len(tdls) == 2
pol = cut((Q/'core/hdd/src/wlan_hdd_cfg80211.c').read_text(), 'wlan_hdd_cfg80211_do_acs_policy[', '\n};')
ln = {k: re.search(r'ATTR_ACS_' + k + r'_LIST\] = \{ \.type = NLA_BINARY,\s*\.len = (.*?) \}', pol, re.S)[1] for k in ('CH', 'FREQ')}
A = Q/'components/action_oui/core/src/wlan_action_oui_parse.c'
run(defs + r'''
#define p2p_debug NOLOG
#define p2p_err NOLOG
#define hdd_err NOLOG
#define WLAN_MAC_EID_VENDOR 221
#define WLAN_ELEMID_VENDOR 221
#define DOT11F_EID_EXTCAP 127
#define WLAN_MAX_IE_LEN 255
#define SIR_MAC_MAX_ADD_IE_LENGTH 2048
#define MBO_OUI_TYPE "\x50\x6f\x9a\x16"
#define MBO_OUI_TYPE_SIZE 4
#define QCN_OUI_TYPE "\x8c\xfd\xf0\x01"
#define QCN_OUI_TYPE_SIZE 4
#define P2P_MGMT_PROBE_RSP 5
#define P2P_MGMT_NOT_SUPPORT 99
#define P2P_ACTION_PRESENCE_RSP 2
typedef void *qdf_nbuf_t;
struct noa_descriptor { uint32_t type_count, duration, interval, start_time; };
struct p2p_noa_info { uint32_t index, opps_ps, ct_window; struct noa_descriptor noa_desc[2]; } noa;
struct p2p_frame_info { int sub_type, action_type; };
struct tx_action_context { uint8_t *buf; uint32_t buf_len; bool no_ack; struct p2p_frame_info frame_info; };
static uint8_t *out; static uint32_t outlen;
#define p2p_get_vdev_noa_info(c) (&noa)
#define p2p_packet_alloc(n, f, p) (*(f) = malloc(n), *(p) = NULL, QDF_STATUS_SUCCESS)
#define p2p_populate_mac_header(c)
#define p2p_populate_rmf_field(...) QDF_STATUS_SUCCESS
#define p2p_mgmt_tx(c, n, p, f) (out = (f), outlen = (n), QDF_STATUS_SUCCESS)
#define p2p_send_tx_conf(...)
#define p2p_remove_tx_context(c)
#define p2p_enable_tx_timer(c)
#define p2p_move_tx_context_to_ack_queue(c)
#define qdf_nbuf_free(p)
''' + fn(U, 'wlan_get_ie_ptr_from_eid_n_oui', 'wlan_get_ie_ptr_from_eid', 'wlan_get_vendor_ie_ptr_from_oui') + fn(P, 'p2p_get_p2pie_ptr', 'p2p_get_p2pie_from_probe_rsp', 'p2p_get_presence_noa_attr',
    'p2p_get_noa_attr_stream_in_mult_p2p_ies', 'p2p_get_noa_attr_stream', 'p2p_update_noa_stream', 'p2p_set_ht_caps', 'p2p_execute_tx_action_frame') + r'''
struct hdd_adapter { int x; }; struct hdd_scan_info { uint16_t default_scan_ies_len; uint8_t *default_scan_ies; };
''' + fn(Q/'core/hdd/src/wlan_hdd_scan.c', 'wlan_hdd_update_scan_ies') + r'''
struct prm { uint8_t *ext_capab; uint8_t ext_capab_len; }; struct inf { uint8_t extn_capability[8]; };
static void td0(struct inf *req_info, struct prm *params) {
''' + tdls[0] + '}\nstatic void td1(struct inf *req_info, struct prm *params) {\n' + tdls[1] + r'''}
struct action_oui_extension { uint32_t oui_length, data_length, data_mask_length; uint8_t data[20], data_mask[3]; };
''' + fn(A, 'check_for_vendor_oui_data') + r'''
enum { NLA_U8 = 1, NLA_U32 = 3 }; enum { NUM_CHANNELS = 102 };
static uint8_t f[900]; static int n;
static void ie(int len) { f[n] = 0xdd; f[n + 1] = len; memset(f + n + 2, 0x33, len); memcpy(f + n + 2, P2P_OUI, len < 4 ? len : 4); n += len + 2; }
static void send(int hdr, int sub, int act, int descs) { struct tx_action_context c = { box(f, n), n, true, { sub, act } }; noa.index = 1;
    for (int i = 0; i < descs; i++) noa.noa_desc[i] = (struct noa_descriptor){ 1, 2, 3, 4 };
    n = hdr; CHECK(!p2p_execute_tx_action_frame(&c)); touch(out, outlen); }
/* the elements after the header must add up to the frame; returns the bytes in P2P elements */
static int walk(int o) { int s = 0; while (o < outlen) { CHECK(o + 2 <= outlen && o + 2 + out[o + 1] <= outlen); if (out[o] == 0xdd) s += out[o + 1]; o += 2 + out[o + 1]; } return s; }
#define PROBE 36
#define PRES 30
#define SCAN(want, ...) do { uint8_t d[] = {__VA_ARGS__}, s[2100] = {0}; uint16_t l = 0; struct hdd_scan_info i = { sizeof(d), box(d, sizeof(d)) }; wlan_hdd_update_scan_ies(NULL, &i, s, &l); CHECK(l == want); } while (0)
static void tdl(void (*t)(struct inf *, struct prm *), int len) { uint8_t b[12] = {1, 2, 3, 4, 5, 6, 7, 8, 9}; struct inf i = {0}; struct prm p = { box(b, len), len }; t(&i, &p); for (int k = 0; k < 8; k++) CHECK(i.extn_capability[k] == (k < len ? b[k] : 0)); }
static void rule(int mask, int n, int diff, int want) { struct action_oui_extension x = { 3, 5, 1, {1, 2, 3, 4, 5}, {mask} }; uint8_t b[] = {0xdd, 3 + n, 9, 9, 9, 1, 2, 3, 4, 5, 6, 7, 8}; if (diff >= 0) b[5 + diff] ^= 1; CHECK(check_for_vendor_oui_data(&x, box(b, 5 + n)) == want); }
int main(void) {
    T("valid: vendor data rule matches", rule(0xf8, 5, -1, 1); rule(0xf8, 8, -1, 1););
    T("valid: vendor data differs, masked and unmasked", rule(0xf8, 8, 4, 0); rule(0xf0, 8, 4, 1););
    T("valid: vendor element shorter than the rule", rule(0xf8, 4, -1, 0););
    T("vendor data rule ends with its data", rule(0xff, 8, -1, 1););
    T("valid: probe response, no NoA", n = PROBE; ie(40); f[n++] = 1; f[n++] = 1; n++; send(0, 5, 0, 0); CHECK(outlen == PROBE + 45 && walk(PROBE) == 40););
    T("valid: probe response, one NoA descriptor", n = PROBE; ie(40); f[n++] = 1; f[n++] = 1; n++; send(0, 5, 0, 1); CHECK(outlen == PROBE + 45 + 18 && walk(PROBE) == 58););
    T("valid: NoA with one descriptor split over two elements", n = PROBE; ie(250); f[n++] = 1; f[n++] = 1; n++; send(0, 5, 0, 1); CHECK(outlen == PROBE + 255 + 24 && walk(PROBE) == 250 + 18 + 4););
    T("NoA with two descriptors split over two elements", n = PROBE; ie(230); f[n++] = 1; f[n++] = 1; n++; send(0, 5, 0, 2); CHECK(outlen == PROBE + 235 + 37 && walk(PROBE) == 230 + 31 + 4););
    T("valid: two P2P elements, the first full", n = PROBE; ie(255); ie(40); send(0, 5, 0, 1); CHECK(outlen == PROBE + 257 + 42 + 18 && out[PROBE + 258] == 58););
    T("full P2P element at the end of the frame", n = PROBE; ie(255); send(0, 5, 0, 0); CHECK(outlen == PROBE + 257););
    T("presence response, ordinary form", n = PRES; ie(20); f[PRES + 6] = 0; f[PRES + 7] = 13; f[PRES + 8] = 0; send(0, 98, 2, 0); CHECK(outlen == PRES + 22););
    T("presence response, empty P2P element at the end", n = PRES; ie(4); send(0, 98, 2, 0); CHECK(outlen == PRES + 6););
    T("presence response, attributes end with the element", n = PRES; ie(8); memcpy(f + PRES + 6, "\x02\x01\x00\x07", 4); f[n++] = 12; f[n++] = 1; f[n++] = 0; f[n++] = 9; send(0, 98, 2, 1); CHECK(outlen == PRES + 14 + 18););
    T("presence response, last attribute claims a byte of the next element", n = PRES; ie(7); memcpy(f + PRES + 6, "\x0c\x01\x00", 3); memcpy(f + n, "\x01\x02\x33\x33", 4); n += 4; send(0, 98, 2, 1); CHECK(outlen == PRES + 13 + 18););
    T("presence response, 3 byte P2P element", n = PRES; ie(3); memcpy(f + n, "\x09\x01\x00", 3); n += 3; send(0, 98, 2, 0); CHECK(outlen == PRES + 8););
    T("valid: TDLS capabilities, 8 bytes", tdl(td0, 8); tdl(td1, 8););
    T("valid: TDLS capabilities, 10 bytes", tdl(td0, 10); tdl(td1, 10););
    T("TDLS capabilities, 5 bytes", tdl(td0, 5););
    T("TDLS capabilities, 5 bytes, older cfg80211", tdl(td1, 5););
    T("valid: scan elements, MBO and QCN are added", SCAN(14, 0xdd, 5, 0x50, 0x6f, 0x9a, 0x16, 1, 0xdd, 5, 0x8c, 0xfd, 0xf0, 1, 2););
    T("valid: scan elements, bare 4 byte OUI", SCAN(6, 0xdd, 4, 0x50, 0x6f, 0x9a, 0x16););
    T("valid: scan elements, other vendor and ext cap", SCAN(3, 0xdd, 4, 1, 2, 3, 4, 127, 1, 4););
    T("scan elements, 2 byte vendor element at the end", SCAN(0, 0xdd, 2, 0x50, 0x6f););
    T("scan elements, empty vendor element at the end", SCAN(0, 0xdd, 0););
    T("valid: ACS frequency list limit", CHECK((''' + ln['FREQ'] + r''') == 4 * NUM_CHANNELS););
    T("ACS channel list limit", CHECK((''' + ln['CH'] + r''') == NUM_CHANNELS););
    return !!bad; }
''')
