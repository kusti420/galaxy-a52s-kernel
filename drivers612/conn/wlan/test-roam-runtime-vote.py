#!/usr/bin/env python3
"""The bus does not suspend at runtime while the firmware roams, and each roam returns its vote exactly once.

Runs the real roam events of the connection manager, the real serialization callback and the real runtime PM locks of HIF
through every way a roam can end: success, abort, failure, timeout, refused command, disconnect, firmware crash, removal of
the interface. Then the same with planted mistakes, each of them has to be found.
Usage: test-roam-runtime-vote.py SRC (the built source: bsp612/round/wlan/source.sh)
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

Q, K = "qcacld-3.0/components/umac/mlme/connection_mgr/core/src/", "qca-wifi-host-cmn/umac/mlme/connection_mgr/core/src/"
HIF, QDF = "qca-wifi-host-cmn/hif/src/hif_runtime_pm.c", "qca-wifi-host-cmn/qdf/linux/src/qdf_lock.c"
MODEL = r"""
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NULL_VALUE };
typedef uint32_t wlan_cm_id;
struct list_head { struct list_head *next, *prev; };
#define list_add_tail(n, h) ((n)->prev = (h)->prev, (n)->next = (h), (h)->prev->next = (n), (h)->prev = (n))
#define list_del(n) ((n)->prev->next = (n)->next, (n)->next->prev = (n)->prev)
#define entry(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define list_for_each_entry_safe(c, t, h, m) for (c = entry((h)->next, typeof(*c), m), t = entry(c->m.next, typeof(*c), m); \
	&c->m != (h); c = t, t = entry(t->m.next, typeof(*c), m))
struct device { struct { struct { int counter; } usage_count; } power; };
struct hif_softc { struct { bool enable_runtime_pm; } hif_config; };
struct hif_opaque_softc;
struct wlan_objmgr_pdev;
struct wlan_objmgr_psoc;
struct hif_pm_runtime_lock { struct list_head list; bool active; uint32_t timeout; const char *name; };
typedef struct { struct hif_pm_runtime_lock *lock; } qdf_runtime_lock_t;
struct hif_runtime_pm_ctx { int runtime_lock, prevent_suspend_cnt, pm_state, runtime_timer; unsigned long runtime_timer_expires;
	struct list_head prevent_suspend_list; struct { int runtime_get_err, prevent_suspend, allow_suspend; } pm_stats; };
struct rso_config { int x; };
typedef struct cm_ext_obj cm_ext_t;
struct cm_req { wlan_cm_id cm_id; struct cm_roam_req { wlan_cm_id cm_id; struct { int source, vdev_id; } req; } roam_req; };
enum wlan_cm_source { cm_source_none };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; cm_ext_t *ext_cm_ptr; wlan_cm_id active_cm_id; int state; struct cm_req *list; };
struct wlan_objmgr_vdev { int id, refs; struct cnx_mgr cm; };
enum wlan_serialization_cb_reason { WLAN_SER_CB_ACTIVATE_CMD, WLAN_SER_CB_CANCEL_CMD, WLAN_SER_CB_RELEASE_MEM_CMD, WLAN_SER_CB_ACTIVE_CMD_TIMEOUT };
enum wlan_serialization_status { WLAN_SER_CMD_PENDING, WLAN_SER_CMD_ACTIVE, WLAN_SER_CMD_DENIED_LIST_FULL };
struct wlan_serialization_command { int cmd_type, source, cmd_timeout_duration; wlan_cm_id cmd_id; bool is_high_priority, is_blocking;
	QDF_STATUS (*cmd_cb)(struct wlan_serialization_command *, enum wlan_serialization_cb_reason); struct wlan_objmgr_vdev *vdev; };
static struct device D;
static struct hif_softc scn = { { true } };
static struct hif_runtime_pm_ctx rpm = { .prevent_suspend_list = { &rpm.prevent_suspend_list, &rpm.prevent_suspend_list } };
static struct { struct wlan_serialization_command cmd; bool used, active; } ser[4];
static int live, warned, ser_result = WLAN_SER_CMD_ACTIVE, ref_fails, votes_at_last_ref, next_id = 1, failures, checks;
#define VOTES D.power.usage_count.counter
#define HIF_GET_SOFTC(x) ((struct hif_softc *)(x))
#define GET_HIF_OPAQUE_HDL(x) ((struct hif_opaque_softc *)(x))
#define hif_bus_get_dev(x) (&D)
#define hif_bus_get_rpm_ctx(x) (&rpm)
#define atomic_read(p) ((p)->counter)
#define __hif_pm_runtime_get(d) ((d)->power.usage_count.counter++, 0)
#define hif_pm_runtime_put_auto(d) ((d)->power.usage_count.counter--, 0)
#define hif_pci_runtime_pm_warn(...) (warned++)
#define cds_get_context(x) ((void *)&scn)
#define qdf_runtime_lock_init(l) __qdf_runtime_lock_init(l, #l)
#define qdf_mem_malloc(n) (live++, calloc(1, n))
#define qdf_mem_free(p) (live--, free(p))
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define cm_get_cm_ctx(v) (&(v)->cm)
#define wlan_vdev_get_id(v) ((v)->id)
#define wlan_vdev_get_psoc(v) ((void *)&scn)
#define wlan_vdev_get_pdev(v) ((void *)&scn)
#define wlan_objmgr_vdev_try_get_ref(v, i) (ref_fails ? QDF_STATUS_E_FAILURE : ((v)->refs++, 0))
#define wlan_objmgr_vdev_release_ref(v, i) (--(v)->refs ? 0 : (votes_at_last_ref = VOTES))
static QDF_STATUS cm_add_roam_req_to_list(struct cnx_mgr *c, struct cm_req *r)
{
	r->cm_id = r->roam_req.cm_id = next_id++; c->list = r;
	return 0;
}
static QDF_STATUS cm_delete_req_from_list(struct cnx_mgr *c, wlan_cm_id id)
{
	if (!c->list || c->list->cm_id != id) return QDF_STATUS_E_FAILURE;
	qdf_mem_free(c->list); c->list = NULL;
	return 0;
}
static enum wlan_serialization_status wlan_serialization_request(struct wlan_serialization_command *cmd)
{
	int i = 0;
	if (ser_result == WLAN_SER_CMD_DENIED_LIST_FULL) return ser_result;
	while (ser[i].used) i++;
	ser[i].cmd = *cmd; ser[i].used = true; ser[i].active = ser_result == WLAN_SER_CMD_ACTIVE;
	if (ser[i].active) cmd->cmd_cb(&ser[i].cmd, WLAN_SER_CB_ACTIVATE_CMD);
	return ser_result;
}
static void cm_remove_cmd_from_serialization(struct cnx_mgr *c, wlan_cm_id id)
{
	for (int i = 0; i < 4; i++)
		if (ser[i].used && ser[i].cmd.cmd_id == id && ser[i].cmd.vdev == c->vdev) {
			struct wlan_serialization_command copy = ser[i].cmd;
			ser[i].used = false;
			if (!ser[i].active) copy.cmd_cb(&copy, WLAN_SER_CB_CANCEL_CMD);
			copy.cmd_cb(&copy, WLAN_SER_CB_RELEASE_MEM_CMD);
		}
}
QDF_STATUS cm_abort_fw_roam(struct cnx_mgr *, wlan_cm_id);
QDF_STATUS cm_sm_deliver_event(struct wlan_objmgr_vdev *, int, int, void *);
QDF_STATUS cm_sm_deliver_event_sync(struct cnx_mgr *, int, int, void *);
#define cm_sm_transition_to(c, s) ((c)->state = (s))
"""
TAIL = r"""
QDF_STATUS cm_sm_deliver_event_sync(struct cnx_mgr *c, int ev, int n, void *d)
{
	bool ok = false;
	if (c->state == WLAN_CM_S_CONNECTED) ok = cm_handle_fw_roam_connected_event(c, ev, n, d);
	else if (c->state == WLAN_CM_SS_ROAM_STARTED) ok = cm_subst_roam_start_event(c, ev, n, d) || cm_handle_fw_roaming_event(c, ev, n, d);
	else if (c->state == WLAN_CM_SS_ROAM_SYNC) ok = cm_subst_roam_sync_event(c, ev, n, d) || cm_handle_fw_roaming_event(c, ev, n, d);
	else if (c->state == WLAN_CM_S_ROAMING) ok = cm_handle_fw_roaming_event(c, ev, n, d);
	return ok ? QDF_STATUS_SUCCESS : QDF_STATUS_E_FAILURE;
}
QDF_STATUS cm_sm_deliver_event(struct wlan_objmgr_vdev *v, int ev, int n, void *d) { return cm_sm_deliver_event_sync(&v->cm, ev, n, d); }
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("line %d, %s: %s (votes %d)\n", __LINE__, what, #x, VOTES); } } while (0)
static const char *what;
static struct wlan_objmgr_vdev a = { 0 }, b = { 1 };
static void up(struct wlan_objmgr_vdev *v) { v->cm.vdev = v; v->cm.state = WLAN_CM_S_CONNECTED; cm_ext_hdl_create(v, &v->cm.ext_cm_ptr); }
static void down(struct wlan_objmgr_vdev *v) { cm_ext_hdl_destroy(v, v->cm.ext_cm_ptr); v->cm.ext_cm_ptr = NULL; }
static wlan_cm_id id(struct wlan_objmgr_vdev *v) { return v->cm.list ? v->cm.list->cm_id : CM_ID_INVALID; }
static void start(struct wlan_objmgr_vdev *v, int votes)
{
	v->cm.state = WLAN_CM_S_CONNECTED; votes_at_last_ref = -1;
	cm_sm_deliver_event(v, WLAN_CM_SM_EV_ROAM_START, 0, NULL);
	CHECK(VOTES == votes);
}
static void removed(struct wlan_objmgr_vdev *v) { wlan_cm_id i = id(v); cm_remove_cmd(&v->cm, &i); }
static void ended(void)
{
	CHECK(VOTES == 0 && !rpm.prevent_suspend_cnt && !a.refs && !b.refs && !warned);
	CHECK(!a.cm.list && !b.cm.list && rpm.prevent_suspend_list.next == &rpm.prevent_suspend_list);
}
int main(void)
{
	wlan_cm_id i;
	up(&a); up(&b);
	for (int round = 0; round < 3; round++) {
		what = "success";
		start(&a, 1);
		cm_sm_deliver_event(&a, WLAN_CM_SM_EV_ROAM_SYNC, 0, NULL); CHECK(VOTES == 1);
		i = id(&a); cm_sm_deliver_event(&a, WLAN_CM_SM_EV_ROAM_DONE, sizeof(i), &i); CHECK(VOTES == 1);
		removed(&a); ended(); CHECK(votes_at_last_ref == 0);
		what = "sync without a start";
		a.cm.state = WLAN_CM_S_CONNECTED;
		cm_sm_deliver_event(&a, WLAN_CM_SM_EV_ROAM_SYNC, 0, NULL); CHECK(VOTES == 1);
		removed(&a); ended();
		what = "abort";
		start(&a, 1); cm_abort_fw_roam(&a.cm, id(&a)); ended(); CHECK(a.cm.state == WLAN_CM_S_CONNECTED);
		cm_abort_fw_roam(&a.cm, CM_ID_INVALID); ended();
		what = "failure";
		start(&a, 1); removed(&a); removed(&a); ended();
		what = "roam asked for by the host";
		struct cm_req *r; cm_prepare_roam_cmd(&a.cm, &r, 0);
		a.cm.state = WLAN_CM_S_CONNECTED;
		cm_sm_deliver_event(&a, WLAN_CM_SM_EV_ROAM_INVOKE, 0, r); CHECK(VOTES == 1);
		cm_sm_deliver_event(&a, WLAN_CM_SM_EV_ROAM_START, 0, NULL); CHECK(VOTES == 1);
		cm_abort_fw_roam(&a.cm, id(&a)); ended();
		what = "timeout";
		start(&a, 1); ser[0].cmd.cmd_cb(&ser[0].cmd, WLAN_SER_CB_ACTIVE_CMD_TIMEOUT); ended();
		what = "command refused";
		ser_result = WLAN_SER_CMD_DENIED_LIST_FULL; start(&a, 0); ended(); CHECK(votes_at_last_ref == 0);
		what = "command waits, then cancelled";
		ser_result = WLAN_SER_CMD_PENDING; start(&a, 1); removed(&a); ended();
		ser_result = WLAN_SER_CMD_ACTIVE;
		what = "no reference";
		ref_fails = 1; start(&a, 0); ref_fails = 0; ended();
		what = "firmware crash";
		start(&a, 1); hif_pm_runtime_sanitize_on_ssr_exit(&scn); CHECK(VOTES == 0);
		removed(&a); ended();
		what = "two stations";
		start(&a, 1); start(&b, 2); removed(&a); CHECK(VOTES == 1); removed(&b); ended();
		what = "disconnect during the roam, interface removed";
		start(&a, 1); a.cm.state = WLAN_CM_S_DISCONNECTING; removed(&a); ended(); down(&a); up(&a); ended();
	}
	what = "end";
	down(&a); down(&b); ended(); CHECK(!live);
	printf("SUMMARY checks=%d failures=%d\n", checks, failures);
	return failures != 0;
}
"""
functions = "\n".join([re.search(r"^struct cm_ext_obj \{.*?^\};\n", (S / Q / "wlan_cm_vdev_api.h").read_text(errors="replace"), re.M | re.S).group()]
    + [fn(HIF, n) for n in ("__hif_pm_runtime_prevent_suspend", "__hif_pm_runtime_allow_suspend", "hif_pm_runtime_prevent_suspend",
       "hif_pm_runtime_allow_suspend", "hif_runtime_lock_init", "hif_runtime_lock_deinit", "hif_pm_runtime_sanitize_on_ssr_exit")]
    + [fn(QDF, n) for n in ("__qdf_runtime_lock_init", "qdf_runtime_lock_deinit", "qdf_runtime_pm_prevent_suspend", "qdf_runtime_pm_allow_suspend")]
    + [fn(Q + "wlan_cm_vdev_api.h", n) for n in ("cm_ext_hdl_create", "cm_ext_hdl_destroy")] + [fn(K + "wlan_cm_util.c", "cm_remove_cmd")]
    + [fn(Q + "wlan_cm_roam_offload_event.c", n) for n in ("cm_fw_roam_ser_cb", "cm_abort_fw_roam", "cm_add_fw_roam_dummy_ser_cb",
       "cm_prepare_roam_cmd", "cm_add_fw_roam_cmd_to_list_n_ser")]
    + [fn(K + "wlan_cm_roam_sm.c", n) for n in ("cm_handle_fw_roaming_event", "cm_subst_roam_start_event", "cm_subst_roam_sync_event")]
    + [fn(K + "wlan_cm_sm.c", "cm_handle_fw_roam_connected_event")])
LOCK = "&cm_ctx->ext_cm_ptr->fw_roam_rt_lock);\n"
PUT, REF = "\t\tqdf_runtime_pm_allow_suspend(\n\t\t\t\t" + LOCK, "\t\twlan_objmgr_vdev_release_ref(%s, WLAN_MLME_CM_ID);\n"
END_REF, REFUSED_REF = REF % "vdev", REF % "cm_ctx->vdev"
mistakes = {
    "no vote": ("\tqdf_runtime_pm_prevent_suspend(" + LOCK, ""),
    "vote kept after the roam": (PUT + END_REF, END_REF),
    "vote kept after a refused command": (PUT + REFUSED_REF, REFUSED_REF),
    "vote returned when the command starts": ("cm_ctx->active_cm_id = cmd->cmd_id;\n", "cm_ctx->active_cm_id = cmd->cmd_id;\n" + PUT),
    "vote returned after the interface may be gone": (PUT + END_REF, END_REF + PUT),
    "lock kept after the interface": ("\tqdf_runtime_lock_deinit(&ext_cm_ptr->fw_roam_rt_lock);\n", ""),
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
