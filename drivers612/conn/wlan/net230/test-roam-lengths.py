"""test-roam-lengths.py ROOT: only the elements of a roam beacon are parsed, nothing behind it.
A multi-SSID beacon that gives no usable network is refused and its list is freed.
Red without qcacld-0043 and qcacld-0047. ROOT holds qcacld-3.0 and qca-wifi-host-cmn: the patched work folder, or drivers/staging of the 5.4 kernel."""
import sys
from pathlib import Path
from lenhost import *
Q = Path(sys.argv[1])/'qcacld-3.0'; L = Q/'core/mac/src/pe/lim'
gen = fn(L/'lim_api.c', 'lim_roam_gen_mbssid_beacon', 'lim_roam_gen_beacon_descr')
six = 'bssid' in cut(gen, 'lim_roam_gen_beacon_descr(', ')')  # 5.4 has no such argument
run(r'''
#define pe_err NOLOG
#define pe_debug NOLOG
#define QDF_TRACE_HEX_DUMP NOLOG
#define QDF_MAC_ADDR_FMT "%d"
#define QDF_MAC_ADDR_REF(x) 0
#define SIR_MAC_HDR_LEN_3A 24
#define SIR_MAC_B_PR_SSID_OFFSET 12
#define MGMT_SUBTYPE_BEACON 8
typedef uint8_t tSirMacAddr[6];
typedef struct { struct { uint8_t protVer:2, type:2, subType:4, f; } fc; uint8_t dur[2]; tSirMacAddr da, sa, bssId; uint8_t seq[2]; } tSirMacMgmtHdr, *tpSirMacMgmtHdr;
struct qdf_mac_addr { uint8_t bytes[6]; };
struct wlan_objmgr_pdev { int x; }; struct mac_context { struct wlan_objmgr_pdev *pdev; }; struct pe_session { bool fils; };
struct roam_offload_synch_ind { uint32_t beaconProbeRespOffset, beaconProbeRespLength; int chan_freq, rssi, isBeacon; struct qdf_mac_addr bssid; };
typedef struct { bool ssidPresent; } tSirProbeRespBeacon, *tpSirProbeRespBeacon;
static int parsed = -1, fixed;
/* ---- roam beacon */
struct mgmt_rx_event_params { int chan_freq, pdev_id, rssi; };
typedef struct node { struct node *next; } qdf_list_node_t; typedef struct { qdf_list_node_t *head; int n; } qdf_list_t;
struct element_info { uint32_t len; uint8_t *ptr; };
struct scan_cache_entry { struct qdf_mac_addr bssid; struct element_info raw_frame; };
struct scan_cache_node { qdf_list_node_t node; struct scan_cache_entry *entry; };
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define wlan_objmgr_pdev_get_pdev_id(p) 0
#define qdf_list_size(l) ((l)->n)
static QDF_STATUS qdf_list_peek_front(qdf_list_t *l, qdf_list_node_t **n) { *n = l->head; return *n ? 0 : QDF_STATUS_E_FAILURE; }
static QDF_STATUS qdf_list_peek_next(qdf_list_t *l, qdf_list_node_t *c, qdf_list_node_t **n) { *n = c->next; return *n ? 0 : QDF_STATUS_E_FAILURE; }
static QDF_STATUS qdf_list_remove_front(qdf_list_t *l, qdf_list_node_t **n) { if (!l->head) return QDF_STATUS_E_FAILURE; *n = l->head; l->head = l->head->next; l->n--; return 0; }
#define qdf_is_macaddr_equal(a, b) (!memcmp(a, b, 6))
static bool qdf_is_macaddr_zero(struct qdf_mac_addr *a) { static uint8_t z[6]; return !memcmp(a, z, 6); }
#define is_multi_link_roam(r) 0
#define util_scan_free_cache_entry(e) do { free((e)->raw_frame.ptr); free(e); } while (0)
static int nontx_len, no_parse, no_ssid, no_net; static uint8_t frame[300]; static const uint8_t NONTX[6] = {2, 2, 2, 2, 2, 2};
static qdf_list_t *util_scan_unpack_beacon_frame(void *pd, uint8_t *f, uint32_t n, int st, void *rx) {
    qdf_list_t *l = calloc(1, sizeof(*l)); struct scan_cache_node *a = calloc(1, sizeof(*a)), *b = calloc(1, sizeof(*b));
    a->entry = calloc(1, sizeof(*a->entry)); b->entry = calloc(1, sizeof(*b->entry));
    if (!no_net) memcpy(&a->entry->bssid, NONTX, 6); a->entry->raw_frame.ptr = box(frame, nontx_len); a->entry->raw_frame.len = nontx_len;
    b->entry->raw_frame.ptr = box(frame, 40); a->node.next = &b->node; l->head = &a->node; l->n = 2; return l; }
static QDF_STATUS sir_parse_beacon_ie(void *m, tpSirProbeRespBeacon b, uint8_t *p, uint32_t n) { parsed = n; touch(p, n); if (no_parse) return QDF_STATUS_E_FAILURE; b->ssidPresent = !no_ssid; return 0; }
static QDF_STATUS sir_convert_probe_frame2_struct(void *m, uint8_t *p, uint32_t n, tpSirProbeRespBeacon b) { parsed = n; touch(p, n); if (n <= 12 || no_parse) return QDF_STATUS_E_FAILURE; b->ssidPresent = !no_ssid; return 0; }
#define sir_parse_bcn_fixed_fields(m, b, p) (touch(p, 12), fixed++)
''' + gen + f'#define BSSID_ARG {", &r->bssid" if six else ""}\n' + r'''
/* the beacon is the last thing in the buffer, so a read behind it is seen */
static struct roam_offload_synch_ind *ind(int len, int beacon, const uint8_t *bssid) { struct roam_offload_synch_ind h = { .beaconProbeRespOffset = sizeof(h), .beaconProbeRespLength = len, .isBeacon = beacon }, *r;
    memcpy(&h.bssid, bssid, 6); r = malloc(sizeof(h) + len); *r = h; memcpy(r + 1, frame, len); return r; }
static void bcn(int len, int nlen, int beacon, int want, int plen, int ielen) { struct mac_context m = {0}; tSirProbeRespBeacon b = {0}; uint8_t *ie = NULL; uint32_t n = 0; static const uint8_t TX[6] = {1, 1, 1, 1, 1, 1};
    for (int i = 0; i < 300; i++) frame[i] = i; memcpy(frame + 16, TX, 6); nontx_len = nlen; struct roam_offload_synch_ind *r = ind(len, beacon, nlen ? NONTX : TX);
    int e = lim_roam_gen_beacon_descr(&m, r, &b, &ie, &n BSSID_ARG); CHECK(e == want); if (nlen) CHECK(frees == 3); /* two entries and the list */ if (e) return;
    CHECK(parsed == plen && n == ielen && fixed == beacon); if (n) CHECK(!memcmp(ie, frame + 36, n)); }
int main(void) {
    T("valid: probe response", bcn(200, 0, 0, 0, 176, 164););
    T("beacon: only the elements are parsed", bcn(200, 0, 1, 0, 164, 164););
    T("valid: non-transmitted probe response", bcn(200, 120, 0, 0, 96, 84););
    T("non-transmitted beacon: only the elements are parsed", bcn(200, 120, 1, 0, 84, 84););
    T("unreadable non-transmitted beacon is refused", no_parse = 1; bcn(200, 120, 1, QDF_STATUS_E_FAILURE, 0, 0););
    T("unreadable non-transmitted probe response is refused", no_parse = 1; bcn(200, 120, 0, QDF_STATUS_E_FAILURE, 0, 0););
    T("non-transmitted beacon without a name is refused", no_ssid = 1; bcn(200, 120, 1, QDF_STATUS_E_FAILURE, 0, 0););
    T("network that is not in the beacon is refused", no_net = 1; bcn(200, 120, 1, QDF_STATUS_E_FAILURE, 0, 0););
    T("no memory for the elements: refused and the list is freed", fail_malloc = 1; bcn(200, 120, 1, QDF_STATUS_E_FAILURE, 0, 0););
    return !!bad; }
''')
