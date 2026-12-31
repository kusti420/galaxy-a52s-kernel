#!/usr/bin/env python3
"""the TDLS wakelock must be returned when the disconnect removes the last TDLS peer"""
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

T = "qcacld-3.0/components/tdls/core/src/"
main = (S / T / "wlan_tdls_main.c").read_text(errors="replace")
at = main.index("tdls_indicate_teardown(")
name = re.findall(r"^(?:static )?QDF_STATUS\s+(\w+)\(", main[:at], re.M)[-1]
code = "\n".join([fn(T + "wlan_tdls_cmds_process.c", "tdls_decrement_peer_count"), fn(T + "wlan_tdls_peer.c", "tdls_prevent_suspend"),
                  fn(T + "wlan_tdls_peer.c", "tdls_allow_suspend"), fn(T + "wlan_tdls_peer.c", "tdls_update_pmo_status"), "@RESET@",
                  "#define both " + name, fn(T + "wlan_tdls_main.c", name), fn(T + "wlan_tdls_ct.c", "tdls_disable_offchan_and_teardown_links")])
code = code.replace("@RESET@", "static void tdls_reset_peer(struct tdls_vdev_priv_obj *v, const uint8_t *m)\n"
                    "{ int o = peers[*m].link_status; peers[*m].link_status = TDLS_LINK_IDLE; tdls_update_pmo_status(v, o, TDLS_LINK_IDLE); }")
HARNESS = r'''
enum tdls_link_state { TDLS_LINK_IDLE, TDLS_LINK_DISCOVERING, TDLS_LINK_DISCOVERED, TDLS_LINK_CONNECTING, TDLS_LINK_CONNECTED, TDLS_LINK_TEARING };
enum { WIFI_POWER_EVENT_WAKELOCK_TDLS, TDLS_TEARDOWN_PEER_UNSPEC_REASON, INVALID_TDLS_PEER_INDEX = 0xff, TDLS_SUPPORT_DISABLED = 0, TDLS_SUPPORT_SUSPENDED, TDLS_SUPPORT_ENABLED,
	TDLS_SEC_OFFCHAN_OFFSET_40PLUS,
	DISABLE_CHANSWITCH, WLAN_TDLS_NB_ID, WLAN_TDLS_SB_ID };
struct qdf_mac_addr { uint8_t bytes[6]; };
struct wlan_objmgr_vdev { struct { int vdev_id; } vdev_objmgr; };
struct tdls_peer { struct qdf_mac_addr peer_mac; int link_status; bool valid_entry; };
struct conn { bool valid_entry; int session_id, index; struct qdf_mac_addr peer_mac; };
struct tdls_soc_priv_obj { int wake_lock, runtime_lock; bool is_prevent_suspend, is_drv_supported; int connected_peer_count, max_num_tdls_sta;
	struct conn tdls_conn_info[4]; int tdls_current_mode; struct { int set_state_cnt; } set_state_info;
	struct { int tdls_pre_off_chan_num; } tdls_configs; void *soc; };
struct tdls_vdev_priv_obj { struct wlan_objmgr_vdev *vdev; int session_id; };
static struct tdls_peer peers[4]; static int held, rt; static struct tdls_vdev_priv_obj tv; static struct tdls_soc_priv_obj ts;
#define qdf_wake_lock_acquire(l, r) (held++)
#define qdf_wake_lock_release(l, r) (held--)
#define qdf_runtime_pm_prevent_suspend(l) (rt++)
#define qdf_runtime_pm_allow_suspend(l) (rt--)
#define wlan_vdev_get_tdls_soc_obj(v) (&ts)
#define wlan_vdev_get_tdls_vdev_obj(v) (&tv)
#define tdls_get_vdev_objects(v, a, b) (*(a) = &tv, *(b) = &ts, 0)
static bool tdls_is_progress(void *v, void *m, int s) { for (int i = 0; i < 4; i++) if (peers[i].link_status == TDLS_LINK_CONNECTING) return true; return false; }
#define tdls_find_all_peer(s, m) (&peers[*(m)])
#define tdls_find_peer(s, m) (&peers[*(m)])
#define NOP(...)
#define tdls_err NOP
#define tdls_debug NOP
#define tdls_notice NOP
#define tdls_indicate_teardown NOP
#define tdls_delete_all_tdls_peers(...) 0
#define wlan_vdev_get_id(v) 0
#define tdls_set_tdls_offchannelmode NOP
#define tdls_set_tdls_offchannel NOP
#define tdls_set_tdls_secoffchanneloffset NOP
#define tdls_send_update_to_fw NOP
@CODE@
int main(void)
{
	struct wlan_objmgr_vdev v = { { 0 } };
	tv.vdev = &v;
	for (int way = 0; way < 2; way++) for (int n = 1; n < 4; n++) for (int up = 0; up <= n; up++) {
		memset(&ts, 0, sizeof(ts)); memset(peers, 0, sizeof(peers)); held = rt = 0; ts.max_num_tdls_sta = 4; ts.tdls_current_mode = TDLS_SUPPORT_ENABLED;
		for (int i = 0; i < n; i++) {
			peers[i].peer_mac.bytes[0] = i; ts.tdls_conn_info[i].valid_entry = true; ts.tdls_conn_info[i].peer_mac.bytes[0] = i;
			tdls_update_pmo_status(&tv, TDLS_LINK_DISCOVERED, TDLS_LINK_CONNECTING);
			peers[i].link_status = i < up ? TDLS_LINK_CONNECTED : TDLS_LINK_CONNECTING; ts.connected_peer_count += i < up;
		}
		check(held == 1 && rt == 1, "the setup takes %d wakelocks", held);
		if (way) tdls_disable_offchan_and_teardown_links(&v); else both(&v);
		check(!ts.connected_peer_count, "%d peers stay counted", ts.connected_peer_count);
		check(!held && !rt, "%s, %d of %d peers connected: the phone cannot sleep any more", way ? "teardown" : "disconnect", up, n);
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "the lock goes with the first peer": ("\t    (!tdls_soc->connected_peer_count) &&\n\t    (!tdls_is_progress(tdls_vdev, NULL, 0)))\n\t\ttdls_allow_suspend(tdls_soc);", "\t    0)\n\t\ttdls_allow_suspend(tdls_soc);"),
    "peers are not taken off the count": ("soc_obj->connected_peer_count--;", ";"),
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
    sys.exit("the TDLS wakelock stays held after a disconnect")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
