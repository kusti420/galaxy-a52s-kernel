"""test-scan-lengths.py ROOT: ESP and WAPI elements of a scan entry at their exact size. Red without cmn-0903.
ROOT holds qcacld-3.0 and qca-wifi-host-cmn: the patched work folder, or drivers/staging of the 5.4 kernel."""
import sys
from pathlib import Path
from lenhost import *
C = Path(sys.argv[1])/'qca-wifi-host-cmn'
S = C/'umac/mlme/connection_mgr/core/src/wlan_cm_bss_scoring.c'; I = C/'umac/cmn_services/cmn_defs/inc/wlan_cmn_ieee80211.h'
run(struct(I, 'ie_header') + struct(I, 'wlan_esp_info') + struct(I, 'wlan_esp_ie') + r'''
struct etp_params { uint32_t airtime_fraction, ba_window_size, data_ppdu_dur_target_us; };
enum phy_ch_width { CH_WIDTH_20MHZ };
#define mlme_debug NOLOG
#define WLAN_REG_IS_6GHZ_CHAN_FREQ(f) 0
#define CM_MAX_ESTIMATED_AIR_TIME_FRACTION 255
struct wlan_objmgr_psoc { int x; };
struct psoc_phy_config { int he_cap, vht_cap, vht_24G_cap, ht_cap, vdev_nss_24g, vdev_nss_5g; };
struct scan_cache_entry { struct { void *hecap, *vhtcap, *htcap; uint8_t *esp; } ie_list; struct { int chan_freq; } channel; int nss, air_time_fraction, qbss_chan_load, rssi_raw; };
#define util_scan_entry_esp_info(e) ((e)->ie_list.esp)
#define cm_get_sta_nss(...) 1
#define cm_calculate_bandwidth(...) CH_WIDTH_20MHZ
#define cm_etp_get_ba_win_size_from_esp(v) (1000 + (v))
static struct etp_params got;
#define cm_calculate_etp(p, e, etp, ...) (got = *(etp), 1)
''' + fn(S, 'cm_calculate_etp_score') + r'''
struct wlan_crypto_params { int auth, akm, ucastcipherset, mcast; };
#define WLAN_CRYPTO_AUTH_WAPI 1
#define WLAN_CRYPTO_WAPI_IE_LEN 20
#define WAPI_VERSION 1
#define LE_READ_2(p) ((uint16_t)((p)[0] | (p)[1] << 8))
#define SET_AUTHMODE(p, v) ((p)->auth = (v))
#define SET_KEY_MGMT(p, v) ((p)->akm |= 1 << (v))
#define SET_UCAST_CIPHER(p, v) ((p)->ucastcipherset |= 1 << (v))
#define SET_MCAST_CIPHER(p, v) ((p)->mcast |= 1 << (v))
static int32_t suite(const uint8_t *f) { return f[0] == 0 && f[1] == 0x14 && f[2] == 0x72 ? f[3] : -1; }
#define wlan_crypto_wapi_keymgmt suite
#define wlan_crypto_wapi_suite_to_cipher suite
''' + fn(C/'umac/cmn_services/crypto/src/wlan_crypto_global_api.c', 'wlan_crypto_wapiie_check') + r'''
static void esp(int len, int ba, int dur) {
    /* BK, BE, VI, VO; the window is the top 3 bits, the duration the third byte */
    uint8_t ie[] = {255, len, 11, 0x40, 50, 7, 0xa1, 60, 9, 0x62, 70, 8, 0x83, 80, 6};
    struct scan_cache_entry e = { .air_time_fraction = 60 }; struct psoc_phy_config c = {0};
    e.ie_list.esp = box(ie, len + 2); cm_calculate_etp_score(NULL, &e, &c);
    CHECK(got.airtime_fraction == 60 && got.ba_window_size == ba && got.data_ppdu_dur_target_us == dur);
}
#define S 0, 0x14, 0x72, 1
#define WAPI(want, m, ...) do { uint8_t ie[] = {68, 0, __VA_ARGS__}; ie[1] = sizeof(ie) - 2; struct wlan_crypto_params p = {0}; \
    int r = wlan_crypto_wapiie_check(&p, box(ie, sizeof(ie))); CHECK(r == want); if (!r) CHECK(p.mcast == m && p.ucastcipherset == 2 && p.akm == 2); } while (0)
int main(void) {
    T("valid: ESP with all four records", esp(13, 1005, 450););
    T("valid: ESP with BK and BE", esp(7, 1005, 450););
    T("ESP with one record keeps the defaults", esp(4, 32, 5000););
    T("ESP cut inside the second record", esp(6, 32, 5000););
    T("valid: WAPI one suite each, capabilities", WAPI(0, 2, 1, 0, 1, 0, S, 1, 0, S, S, 0, 0););
    T("valid: WAPI two AKM suites, no capabilities", WAPI(0, 2, 1, 0, 2, 0, S, S, 1, 0, S, S););
    T("WAPI multicast suite cut to 2 bytes", WAPI(1, 0, 1, 0, 2, 0, S, S, 1, 0, S, 0, 0x14););
    T("WAPI multicast suite cut to 3 bytes", WAPI(1, 0, 1, 0, 2, 0, S, S, 1, 0, S, 0, 0x14, 0x72););
    T("WAPI unicast count past the end", WAPI(1, 0, 1, 0, 1, 0, S, 9, 0, S, S, 0, 0););
    return !!bad; }
''')
