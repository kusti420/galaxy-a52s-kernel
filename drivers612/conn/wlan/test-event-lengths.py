#!/usr/bin/env python3
"""Lengths and addresses of received data are checked before the data is used.

Runs the real functions of the source with address sanitizer, every buffer has exactly the size of its data:
- the frame length of a roam event, only for the reason which carries a frame,
- the number of roam scan channels which is reported to the readers of the list,
- the attributes of a P2P element,
- auth and assoc requests to an access point: destination and BSSID are the same.
Then the same with planted mistakes, each of them has to be found.
Usage: test-event-lengths.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qcacld-3.0"
LIM = "core/mac/src/pe/lim/"


def fn(path, name, need=True):
    text = (S / path).read_text(errors="replace")
    m = re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert m or not need, name
    return m.group() if m else ""


def part(path, name, start, end):
    """the checks of a long function between two of its lines"""
    body = fn(path, name)
    assert body.count(start) == 1 and body.count(end) == 1, name
    return body[body.index(start):body.index(end)]


WMI = "components/wmi/src/wmi_unified_roam_tlv.c"
P2P = "components/p2p/"
public = (S / P2P / "dispatcher/inc/wlan_p2p_public_struct.h").read_text()
defines = "".join(re.findall(r"^#define (?:HEADER_LEN_P2P_IE|OUI_SIZE_P2P|P2P_1X1_\w+|MAX_CONFIG_METHODS_LEN|"
                             r"DEVICE_CATEGORY_MAX_LEN) .*\n", public, re.M))
defines += re.search(r"^enum p2p_attr_id \{.*?^\};\n", public, re.M | re.S).group()
functions = "\n".join([
    fn(WMI, "extract_roam_event_tlv"), fn(WMI, "extract_roam_scan_chan_list_tlv"),
    fn(P2P + "core/src/wlan_p2p_main.c", "p2p_check_oui_and_force_1x1"),
    fn(LIM + "lim_utils.c", "lim_mismatch_bssid_da", need=False),
    "static int assoc_request(tpSirMacMgmtHdr hdr, struct pe_session *session)\n{\n\tint mac_ctx = 0, sub_type = 0;\n"
    + part(LIM + "lim_process_assoc_req_frame.c", "lim_process_assoc_req_frame",
           "\tif (false == lim_chk_sa_da(", "\t/* Allocate memory for the Assoc Request frame */").replace("return;", "return 0;")
    + "\treturn 1;\n}\n",
    "static int auth_request(tpSirMacMgmtHdr mac_hdr, struct pe_session *pe_session)\n{\n"
    + part(LIM + "lim_process_auth_frame.c", "lim_process_auth_frame",
           "\tif (IEEE80211_IS_MULTICAST(mac_hdr->sa)) {", "\tcurr_seq_num = (").replace("return;", "return 0;")
    + "\treturn 1;\n}\n"])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE = 16, QDF_STATUS_E_NOMEM = 2 };
enum { WLAN_MAX_VDEVS = 6, CM_CFG_VALID_CHANNEL_LIST_LEN = 100, WLAN_MAX_IE_LEN = 255, QDF_MAC_ADDR_SIZE = 6, ETH_ALEN = 6 };
enum roam_reason { ROAM_REASON_INVALID, ROAM_REASON_BMISS = 2, ROAM_REASON_HO_FAILED = 5, ROAM_REASON_DEAUTH = 9 };
enum { WMI_ROAM_REASON_INVALID };
typedef void *wmi_unified_t;
typedef struct { uint32_t vdev_id, reason, rssi, notif, notif_params, notif_params1; } wmi_roam_event_fixed_param;
typedef struct { uint32_t num_vdev_mac_entries; } wmi_pdev_hw_mode_transition_event_fixed_param;
struct cm_hw_mode_trans_ind { int x; };
typedef struct {
	wmi_roam_event_fixed_param *fixed_param;
	wmi_pdev_hw_mode_transition_event_fixed_param *hw_mode_transition_fixed_param;
	uint32_t num_wmi_pdev_set_hw_mode_response_vdev_mac_mapping; void *wmi_pdev_set_hw_mode_response_vdev_mac_mapping;
	uint8_t *deauth_disassoc_frame; uint32_t num_deauth_disassoc_frame;
} WMI_ROAM_EVENTID_param_tlvs;
struct roam_offload_roam_event {
	uint8_t vdev_id; int reason; uint32_t rssi; int notif; uint32_t notif_params, notif_params1;
	struct cm_hw_mode_trans_ind *hw_mode_trans_ind; uint8_t *deauth_disassoc_frame;
};
typedef struct { uint32_t vdev_id, command_response; } wmi_roam_scan_channel_list_event_fixed_param;
typedef struct {
	wmi_roam_scan_channel_list_event_fixed_param *fixed_param; uint32_t *channel_list, num_channel_list;
} WMI_ROAM_SCAN_CHANNEL_LIST_EVENTID_param_tlvs;
struct cm_roam_scan_ch_resp { uint32_t vdev_id, num_channels, command_resp; uint32_t *chan_list; };
typedef uint8_t tSirMacAddr[6];
typedef struct { tSirMacAddr da, sa, bssId; } *tpSirMacMgmtHdr;
struct pe_session { bool ap; };
#define LIM_IS_AP_ROLE(s) ((s)->ap)
#define IEEE80211_IS_MULTICAST(a) (((uint8_t *)(a))[0] & 1)
#define lim_chk_sa_da(c, h, s, t) (memcmp((h)->sa, (h)->da, 6) != 0)
#define NONE(...) do { } while (0)
#define wmi_debug NONE
#define wmi_err NONE
#define wmi_err_rl NONE
#define p2p_debug NONE
#define p2p_err NONE
#define pe_err NONE
#define pe_debug NONE
#define wlan_roam_debug_log NONE
#define DPTRACE NONE
#define wmi_extract_pdev_hw_mode_trans_ind NONE
#define wmi_convert_fw_reason_to_cm_reason(r) (r)
#define wmi_convert_fw_notif_to_cm_notif(n) (n)
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_cmp memcmp
#define LE_READ_2(p) ((uint16_t)(((const uint8_t *)(p))[0] | ((const uint8_t *)(p))[1] << 8))
#define p2p_get_p2pie_ptr(ie, len) (ie)
@DEFINES@
@FUNCTIONS@
static int controls, failures;
static void check(bool ok, const char *what) { controls++; if (!ok) { failures++; printf("FAIL %s\n", what); } }
static void *copy(const void *p, size_t n) { void *q = malloc(n); memcpy(q, p, n); return q; }

/* like the disconnect which takes the elements out of the frame */
static void roam_event(int reason, uint32_t length, uint32_t frame_len, bool ok)
{
	wmi_roam_event_fixed_param f = { 1, reason, 40, 3, 7, length };
	WMI_ROAM_EVENTID_param_tlvs p = { &f };
	struct roam_offload_roam_event e = { 0 };
	uint8_t frame[64], *got; uint32_t i;

	for (i = 0; i < sizeof(frame); i++) frame[i] = i;
	p.deauth_disassoc_frame = frame_len ? copy(frame, frame_len) : NULL; p.num_deauth_disassoc_frame = frame_len;
	check(!extract_roam_event_tlv(NULL, &p, 0, &e) == ok, "roam event: a good one is taken, a too long frame refused");
	if (ok)
		check(e.vdev_id == 1 && e.reason == reason && e.rssi == 40 && e.notif == 3 && e.notif_params == 7 &&
		      e.notif_params1 == length, "roam event: the values are the ones of the firmware");
	if (ok && reason == ROAM_REASON_DEAUTH && length) {
		got = copy(e.deauth_disassoc_frame, length);
		check(!memcmp(got, frame, length), "roam event: the frame arrives");
		free(got);
	}
	free(p.deauth_disassoc_frame);
}

static void channels(uint32_t n)
{
	wmi_roam_scan_channel_list_event_fixed_param f = { 2, 1 };
	WMI_ROAM_SCAN_CHANNEL_LIST_EVENTID_param_tlvs p = { &f, malloc(n * 4 + 1), n };
	struct cm_roam_scan_ch_resp *r = NULL; uint32_t i, bad = 0;

	for (i = 0; i < n; i++) p.channel_list[i] = 5000 + i;
	check(!extract_roam_scan_chan_list_tlv(NULL, (void *)&p, 0, &r) && r, "channel list: taken");
	check(r->num_channels == (n < 100 ? n : 100) && r->vdev_id == 2 && r->command_resp == 1, "channel list: the count");
	for (i = 0; i < r->num_channels; i++) bad += r->chan_list[i] != 5000 + i;
	check(!bad, "channel list: the channels");
	free(r); free(p.channel_list);
}

static bool p2p(const char *attributes, int n)
{
	uint8_t *ie = malloc(6 + n); bool r;

	memcpy(ie, "\xdd\x00\x50\x6f\x9a\x09", 6); ie[1] = 4 + n; memcpy(ie + 6, attributes, n);
	r = p2p_check_oui_and_force_1x1(ie, 6 + n);
	free(ie);
	return r;
}
#define P2PIE(s) p2p(s, sizeof(s) - 1)
#define CAPABILITY "\x02\x02\x00\x25\x00"
#define DEVICE "\x0d\x11\x00" "\x02\x11\x22\x33\x44\x55" "\x01\x88" "\x00"

int main(void)
{
	struct pe_session ap = { true }, sta = { false };
	typeof(*(tpSirMacMgmtHdr)0) same = { "\x02\0\0\0\0\x01", "\x02\0\0\0\0\x0a", "\x02\0\0\0\0\x01" }, other = same;

	setbuf(stdout, NULL);
	roam_event(ROAM_REASON_DEAUTH, 0, 0, true);
	roam_event(ROAM_REASON_DEAUTH, 26, 26, true);
	roam_event(ROAM_REASON_DEAUTH, 26, 28, true);
	roam_event(ROAM_REASON_BMISS, 0, 0, true);
	roam_event(ROAM_REASON_HO_FAILED, 0xbbaa, 0, true);
	roam_event(ROAM_REASON_DEAUTH, 27, 26, false);
	roam_event(ROAM_REASON_DEAUTH, 26, 0, false);
	roam_event(ROAM_REASON_DEAUTH, 0x10001a, 26, false);
	channels(0); channels(1); channels(99); channels(100); channels(101); channels(200);
	check(P2PIE(CAPABILITY DEVICE "\x00\x50\xf2\x04" "\0\0\0\0"), "P2P: the device is found behind another attribute");
	check(P2PIE(DEVICE "\x00\x50\xf2\x04" "\0\0\0\0" CAPABILITY), "P2P: the device is found in front of another attribute");
	check(!P2PIE(CAPABILITY DEVICE "\x00\x50\xf2\x05" "\0\0\0\0"), "P2P: another device");
	check(!P2PIE(CAPABILITY), "P2P: only the capability");
	check(!P2PIE(CAPABILITY "\x02"), "P2P: one byte is left");
	check(!P2PIE(CAPABILITY "\x02\x01"), "P2P: two bytes are left");
	check(!P2PIE("\x02\x05\x00\x25\x00"), "P2P: the length counts the header");
	check(!P2PIE(CAPABILITY "\x02\x01\x00"), "P2P: a header without its data");
	memcpy(other.da, "\x02\0\0\0\0\x02", 6);
	check(auth_request(&same, &ap) && assoc_request(&same, &ap), "requests to the own address are taken");
	check(!auth_request(&other, &ap), "auth request to another address");
	check(!assoc_request(&other, &ap), "assoc request to another address");
	check(auth_request(&other, &sta), "a station is not affected");
	printf("SUMMARY controls=%d failures=%d\n", controls, failures);
	return failures != 0;
}
'''


def run(code):
    with tempfile.TemporaryDirectory() as t:
        source = HARNESS.replace("@DEFINES@", defines).replace("@FUNCTIONS@", code)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        "-x", "c", "-", "-o", t + "/t"], input=source, text=True, check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    ran = "SUMMARY controls=" in p.stdout or "Sanitizer" in p.stderr or "runtime error" in p.stderr
    assert ran and (p.returncode or not p.stderr), p.stdout + p.stderr
    return p.returncode, p.stdout + "".join(re.findall(r"^(?:SUMMARY: \w+Sanitizer|.*runtime error).*\n", p.stderr, re.M))


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a length or an address is not checked")
mistakes = {
    "the frame length is not compared": ("param_buf->num_deauth_disassoc_frame) {", "0xffffffff) {"),
    "the length is compared for every reason": ("if (wmi_event->notif_params1 &&\n\t    roam_event->reason == ROAM_REASON_DEAUTH)",
                                                "if (wmi_event->notif_params1)"),
    "the count of the event is reported": ("data->num_channels = num_ch;", "data->num_channels = param_buf->num_channel_list;"),
    "the attribute header is not counted": ("3 + attr_len > rem_len", "attr_len > rem_len"),
    "an incomplete attribute header is read": ("while (rem_len >= 3)", "while (rem_len)"),
    "the destination is not compared": ("if (qdf_mem_cmp(hdr->bssId, hdr->da, sizeof(tSirMacAddr)))", "if (0)"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
