#!/usr/bin/env python3
"""the late TX completion of a DELBA must not end the block ack session that the peer has set up since"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth or not need, name
    return found[nth] if len(found) > nth else ""


COMMON = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_MAC_ADDR_FMT "%s"
#define QDF_MAC_ADDR_REF(a) ""
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free free
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
static int bad, cases;
#define check(c, ...) do { cases++; if (!(c)) { bad = 1; printf("FAIL "); printf(__VA_ARGS__); puts(""); } } while (0)
"""

P = "qca-wifi-host-cmn/dp/wifi3.0/dp_peer.c"
ids = "\n".join(re.findall(r"^#define DP_DELBA_ID_.*$|^static qdf_atomic_t dp_delba_seq;$", (S / P).read_text(errors="replace"), re.M)) + "\n"
code = ids + fn(P, "dp_rx_tid_delba_start") + "\n" + fn(P, "dp_rx_tid_delba_not_sent", need=False) + fn(P, "dp_addba_requestprocess_wifi3") + "\n" + fn(P, "dp_delba_tx_completion_wifi3")
HARNESS = r'''
enum { DP_RX_BA_INACTIVE, DP_RX_BA_ACTIVE, DP_RX_BA_IN_PROGRESS };
enum { DP_MOD_ID_CDP, CDP_DELBA_REASON_NONE = 0, IEEE80211_SEQ_MAX = 4096, DP_MAX_DELBA_RETRY = 3, DP_RX_BA_SESSION_DISABLE = 1,
	IEEE80211_STATUS_SUCCESS = 0, IEEE80211_STATUS_REFUSED = 37 };
typedef int qdf_atomic_t;
#define qdf_atomic_inc_return(p) (++*(p))
struct ops { int (*send_delba)(void *, int, uint8_t *, int, int, int, uint32_t); };
struct cdp_soc_t { struct ops *ol_ops; };
struct dp_soc { struct cdp_soc_t cdp_soc; void *ctrl_psoc; };
struct pdev { struct dp_soc *soc; }; struct vdev { struct pdev *pdev; int vdev_id; };
struct dp_rx_tid { int tid_lock, num_of_addba_req, ba_status, rx_ba_win_size_override, ba_win_size, dialogtoken, startseqnum, statuscode, userstatuscode,
	delba_tx_status, delba_tx_retry, delba_tx_fail_cnt, delba_tx_success_cnt, delba_rcode; uint32_t delba_tx_id; void *hw_qdesc_vaddr_unaligned; };
struct dp_peer { struct dp_rx_tid rx_tid[1]; struct vdev *vdev; union { uint8_t raw[6]; } mac_addr; int active_ba_session_cnt; };
static struct dp_peer the_peer; static int sent, refs;
#define dp_peer_get_tgt_peer_hash_find(...) (refs++, &the_peer)
#define dp_peer_unref_delete(p, m) (refs--)
#define qdf_spin_lock_bh(l) check((*(l))++ == 0, "lock taken twice")
#define qdf_spin_unlock_bh(l) check(--(*(l)) == 0, "unlock without a lock")
#define dp_peer_debug(...)
#define dp_peer_info(...)
#define dp_info(...)
#define dp_rx_tid_update_wifi3(...) 0
#define dp_check_ba_buffersize(...)
#define dp_rx_tid_setup_wifi3(...) 0
static int send(void *a, int b, uint8_t *c, int d, int e, int f, uint32_t id) { sent++; return 0; }
@CODE@
int main(void)
{
	struct ops o = { send }; struct dp_soc s = { { &o } }; struct pdev pd = { &s }; struct vdev v = { &pd };
	uint8_t m[6]; int q; uint32_t id; struct dp_rx_tid *t = &the_peer.rx_tid[0];
	the_peer.vdev = &v;
	for (int fail = 0; fail < 2; fail++) for (int late = 0; late < 2; late++) for (int retry = 0; retry < 4; retry += 3) {
		memset(t, 0, sizeof(*t)); t->hw_qdesc_vaddr_unaligned = &q; sent = 0;
		t->ba_status = DP_RX_BA_ACTIVE; the_peer.active_ba_session_cnt = 1;
		id = dp_rx_tid_delba_start(t, 0); t->delba_tx_retry = retry;                     /* the driver ended the session */
		if (late) { check(!dp_addba_requestprocess_wifi3(&s.cdp_soc, m, 0, 5, 0, 0, 64, 100), "ADDBA refused");
			if (retry) { t->ba_status = DP_RX_BA_ACTIVE; the_peer.active_ba_session_cnt++; } }
		dp_delba_tx_completion_wifi3(&s.cdp_soc, m, 0, id, fail);
		if (late) {
			check(t->ba_status == (retry ? DP_RX_BA_ACTIVE : DP_RX_BA_IN_PROGRESS), "completion %d ends the new session, state %d", fail, t->ba_status);
			check(!sent, "the new session gets the DELBA of the old one");
			check(the_peer.active_ba_session_cnt == !!retry, "%d sessions counted", the_peer.active_ba_session_cnt);
		} else if (fail) check(sent == !retry && t->delba_tx_status == !retry && t->ba_status == DP_RX_BA_ACTIVE, "failed DELBA, retry %d: sent %d", retry, sent);
		else check(t->ba_status == DP_RX_BA_INACTIVE && !the_peer.active_ba_session_cnt && !t->delba_tx_status && !t->delba_tx_retry, "the session stays");
		check(t->delba_tx_fail_cnt == fail && t->delba_tx_success_cnt == !fail, "wrong counters");
		check(!refs && !t->tid_lock, "peer reference or lock kept");
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "the pending DELBA stays": ("\trx_tid->delba_tx_status = 0;\n\trx_tid->delba_tx_retry = 0;\n\n\tif (rx_tid->rx_ba_win", "\tif (rx_tid->rx_ba_win"),
    "no completion ends a session": ("\tif (!rx_tid->delba_tx_status || rx_tid->delba_tx_id != delba_id) {", "\tif (1) {"),
    "the lock is kept": ("\t\t\trx_tid->delba_tx_success_cnt++;\n\t\tqdf_spin_unlock_bh(&rx_tid->tid_lock);\n\t\tgoto end;", "\t\t\trx_tid->delba_tx_success_cnt++;\n\t\tgoto end;"),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(COMMON + HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("a new RX block ack session is torn down")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
