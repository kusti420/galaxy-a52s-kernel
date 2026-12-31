#!/usr/bin/env python3
"""A deauth ends the join attempt while the station waits for the (re)association response.

Runs the real lim_process_deauth_frame() and lim_perform_deauth() in the wait states, in the states which still have to
ignore a deauth and in the connected state. Then the same with planted mistakes, each of them has to be found.
Usage: test-deauth-assoc-wait.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, optional=False):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}[^\n;]*\n", text, re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


def run(functions):
    """every call and constant the model does not define does nothing or is just a distinct number"""
    code = re.sub(r"/\*.*?\*/|\"[^\"]*\"", "", functions, flags=re.S)
    known = set(re.findall(r"\w+", MODEL)) | {"NULL", "CHECK", "if", "for", "while", "switch", "return", "sizeof", "defined"}
    own = set(re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+(\w+)\([^;{]*\)\n\{", code, re.M))
    calls = sorted(set(re.findall(r"\b([A-Za-z_]\w*)\(", code)) - known - own)
    names = sorted(set(re.findall(r"\b(e[A-Z]\w+|[A-Z][A-Z0-9_]{3,})\b(?!\()", code + re.sub(r"\"[^\"]*\"", "", TAIL))) - known)
    names = [n for n in names if not re.fullmatch("E[A-Z]+", n)]   # errno.h
    stubs = "".join(f"#define {n}(...) 0\n" for n in calls)
    if names:
        stubs += "enum { stub_first = 1000, " + ", ".join(names) + " };\n"
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "t.c"
        c.write_text(MODEL + stubs + functions + TAIL)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        "-o", Path(t) / "t", c], check=True)
        p = subprocess.run([Path(t) / "t"], capture_output=True, text=True, env={"ASAN_OPTIONS": "detect_leaks=0"})
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout

L = "qcacld-3.0/core/mac/src/pe/lim/"
MODEL = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t tSirMacAddr[6];
typedef struct { uint8_t da[6], sa[6], bssId[6]; } *tpSirMacMgmtHdr;
typedef struct { int resultCode; uint16_t protStatusCode; uint8_t sessionId; } tLimMlmAssocCnf;
typedef struct { tSirMacAddr peerMacAddr; uint16_t aid; int deauthTrigger, reasonCode; } tLimMlmDeauthInd;
typedef struct { struct { void *gtk, *igtk; } sha384_ft_subelem; } *tpSirAssocRsp;
typedef struct { int staType; tSirMacAddr staAddr; bool sta_deletion_in_progress;
	struct { int mlmState, disassocReason, cleanupTrigger; } mlmStaContext; } *tpDphHashNode;
struct wlan_frame_hdr;
struct pe_session { int limMlmState, limPrevMlmState, limSmeState, role; uint8_t vdev_id, smeSessionId, peSessionId;
	uint8_t bssId[6], limReAssocbssId[6]; struct { int dphHashTable; } dph; void *pLimMlmJoinReq, *limAssocResponseData;
	bool recvd_deauth_while_roaming, fDeauthReceived; int deauth_disassoc_rc; };
struct mac_context { struct { unsigned deauthMsgCnt; } lim; void *psoc; bool pmf_offload;
	struct { struct { bool fatal_event_trigger; } gen; } *mlme_cfg; };
enum { eLIM_STA_ROLE = 1, eLIM_AP_ROLE, eLIM_ASSOC_FAIL_TIMER = 900, LIM_MLM_ASSOC_CNF };
static uint8_t ap[6] = {2, 1}, own_mac[6] = {2, 2}, old_ap[6] = {2, 3};
static struct { uint8_t da[6], sa[6], bssId[6]; } hdr;
static struct { int staType; tSirMacAddr staAddr; bool sta_deletion_in_progress;
	struct { int mlmState, disassocReason, cleanupTrigger; } mlmStaContext; } sta;
static struct { struct { bool fatal_event_trigger; } gen; } cfg;
static uint8_t body[2] = {15, 0};
static int cnf, cnf_code, ind, restored, reassoc_failed, preauth, timer_stopped, comeback_stopped, joinreq_freed, failures, checks;
#define WMA_GET_RX_MAC_HEADER(p) ((tpSirMacMgmtHdr)&hdr)
#define WMA_GET_RX_MPDU_DATA(p) body
#define WMA_GET_RX_PAYLOAD_LEN(p) 2
#define LIM_IS_STA_ROLE(s) ((s)->role == eLIM_STA_ROLE)
#define LIM_IS_AP_ROLE(s) ((s)->role == eLIM_AP_ROLE)
#define GET_LIM_SYSTEM_ROLE(s) ((s)->role)
#define lim_is_sb_disconnect_allowed(s) lim_is_sb_disconnect_allowed_fl(s, "", 0)
#define lim_validate_received_frame_a1_addr(...) true
#define sir_read_u16(p) (*(uint8_t *)(p))
#define IS_CURRENT_BSSID(m, a, s) (!memcmp(a, (s)->bssId, 6))
#define IS_REASSOC_BSSID(m, a, s) (!memcmp(a, (s)->limReAssocbssId, 6))
#define pe_find_session_by_bssid(...) NULL
#define lim_restore_pre_reassoc_state(...) (restored++)
#define lim_post_reassoc_failure(...) (reassoc_failed++)
#define lim_search_pre_auth_list(...) (preauth != 0)
#define lim_delete_pre_auth_node(...) (preauth = 0)
#define lim_stop_pmfcomeback_timer(...) (comeback_stopped++)
#define lim_deactivate_and_change_timer(m, t) (timer_stopped += (t) == eLIM_ASSOC_FAIL_TIMER)
#define dph_lookup_hash_entry(m, a, aid, t) ((tpDphHashNode)&sta)
#define qdf_mem_free(p) (joinreq_freed++, free(p))
#define qdf_mem_copy memcpy
#define lim_post_sme_message(m, id, p) post(id, p, LIM_MLM_ASSOC_CNF)
static void post(int id, void *p, int assoc_cnf)
{
	if (id == assoc_cnf) { cnf++; cnf_code = ((tLimMlmAssocCnf *)p)->resultCode; } else ind++;
}
void lim_perform_deauth(struct mac_context *, struct pe_session *, uint16_t, tSirMacAddr, int32_t);
"""
TAIL = r"""
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("line %d, %s: %s (cnf %d ind %d restored %d reassoc %d)\n", __LINE__, what, #x, cnf, ind, restored, reassoc_failed); } } while (0)
static const char *what;
static struct pe_session s;
static struct mac_context m;
static void rx(int mlm, int sme, const uint8_t *from, const uint8_t *bss)
{
	free(s.pLimMlmJoinReq);
	memset(&s, 0, sizeof(s)); memset(&sta, 0, sizeof(sta)); memset(&m, 0, sizeof(m)); m.mlme_cfg = (void *)&cfg;
	cnf = cnf_code = ind = restored = reassoc_failed = timer_stopped = comeback_stopped = joinreq_freed = 0; preauth = 1;
	s.role = eLIM_STA_ROLE; s.limMlmState = mlm; s.limSmeState = sme; s.limPrevMlmState = eLIM_MLM_AUTHENTICATED_STATE;
	s.pLimMlmJoinReq = malloc(8); memcpy(s.bssId, bss, 6); memcpy(s.limReAssocbssId, ap, 6);
	memcpy(hdr.sa, from, 6); memcpy(hdr.bssId, from, 6); memcpy(hdr.da, own_mac, 6);
	lim_process_deauth_frame(&m, (uint8_t *)&hdr, &s);
}
int main(void)
{
	static const int ignored[] = { eLIM_MLM_WT_JOIN_BEACON_STATE, eLIM_MLM_WT_ADD_STA_RSP_STATE, eLIM_MLM_IDLE_STATE,
				       eLIM_MLM_AUTHENTICATED_STATE, eLIM_MLM_WT_DEL_BSS_RSP_STATE };
	what = "assoc response awaited";
	rx(eLIM_MLM_WT_ASSOC_RSP_STATE, 7, ap, ap);
	CHECK(cnf == 1 && cnf_code == eSIR_SME_DEAUTH_WHILE_JOIN);
	CHECK(s.limMlmState == eLIM_MLM_AUTHENTICATED_STATE);
	CHECK(!preauth && timer_stopped == 1 && comeback_stopped == 1 && joinreq_freed == 1 && !s.pLimMlmJoinReq);
	what = "second deauth";
	lim_process_deauth_frame(&m, (uint8_t *)&hdr, &s);
	CHECK(cnf <= 1 && !ind);
	what = "assoc response awaited, deauth of another AP";
	rx(eLIM_MLM_WT_ASSOC_RSP_STATE, 7, old_ap, ap);
	CHECK(!cnf && !ind && s.limMlmState == eLIM_MLM_WT_ASSOC_RSP_STATE);
	what = "reassoc to the same AP";
	rx(eLIM_MLM_WT_REASSOC_RSP_STATE, eLIM_SME_WT_REASSOC_STATE, ap, ap);
	CHECK(restored + reassoc_failed == 1 && !cnf && !ind);
	what = "reassoc to a new AP";
	rx(eLIM_MLM_WT_REASSOC_RSP_STATE, eLIM_SME_WT_REASSOC_STATE, ap, old_ap);
	CHECK(restored == 1 && !cnf && !ind);
	what = "FT reassoc";
	rx(eLIM_MLM_WT_FT_REASSOC_RSP_STATE, eLIM_SME_WT_REASSOC_STATE, ap, ap);
	CHECK(restored + reassoc_failed == 1 && !cnf && !ind);
	what = "other states";
	for (int i = 0; i < 5; i++) {
		rx(ignored[i], 7, ap, ap);
		CHECK(!cnf && !ind && !restored && !reassoc_failed && s.limMlmState == ignored[i] && !s.fDeauthReceived);
	}
	what = "connected";
	rx(eLIM_MLM_LINK_ESTABLISHED_STATE, 7, ap, ap);
	CHECK(ind == 1 && !cnf && sta.sta_deletion_in_progress);
	what = "connected, already disconnecting";
	rx(eLIM_MLM_LINK_ESTABLISHED_STATE, eLIM_SME_WT_DEAUTH_STATE, ap, ap);
	CHECK(!ind && !cnf);
	free(s.pLimMlmJoinReq);
	printf("SUMMARY checks=%d failures=%d\n", checks, failures);
	return failures != 0;
}
"""
functions = "\n".join([fn(L + "lim_reassoc_utils.c", "lim_is_reassoc_in_progress"),
                       fn(L + "lim_api.c", "lim_is_sb_disconnect_allowed_fl"),
                       fn(L + "lim_process_deauth_frame.c", "lim_process_deauth_frame"),
                       fn(L + "lim_process_deauth_frame.c", "lim_perform_deauth")])
G = "pe_session->limMlmState == eLIM_MLM_WT_%s_RSP_STATE"
mistakes = {
    "assoc wait still ignores the deauth": (G % "ASSOC", "false"),
    "reassoc wait still ignores the deauth": (G % "REASSOC", "false"),
    "FT reassoc wait still ignores the deauth": (G % "FT_REASSOC", "false"),
    "a state without a response to wait for is let through": (G % "ASSOC", "pe_session->limMlmState != eLIM_MLM_IDLE_STATE"),
    "the response timer keeps running": ("lim_deactivate_and_change_timer(mac_ctx,\n\t\t\t\t\teLIM_ASSOC_FAIL_TIMER);", ""),
}

rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit(1)
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
