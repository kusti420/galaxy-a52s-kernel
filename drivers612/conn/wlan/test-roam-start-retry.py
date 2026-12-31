#!/usr/bin/env python3
"""Check the event-driven RSO start on both sides of removing the 0184 retry.

Compile CM, target-if, blacklist resume, HDD runtime resume and queue flush.
Host doubles supply timers, queue storage, vdev reference counts and firmware.
On 0184, a post hook lets disconnect run inside an already-entered timeout.
Usage: test-roam-start-retry.py SRC [--baseline]
"""
from pathlib import Path
code = (Path(__file__).resolve().parent / "test-blacklist-replace.py").read_text()
exec(compile(code[:code.index('END = r"""')], "test-blacklist-replace.py", "exec"))
FLAGS = ["-w", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g", "-O1"]


def swap(text, *pairs):
    for a, b in pairs:
        assert text.count(a) == 1, (text.count(a), a)
        text = text.replace(a, b)
    return text


TOP = swap(TOP,
    ("struct wlan_mlme_psoc_ext_obj { struct { ", "struct wlan_mlme_psoc_ext_obj { struct { struct { struct dual_sta_policy { int primary_vdev_id; } dual_sta_policy; } gen; "),
    ("struct { struct { int num_chan; } specific_chan_info; } cfg_param;", "struct rso_cfg_params { struct { int num_chan; } specific_chan_info, pref_chan_info; } cfg_param;"
     " struct { void *ptr; int len; } assoc_ie, prev_ap_bcn_ie; struct { void *freq_list; int num_chan; } roam_scan_freq_lst;"),
    ("return ++allocs == fail_alloc ?", "return no_mem || ++allocs == fail_alloc ?"), ("static int allocs,", "static bool no_mem, runtime_asleep; static int allocs,"),
    ("#define cm_roam_switch_to_init(p, id, ...) (vdevs[id].state = WLAN_ROAM_INIT, QDF_STATUS_SUCCESS)\n", ""), ("#define cm_roam_init_req(...) QDF_STATUS_SUCCESS\n", ""),
    ("{ cmds++; return cmds >=", "{ cmds++; if (runtime_asleep) { wake_requests++; runtime_asleep = false; } return cmds >="),
    ("static int cmds, fail_from, fail_to;", "static int cmds, fail_from, fail_to, wake_requests;"),
    ("{ if (queue_full || queued == 8)", "{ if (before_post) before_post(m); if (queue_full || queued == 8)"),
    ("static inline QDF_STATUS scheduler_post_message", "static void (*before_post)(struct scheduler_msg *);\nstatic inline QDF_STATUS scheduler_post_message"),
    ("struct scheduler_msg { void *bodyptr;", "struct scheduler_msg { int type; void *bodyptr;"),
    ("#define qdf_timer_free(t) ((t)->armed = (t)->live = false)", "#define qdf_timer_free(t) free_timer(t)\nstatic void free_timer(qdf_timer_t *);"),
    ("#define wlan_objmgr_vdev_release_ref(v, r) ((v)->refs--)", "#define wlan_objmgr_vdev_release_ref(v, r) release_vdev(v)\nstatic void release_vdev(struct wlan_objmgr_vdev *);"),
    ("#define wlan_cm_roam_state_change(p, id, s, r) cm_roam_state_change(p, id, s, r, NULL, false)",
     "QDF_STATUS wlan_cm_roam_state_change(struct wlan_objmgr_pdev *, uint8_t, enum roam_offload_state, uint8_t);")) + r"""
#define wlan_cm_tgt_send_roam_offload_init(p, id, on) fw_command()
#define wlan_mlme_get_dual_sta_roaming_enabled(p) false
#define policy_mgr_concurrent_sta_doing_dbs(p) false
#define mlme_get_roam_trigger_bitmap(p, id) 1
#define WLAN_UMAC_VDEV_ID_MAX 255
#define cm_roam_send_disable_config(...) QDF_STATUS_SUCCESS
#define policy_mgr_get_roam_enabled_sta_session_id(p, id) WLAN_UMAC_VDEV_ID_MAX
#define policy_mgr_set_pcl_for_existing_combo(...) do { } while (0)
#define wlan_mlme_get_usr_disabled_roaming(p, b) (*(b) = false)
#define qdf_mutex_create(l) ((l)->depth = 0)
#define qdf_mutex_destroy(l) ((l)->depth = -1)
#define cm_flush_roam_channel_list(l) do { } while (0)
#define cm_deinit_reassoc_timer(c) do { } while (0)
"""
create = re.search(r"\tqdf_mutex_create\(&rso_cfg->cm_rso_lock\);\n(?:\tcm_roam_start_retry_init\(.*\n)?", api).group()
parts["cm"] = parts["cm"].replace(fn(cm, STATE[0]), fn(cm, "cm_roam_init_req") + fn(cm, "cm_roam_switch_to_init") + fn(cm, STATE[0]))
parts["api"] += fn(api, "wlan_cm_roam_state_change")
parts["life"] = ("static void life_init(struct wlan_objmgr_vdev *vdev, struct rso_config *rso_cfg)\n{\n" + create + "}\n" + fn(api, "wlan_cm_rso_config_deinit")
                 + fn(api, "wlan_cm_roam_runtime_resume", False))
parts["pm"] = r"""
static struct hdd_rt { struct wlan_objmgr_psoc *psoc; int driver_status; unsigned long runtime_resume_start_time_stamp, runtime_suspend_done_time_stamp; } rt = { &psoc };
struct device { int x; }; typedef unsigned long qdf_time; static bool resume_fails;
#define hdd_context hdd_rt
#define cds_get_context(x) (&rt)
#define cds_is_driver_recovering() recovering
#define cds_get_driver_state() 0
#define DRIVER_MODULES_ENABLED 0
#define hdd_is_runtime_pm_enabled(h) true
#define qdf_get_log_timestamp_usecs() 0
#define ucfg_pmo_psoc_bus_runtime_resume(p, cb) (resume_fails ? QDF_STATUS_E_FAILURE : (runtime_asleep = false, QDF_STATUS_SUCCESS))
#define policy_mgr_get_connection_count(p) 0
#define hdd_bus_bw_compute_timer_try_start(h) do { } while (0)
""" + fn(read("qcacld-3.0/core/hdd/src/wlan_hdd_driver_ops.c"), "wlan_hdd_runtime_resume") + "#undef hdd_context\n"

scheduler = read("qca-wifi-host-cmn/scheduler/src/scheduler_core.c")
parts["flush"] = r"""
#define SCHEDULER_NUMBER_OF_MSG_QUEUE 1
#define sched_debug(...) do { } while (0)
struct scheduler_mq_type { struct scheduler_msg active; };
struct scheduler_ctx { struct { struct scheduler_mq_type sch_msg_q[1]; } queue_ctx; };
static void scheduler_core_msg_free(struct scheduler_msg *msg) { }
static struct scheduler_msg *scheduler_mq_get(struct scheduler_mq_type *mq)
{
	if (!queued)
		return NULL;
	mq->active = queue[0];
	memmove(queue, queue + 1, --queued * sizeof(queue[0]));
	return &mq->active;
}
""" + fn(scheduler, "scheduler_flush_single_queue") + fn(scheduler, "scheduler_queues_flush")

END = r"""
#define CHECK(c, ...) do { compared++; if (!(c)) { printf("FAIL " __VA_ARGS__); puts(""); exit(1); } } while (0)
static int compared, starts;
static bool softirq, sending, hold, delete_requested, self_wait;
static int posts_at_disconnect, destroyed;
#define V (&vdevs[3])
#define T (&V->rso.rso_start_timer)
QDF_STATUS qdf_mutex_acquire(qdf_mutex_t *l) { CHECK(!softirq, "a lock is taken in the timer"); CHECK(l->depth >= 0, "a destroyed lock"); l->depth++; return QDF_STATUS_SUCCESS; }
QDF_STATUS qdf_mutex_release(qdf_mutex_t *l) { CHECK(l->depth > 0, "lock is released twice"); l->depth--; return QDF_STATUS_SUCCESS; }
QDF_STATUS tgt_blm_send_reject_list_to_fw(struct wlan_objmgr_pdev *p, struct reject_ap_params *r) { return QDF_STATUS_SUCCESS; }
enum roam_offload_state mlme_get_roam_state(struct wlan_objmgr_psoc *p, uint8_t id) { return vdevs[id].state; }
QDF_STATUS wmi_unified_roam_scan_filter_cmd(wmi_unified_t h, struct roam_scan_filter_params *f) { return fw_command(); }
static QDF_STATUS wmi_unified_cmd_send(wmi_unified_t h, wmi_buf_t buf, uint32_t len, uint32_t cmd) { return QDF_STATUS_E_FAILURE; }
static QDF_STATUS counted_start(struct wlan_objmgr_vdev *v, struct wlan_roam_start_config *req)
{
	CHECK(v->exists && v->rso.cm_rso_lock.depth > 0, "a start without the RSO lock");
	CHECK(!softirq && !sending, "a second sender"); CHECK(!recovering && !fw_down, "a start for a dead firmware");
	CHECK(!v->fw_on || v->state != WLAN_ROAM_RSO_ENABLED, "a start while RSO is on");
	starts++; sending = true; QDF_STATUS s = target_if_cm_roam_send_start(v, req); sending = false; return s;
}
static void drain(void)
{
	while (queued) {
		struct scheduler_msg m = queue[0]; memmove(queue, queue + 1, --queued * sizeof(m));
		CHECK(((struct wlan_objmgr_vdev *)m.bodyptr)->exists, "a message for a deleted vdev");
		m.callback(&m);
	}
}
static void run(unsigned long ms)	/* the time goes on, every timer which is due fires */
{
	unsigned long end = ticks + ms;
	while (T->armed && T->at <= end) {
		if (T->at > ticks) ticks = T->at;
		T->armed = false; softirq = true; T->fn(T->arg); softirq = false;
		CHECK(queued <= 1, "%d messages for one start", queued);
		if (!hold) drain();
	}
	ticks = end;
}
static void idle(void)
{
	CHECK(!V->refs, "%d references are kept", V->refs);
	CHECK(!V->rso.cm_rso_lock.depth, "the RSO lock is kept");
	CHECK(!dead_timers, "a timer after destruction");
}
static void on(void)
{
	CHECK(V->state == WLAN_ROAM_RSO_ENABLED && V->fw_on, "roaming stays off, state %d", V->state);
	CHECK(!T->armed && !V->rso.is_rso_start_failed, "a successful start leaves the failure pending");
	idle();
}
static QDF_STATUS request(int state, int reason)
{
	return wlan_cm_roam_state_change(&pdev, 3, state, reason);
}
static void fail(int from, int to) { cmds = 0; fail_from = from; fail_to = to; }
static void works(void) { fail(0, 0); }
static void connect(void)
{
	V->cm = CM_CONNECTED;
	request(WLAN_ROAM_RSO_ENABLED, REASON_CTX_INIT);
}
static void disconnect(void)
{
	V->cm = CM_DISCONNECTING;
	request(WLAN_ROAM_DEINIT, REASON_DISCONNECTED);
	V->cm = CM_DISCONNECTED;
}
static void failed(void)
{
	fail(2, 9999);
	connect();
	CHECK(V->state == WLAN_ROAM_RSO_STOPPED && V->rso.is_rso_start_failed && !V->fw_on,
	      "the injected start failure was not recorded and stopped");
	starts = 0;
}
static void free_timer(qdf_timer_t *timer)
{
	/* A synchronous free here would wait for the modeled callback to finish. */
	self_wait |= softirq && timer == T;
	timer->armed = timer->live = false;
}
static void release_vdev(struct wlan_objmgr_vdev *vdev)
{
	CHECK(vdev->refs > 0, "dropping an unowned reference");
	if (--vdev->refs == 0 && delete_requested) {
		destroyed++;
		wlan_cm_rso_config_deinit(vdev, &vdev->rso);
		vdev->exists = false;
	}
}
static void disconnect_at_post(struct scheduler_msg *msg)
{
	CHECK(softirq && msg->bodyptr == V && V->refs == 1, "post lacks its callback reference");
	posts_at_disconnect++;
	/* Model the disconnect thread running while the softirq remains in flight. */
	softirq = false;
	disconnect();
	softirq = true;
}
static void delete_at_post(struct scheduler_msg *msg)
{
	disconnect_at_post(msg);
	delete_requested = true;
}
static void reset(void)
{
	memset(vdevs, 0, sizeof(vdevs));
	memset(&ctx, 0, sizeof(ctx));
	memset(&cfg, 0, sizeof(cfg));
	memset(queue, 0, sizeof(queue));
	qdf_list_create(&ctx.reject_ap_list, MAX_BAD_AP_LIST_SIZE);
	recovering = fw_down = no_mem = runtime_asleep = queue_full = hold = resume_fails = p2p = sup_off = bitmap = false;
	delete_requested = self_wait = false;
	before_post = NULL;
	queued = dead_timers = armings = starts = wake_requests = posts_at_disconnect = destroyed = 0;
	ticks = 1000;
	works();
	tx_ops = (struct wlan_cm_roam_tx_ops) { counted_start, target_if_cm_roam_send_update_config, target_if_cm_roam_send_stop };
	V->id = 3;
	V->exists = true;
	V->mode = QDF_STA_MODE;
	V->cm = CM_DISCONNECTED;
	life_init(V, &V->rso);
}
static struct device dev;
int main(int argc, char **argv)
{
	reset();
	switch (atoi(argv[1])) {
	case 0:
		failed(); works();
		before_post = disconnect_at_post;
		queue_full = true;
		run(1000);
		if (!posts_at_disconnect)
			disconnect();
		CHECK(!T->armed, "post rejection rearmed after disconnect (in-flight posts %d)", posts_at_disconnect);
		CHECK(!V->rso.is_rso_start_failed && V->state == WLAN_ROAM_DEINIT, "disconnect retained failed start");
		idle();
		break;
	case 1:
		failed(); works(); hold = true; run(1000);
		CHECK(V->refs == queued, "old queued work did not own exactly one reference");
		disconnect();
		failed(); works(); drain();
		CHECK(!starts && !V->fw_on, "old message restarted RSO for a new failed connection");
		CHECK(V->rso.is_rso_start_failed, "new connection lost its failed start");
		CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "system resume failed");
		on();
		break;
	case 2:
		failed(); works(); hold = true; run(1000);
		CHECK(V->refs == queued, "queued work did not own exactly one reference");
		scheduler_queues_flush(&(struct scheduler_ctx){0});
		idle();
		CHECK(!V->rso.rso_start_queued, "flush orphaned the queued bit");
		disconnect(); works(); connect(); on();
		break;
	case 3:
		failed(); works(); runtime_asleep = true; run(1000);
		CHECK(!wake_requests && !starts, "autonomous retry requested runtime wake");
		idle();
		break;
	case 4:
		failed(); works(); runtime_asleep = true; resume_fails = true;
		int before = armings;
		CHECK(wlan_hdd_runtime_resume(&dev) && runtime_asleep, "failed runtime resume reported success");
		CHECK(armings == before, "failed runtime resume armed retry");
		resume_fails = false;
		CHECK(!wlan_hdd_runtime_resume(&dev) && !runtime_asleep, "ordinary runtime resume failed");
		CHECK(armings == before, "ordinary runtime resume armed retry");
		run(0);
		CHECK(!starts && !wake_requests, "runtime resume started RSO");
		idle();
		break;
	case 5:
		failed(); queue_full = true; run(6000); idle();
		works(); disconnect(); failed();
		CHECK(!V->rso.rso_start_post_failures, "same vdev inherited the post failure budget");
		works(); request(WLAN_ROAM_RSO_ENABLED, REASON_CONNECT); on();
		break;
	case 6:
		failed(); works();
		queue_full = true;
		before_post = delete_at_post;
		run(1000);
		if (!posts_at_disconnect) {
			disconnect();
			wlan_cm_rso_config_deinit(V, &V->rso);
			V->exists = false;
			destroyed++;
		}
		CHECK(!self_wait, "final put entered synchronous timer free from its own callback");
		CHECK(destroyed == 1 && !V->exists && !T->armed && !T->live && !V->refs,
		      "teardown left retry state or ownership");
		break;
	case 7:
		failed(); works(); request(WLAN_ROAM_RSO_STOPPED, REASON_SUPPLICANT_DISABLED_ROAMING);
		CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "system resume failed");
		CHECK(!starts && !V->fw_on && !V->rso.is_rso_start_failed, "system resume restarted explicitly stopped RSO");
		disconnect(); works(); connect(); on();
		break;
	case 8:
		failed(); works(); run(60000);
		CHECK(!starts && V->rso.is_rso_start_failed, "RSO retried without an event or forgot its failure");
		CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "system resume failed");
		CHECK(starts == 1, "system resume did not issue exactly one recovery start");
		on();
		break;
	case 9:
		fail(1, 1); connect();
		CHECK(V->state == WLAN_ROAM_DEINIT && !starts && !V->rso.is_rso_start_failed,
		      "init failure incorrectly created a pending start");
		works(); disconnect(); no_mem = true; connect();
		CHECK(V->state == WLAN_ROAM_INIT && !starts && !V->rso.is_rso_start_failed,
		      "allocation failure incorrectly created a pending start");
		no_mem = false; works(); request(WLAN_ROAM_RSO_ENABLED, REASON_CONNECT); on();
		break;
	case 10:
		failed(); works(); disconnect();
		CHECK(!V->rso.is_rso_start_failed && V->state == WLAN_ROAM_DEINIT,
		      "disconnect left the old failure pending");
		CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !starts, "system resume started disconnected RSO");
		connect();
		CHECK(starts == 1, "a healthy reconnect did not issue exactly one start");
		on();
		break;
	default:
		return 2;
	}
	printf("ok %s, %d comparisons\n", argv[2], compared);
	return 0;
}
"""
CASES = (
    "post rejection after disconnect entered", "queued message across reconnect",
    "scheduler flush", "autonomous runtime wake", "runtime resume",
    "post budget across reconnect", "final put inside callback", "explicit stop",
    "system resume and no-event gap", "early start failures", "healthy reconnect",
)


def run(p, only=range(len(CASES))):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        includes = (B / "core/inc", B / "dispatcher/inc")
        headers = p["core"] + "".join(h.read_text() for inc in includes for h in inc.glob("*.h"))
        for stem in set(re.findall(r'#include [<"](\w+)\.h[>"]', headers)):
            if not any((inc / (stem + ".h")).exists() for inc in includes):
                (d / (stem + ".h")).write_text('#include "stub.h"\n')
        (d / "stub.h").write_text(STUB + hard_limit + array_size)
        driver = "".join(p[k] for k in ("tif", "tgt", "lock", "cm", "api", "life", "pm", "flush"))
        (d / "t.c").write_text('#include "stub.h"\n#include "wlan_blm_core.h"\n#include "wlan_blm_api.h"\n'
                               + p["core"] + TOP + params + wire + p["wire"] + p["ucfg"] + driver + END)
        compile_result = subprocess.run(["clang", *FLAGS, *[f"-I{x}" for x in (d, *includes)],
                                         str(d / "t.c"), "-o", str(d / "t")], text=True, capture_output=True)
        if compile_result.returncode:
            sys.exit("does not compile\n" + compile_result.stderr)
        results = {}
        for case in only:
            result = subprocess.run([d / "t", str(case), CASES[case]], timeout=20,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            results[case] = (result.returncode, result.stdout.strip())
        return results


results = run(parts)
for case, (rc, output) in results.items():
    print(f"{CASES[case]}: {output}" if rc else output)
bad = {case for case, (rc, _) in results.items() if rc}
comparisons = sum(int(count) for rc, output in results.values()
                  if not rc for count in re.findall(r"(\d+) comparisons", output))
print(f"{len(bad)} failing of {len(CASES)} cases, {comparisons} passing comparisons")
if "--baseline" in sys.argv[2:]:
    expected = {
        0: "post rejection rearmed after disconnect (in-flight posts 1)",
        1: "old message restarted RSO",
        2: "flush orphaned the queued bit",
        3: "autonomous retry requested runtime wake",
        4: "ordinary runtime resume armed retry",
        5: "same vdev inherited the post failure budget",
        6: "final put entered synchronous timer free",
        8: "RSO retried without an event",
        9: "init failure incorrectly created a pending start",
    }
    assert bad == set(expected), bad
    for case, diagnostic in expected.items():
        assert results[case][1].startswith("FAIL " + diagnostic), results[case]
    print(f"Expected baseline red reproduced in {len(expected)} cases")
    sys.exit(0)
if bad:
    sys.exit(1)

# Each change is compiled into a real driver function and exercised in the
# specific case expected to expose it. The baseline separately restores 0184.
MUTANTS = (
    (10, "disconnect skips clearing the failure", "cm",
     "if (cm_roam_drop_failed_start(psoc, vdev_id) ||\n\t\t    sup_disabled_roam)",
     "if (sup_disabled_roam)", "disconnect left the old failure pending"),
    (7, "explicit stop skips clearing the failure", "cm",
     "if (cm_roam_drop_failed_start(psoc, vdev_id))\n\t\t\tcm_roam_stop_req",
     "if (false)\n\t\t\tcm_roam_stop_req", "system resume restarted explicitly stopped RSO"),
    (8, "system resume omits roam recovery", "ucfg",
     "\twlan_cm_roam_resume_blacklist(psoc);\n", "",
     "system resume did not issue exactly one recovery start"),
    (8, "successful recovery leaves the failure marked", "cm",
     "rso_cfg->is_blacklist_deferred = false;\n\t\trso_cfg->is_rso_start_failed = false;",
     "rso_cfg->is_blacklist_deferred = false;", "a successful start leaves the failure pending"),
    (8, "failed firmware start drops the failure mark", "cm",
     "rso_cfg->is_blacklist_deferred = true;\n\t\trso_cfg->is_rso_start_failed = true;",
     "rso_cfg->is_blacklist_deferred = true;", "the injected start failure was not recorded and stopped"),
    (8, "deferred recovery ignores failed starts", "cm",
     "state == WLAN_ROAM_RSO_STOPPED && rso_cfg->is_rso_start_failed",
     "state == WLAN_ROAM_RSO_STOPPED && false", "system resume did not issue exactly one recovery start"),
    (2, "CM forgets to release the disconnect lookup reference", "cm",
     "rso_cfg->is_rso_start_failed = false;\n\t}\n\twlan_objmgr_vdev_release_ref(vdev, WLAN_MLME_CM_ID);\n\n\treturn failed;",
     "rso_cfg->is_rso_start_failed = false;\n\t}\n\n\treturn failed;",
     "1 references are kept"),
    (4, "runtime resume calls system roam recovery", "pm",
     "\t} else {\n\t\tif (policy_mgr_get_connection_count(hdd_ctx->psoc))",
     "\t} else {\n\t\twlan_cm_roam_resume_blacklist(hdd_ctx->psoc);\n"
     "\t\tif (policy_mgr_get_connection_count(hdd_ctx->psoc))",
     "runtime resume started RSO"),
)
missed = []
for case, name, part, before, after, diagnostic in MUTANTS:
    modified = {**parts, part: swap(parts[part], (before, after))}
    rc, output = run(modified, (case,))[case]
    caught = rc == 1 and output.startswith("FAIL " + diagnostic)
    print(f"{'caught' if caught else 'MISSED'} {name}: {output}")
    if not caught:
        missed.append(name)
print(f"{len(MUTANTS) - len(missed)}/{len(MUTANTS)} mutations caught")
sys.exit(bool(missed))
