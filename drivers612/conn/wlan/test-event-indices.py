#!/usr/bin/env python3
"""An index out of an event or a loop stays inside of the array it is used for.

Runs the real functions of the source with address sanitizer:
- the per chain RSSI records of a stats event, whose count and content can differ,
- the pdev id of an HTT stats message,
- the number of radios and the phy id of the service ready event,
- the hold counters of a new adapter.
Then the same with planted mistakes, each of them has to be found.
Usage: test-event-indices.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    m = re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\s*\{\n.*?^\}\n", text, re.M | re.S)
    assert m, name
    return m.group()


loop = re.findall(r"\tfor \(i = 0; i < NET_DEV_HOLD_ID_MAX; i\+\+\)\n\t\tqdf_atomic_init\([^;]*\);\n", (S / "qcacld-3.0/core/hdd/src/wlan_hdd_main.c").read_text(errors="replace"))
assert len(loop) == 1
functions = "\n".join([
    fn("qcacld-3.0/components/wmi/src/wmi_unified_mc_cp_stats_tlv.c", "extract_per_chain_rssi_stats_tlv"),
    fn("qca-wifi-host-cmn/dp/wifi3.0/dp_htt.c", "dp_process_htt_stat_msg"),
    fn("qca-wifi-host-cmn/target_if/init_deinit/src/init_cmd_api.c", "init_deinit_derive_band_to_mac_param"),
    "static void new_adapter(struct hdd_adapter *adapter)\n{\n\tint i;\n\n" + loop[0] + "}\n"])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NULL_VALUE, QDF_STATUS_E_INVAL };
#define NONE(...) do { } while (0)
#define wmi_err NONE
#define dp_htt_err NONE
#define target_if_err NONE
#define target_if_debug NONE
#define QDF_TRACE NONE
#define qdf_mem_copy memcpy
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free free
#define qdf_min(a, b) ((a) < (b) ? (a) : (b))
static int controls, failures;
static void check(bool ok, const char *what) { controls++; if (!ok) { failures++; printf("FAIL %s\n", what); } }

/* RSSI records */
#define WMI_TLV_HDR_SIZE 4
#define WLAN_UMAC_PDEV_MAX_VDEVS 6
typedef struct wmi_unified *wmi_unified_t;
typedef struct { uint32_t tlv_header, vdev_id; int32_t rssi_avg_beacon[4], rssi_avg_data[4]; uint32_t peer_macaddr[2]; } wmi_rssi_stats;
typedef struct { uint32_t tlv_header, num_per_chain_rssi_stats; } wmi_per_chain_rssi_stats;
struct wmi_host_per_chain_rssi_stats { uint32_t vdev_id; int32_t rssi_avg_beacon[4], rssi_avg_data[4]; uint32_t peer_macaddr[2]; };
typedef struct { wmi_per_chain_rssi_stats *chain_stats; uint32_t num_chain_stats; wmi_rssi_stats *rssi_stats; uint32_t num_rssi_stats; } WMI_UPDATE_STATS_EVENTID_param_tlvs;

/* HTT stats */
enum { MAX_PDEV_CNT = 1, HTT_PID_BIT_MASK = 3, HTT_T2H_EXT_STATS_TLV_START_OFFSET = 3, DBG_STATS_COOKIE_HTT_DBGFS = 1 << 8, DBG_SYSFS_STATS_COOKIE = 1 << 9,
	DBG_STATS_COOKIE_DP_STATS = 1 << 10, DP_EXT_MSG_LENGTH = 2048, HTT_TLV_HDR_LEN = 4, HTT_STATS_PEER_DETAILS_TAG = 100, HTT_STATS_PEER_STATS_CMN_TAG };
#define HTT_T2H_EXT_STATS_CONF_TLV_LENGTH_GET(w) (w)
#define HTT_STATS_TLV_TAG_GET(w) ((w) & 0xfff)
#define HTT_STATS_TLV_LENGTH_GET(w) ((w) >> 12)
typedef uint32_t htt_tlv_tag_t;
typedef struct nbuf { struct nbuf *next; uint32_t data[6]; } *qdf_nbuf_t;
struct dp_pdev { int id, seen; };
struct dp_soc { struct dp_pdev *pdev_list[MAX_PDEV_CNT]; };
struct htt_stats_context { struct nbuf *msg; uint32_t msg_len; };
static int nbufs;
static qdf_nbuf_t qdf_nbuf_queue_remove(struct nbuf **q) { struct nbuf *n = *q; if (n) *q = n->next; return n; }
#define qdf_nbuf_data(n) ((n)->data)
static void qdf_nbuf_free(qdf_nbuf_t n) { nbufs--; free(n); }
#define dp_send_htt_stat_resp(h, s, m) QDF_STATUS_E_INVAL
#define dp_htt_stats_dbgfs_send_msg(p, w, l) ((p)->seen++)
#define dp_htt_stats_sysfs_update_config(p) ((p)->seen++)
#define dp_htt_stats_sysfs_set_event(s, w) NONE()
#define dp_htt_stats_copy_tag(p, t, s) ((p)->seen++)
#define dp_htt_stats_print_tag(p, t, s) ((p)->seen++)
#define dp_peer_update_inactive_time(p, t, s) ((p)->seen++)

/* radios */
enum { WMI_HOST_WLAN_2G_CAPABILITY = 1, WMI_HOST_WLAN_5G_CAPABILITY = 2, WMI_HOST_MAX_PDEV = 3, PSOC_MAX_PHY_REG_CAP = 3, PSOC_MAX_MAC_PHY_CAP = 5 };
struct wlan_objmgr_psoc { int x; } psoc0;
struct wlan_psoc_host_mac_phy_caps { uint32_t supported_bands, pdev_id, phy_id; };
struct wlan_psoc_host_hal_reg_capabilities_ext { uint32_t low_2ghz_chan, high_2ghz_chan, low_5ghz_chan, high_5ghz_chan; } *regs;
struct target_psoc_info { uint8_t radios; struct wlan_psoc_host_mac_phy_caps caps[PSOC_MAX_MAC_PHY_CAP]; };
struct wmi_host_pdev_band_to_mac { uint32_t pdev_id, start_freq, end_freq; };
struct wmi_init_cmd_param { uint32_t num_band_to_mac; struct wmi_host_pdev_band_to_mac band_to_mac[WMI_HOST_MAX_PDEV]; };
#define ucfg_reg_get_hal_reg_cap(p) (regs)
#define target_psoc_get_mac_phy_cap(t) ((t)->caps)
#define target_psoc_get_num_radios(t) ((t)->radios)
#define is_num_band_to_mac_required(t) true

/* hold counters */
enum { NET_DEV_HOLD_ID_MAX = 7 };
typedef int qdf_atomic_t;
#define qdf_atomic_init(a) (*(a) = 0)
struct hdd_adapter { qdf_atomic_t net_dev_hold_ref_count[NET_DEV_HOLD_ID_MAX]; int next; };
@FUNCTIONS@
static void rssi(void)
{
	size_t fixed = sizeof(wmi_per_chain_rssi_stats), n = fixed + 4 + 2 * sizeof(wmi_rssi_stats);
	uint8_t *event = calloc(1, n); wmi_per_chain_rssi_stats *c = (void *)event; wmi_rssi_stats *r = (void *)(event + fixed + 4);
	WMI_UPDATE_STATS_EVENTID_param_tlvs p = { c, 1, r, 2 }; struct wmi_host_per_chain_rssi_stats o; int i;

	c->num_per_chain_rssi_stats = 5; r[0].vdev_id = 1; r[1].vdev_id = 2; r[1].rssi_avg_beacon[3] = -40; r[1].rssi_avg_data[0] = -50; r[1].peer_macaddr[1] = 9;
	check(!extract_per_chain_rssi_stats_tlv(NULL, &p, 0, &o) && o.vdev_id == 1, "RSSI: the first record");
	check(!extract_per_chain_rssi_stats_tlv(NULL, &p, 1, &o) && o.vdev_id == 2 && o.rssi_avg_beacon[3] == -40 && o.rssi_avg_data[0] == -50 && o.peer_macaddr[1] == 9, "RSSI: the last record");
	for (i = 2; i < 5; i++) check(extract_per_chain_rssi_stats_tlv(NULL, &p, i, &o), "RSSI: a record which is only counted");
	r[0].vdev_id = 6; check(extract_per_chain_rssi_stats_tlv(NULL, &p, 0, &o), "RSSI: unknown vdev");
	p.rssi_stats = NULL; check(extract_per_chain_rssi_stats_tlv(NULL, &p, 0, &o), "RSSI: no records");
	free(event);
}
static void message(struct htt_stats_context *h, uint32_t word)
{
	struct nbuf *n = calloc(1, sizeof(*n)), **q = &h->msg;

	n->data[2] = word; n->data[3] = 8; n->data[4] = 4 << 12 | 5; nbufs++;
	while (*q) q = &(*q)->next;
	*q = n;
}
static void htt(void)
{
	static struct dp_soc soc, empty; struct dp_pdev pdev = { 0 }; struct htt_stats_context h = { 0 }; int i, kinds[] = { 0, DBG_STATS_COOKIE_HTT_DBGFS, DBG_SYSFS_STATS_COOKIE, DBG_STATS_COOKIE_DP_STATS };

	soc.pdev_list[0] = &pdev;
	message(&h, 0); dp_process_htt_stat_msg(&h, &soc); check(pdev.seen == 1 && !nbufs, "HTT: a message of the pdev");
	for (i = 1; i < 16; i++) message(&h, kinds[i / 4] | i % 4);
	pdev.seen = 0; dp_process_htt_stat_msg(&h, &soc); check(pdev.seen == 4 && !nbufs && !h.msg, "HTT: only the messages of the pdev are used");
	message(&h, 0); message(&h, DBG_STATS_COOKIE_HTT_DBGFS); dp_process_htt_stat_msg(&h, &empty); check(!nbufs && !h.msg, "HTT: the pdev is gone");
}
static void radios(void)
{
	struct target_psoc_info *t = calloc(1, sizeof(*t)); struct wmi_init_cmd_param *p; int i, n, band, phy;

	for (n = 0; n <= PSOC_MAX_MAC_PHY_CAP; n++) for (band = 1; band < 4; band++) for (phy = 0; phy < 6; phy++) {
		p = calloc(1, sizeof(*p)); regs = calloc(PSOC_MAX_PHY_REG_CAP, sizeof(*regs)); t->radios = n;
		for (i = 0; i < 3; i++) regs[i] = (struct wlan_psoc_host_hal_reg_capabilities_ext) { 2400 + i, 2500 + i, 5100 + i, 5900 + i };
		for (i = 0; i < PSOC_MAX_MAC_PHY_CAP; i++) t->caps[i] = (struct wlan_psoc_host_mac_phy_caps) { band, i, phy == 5 ? 200 : phy };
		init_deinit_derive_band_to_mac_param(&psoc0, t, p);
		check(p->num_band_to_mac == qdf_min(n, 3), "radios: the number for the firmware");
		for (i = 0; i < qdf_min(n, 3); i++) {
			bool cut = band != 3 && phy == i;

			check(p->band_to_mac[i].pdev_id == i && p->band_to_mac[i].start_freq == (band == 2 ? 5100 : 2400) + i && p->band_to_mac[i].end_freq == (band == 1 ? 2500 : 5900) + i, "radios: the range");
			check(n < 1 || band != 1 || !regs[i].low_5ghz_chan == cut, "radios: 5 GHz is cleared for a 2 GHz phy");
			check(n < 1 || band != 2 || !regs[i].low_2ghz_chan == cut, "radios: 2 GHz is cleared for a 5 GHz phy");
		}
		free(p); free(regs);
	}
	free(t);
}
static void holds(void)
{
	struct hdd_adapter a; int i;

	memset(&a, 0x55, sizeof(a)); new_adapter(&a);
	for (i = 0; i < NET_DEV_HOLD_ID_MAX; i++) check(!a.net_dev_hold_ref_count[i], "holds: every counter starts at 0");
	check(a.next == 0x55555555, "holds: nothing behind them is written");
}
int main(void)
{
	setbuf(stdout, NULL);
	rssi(); htt(); radios(); holds();
	printf("SUMMARY controls=%d failures=%d\n", controls, failures);
	return !!failures;
}
'''


def run(text, name, folder):
    c = Path(folder) / (name + ".c"); exe = c.with_suffix("")
    c.write_text(HARNESS.replace("@FUNCTIONS@", text))
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w", "-o", exe, c], capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr[:3000]
    try:
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    return r.returncode, r.stdout + r.stderr[:2500]


mistakes = {
    "count of the event": ("index >= param_buf->num_rssi_stats", "index >= param_buf->chain_stats->num_per_chain_rssi_stats"),
    "one record too many": ("index >= param_buf->num_rssi_stats", "index > param_buf->num_rssi_stats"),
    "no records": ("!param_buf->rssi_stats || ", ""),
    "one pdev too many": ("pdev_id < MAX_PDEV_CNT", "pdev_id <= MAX_PDEV_CNT"),
    "missing pdev": ("\t\tif (!pdev) {\n", "\t\tif (pdev_id) {\n"),
    "message not released": ('stats message", pdev_id);\n\t\t\tqdf_nbuf_free(htt_msg);\n', 'stats message", pdev_id);\n'),
    "rest of the messages dropped": ('stats message", pdev_id);\n\t\t\tqdf_nbuf_free(htt_msg);\n\t\t\tcontinue;\n', 'stats message", pdev_id);\n\t\t\tqdf_nbuf_free(htt_msg);\n\t\t\treturn;\n'),
    "one radio too many": ("num_radios > WMI_HOST_MAX_PDEV", "num_radios > WMI_HOST_MAX_PDEV + 1"),
    "all radios in the loop": ("i < num_radios;", "i < target_psoc_get_num_radios(tgt_hdl);"),
    "all radios for the firmware": ("init_param->num_band_to_mac = num_radios;", "init_param->num_band_to_mac = target_psoc_get_num_radios(tgt_hdl);"),
    "phy id of a 2 GHz radio": ("if (mac_phy_cap->phy_id < PSOC_MAX_PHY_REG_CAP) {\n\t\t\t\treg_cap[mac_phy_cap->phy_id].low_5", "if (1) {\n\t\t\t\treg_cap[mac_phy_cap->phy_id].low_5"),
    "phy id of a 5 GHz radio": ("if (mac_phy_cap->phy_id < PSOC_MAX_PHY_REG_CAP) {\n\t\t\t\treg_cap[mac_phy_cap->phy_id].low_2", "if (1) {\n\t\t\t\treg_cap[mac_phy_cap->phy_id].low_2"),
    "one hold counter": ("net_dev_hold_ref_count[i]", "net_dev_hold_ref_count[0]"),
}
with tempfile.TemporaryDirectory() as folder:
    code, out = run(functions, "real", folder)
    print(out.strip())
    if code != 0:
        sys.exit("FAILED: the source")
    for name, (old, new) in mistakes.items():
        assert functions.count(old) == 1, f"mistake cannot be planted: {name}"
    with ThreadPoolExecutor(6) as pool:
        results = dict(zip(mistakes, pool.map(lambda x: run(functions.replace(*x[1]), f"m{x[0]}", folder), enumerate(mistakes.values()))))
    for name, (code, out) in results.items():
        if code is None:
            sys.exit(f"FAILED: does not compile with: {name}\n{out}")
        if code == 0:
            sys.exit(f"FAILED: not found: {name}")
    print(f"{len(mistakes)} planted mistakes found\nok")
