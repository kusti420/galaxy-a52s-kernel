#!/usr/bin/env python3
"""A flush request posted while the RX thread works on an older one is not lost.

Runs the real RX thread functions of the source. A second packet and its flush request arrive at every point of the
thread's work on the first one, from the same CPU and from another one; both packets have to reach the stack, in
order, without a third one. Then the same with planted mistakes, each of them has to be found.
Usage: test-rx-flush-ownership.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

Q = Path(sys.argv[1]) / "qcacld-3.0"
thread, header, hdd = ((Q / p).read_text(errors="replace") for p in (
    "core/dp/txrx3.0/dp_rx_thread.c", "core/dp/txrx3.0/dp_txrx.h", "core/hdd/src/wlan_hdd_tx_rx.c"))


def fn(text, name, nth=0):
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth, name
    return found[nth]


functions = "\n".join(
    [fn(thread, n, int(n == "dp_rx_thread_should_yield")) for n in (
        "dp_rx_tm_thread_enqueue", "dp_rx_tm_thread_gro_flush_ind", "dp_rx_thread_adjust_nbuf_list",
        "dp_rx_tm_thread_dequeue", "dp_rx_thread_should_yield", "dp_rx_thread_process_nbufq")]
    + [fn(header, "osif_dp_napi_flush", 1), fn(header, "dp_rx_napi_gro_flush"), fn(thread, "dp_rx_thread_gro_flush")]
    + [fn(thread, n) for n in ("dp_rx_should_flush",) if n + "(" in thread]
    + [fn(thread, n) for n in ("dp_rx_thread_sub_loop", "dp_rx_thread_loop", "dp_rx_tm_resume", "dp_rx_tm_shutdown")]
    + [fn(hdd, "hdd_gro_rx_bh_disable")])
HARNESS = r'''/* G1: real rx-thread functions; packet 2 arrives at every possible point of the thread's work on packet 1 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#define likely(x) (x)
#define unlikely(x) (x)
#define qdf_unlikely(x) (x)
#define qdf_likely(x) (x)
#define dp_debug(...) do{}while(0)
#define dp_err(...) do{}while(0)
#define dp_alert(...) do{}while(0)
#define QDF_BUG(x) do{}while(0)
#define QDF_STATUS_SUCCESS 0
#define QDF_STATUS_E_FAILURE 16
#define QDF_STATUS_E_GRO_DROP 40
typedef int QDF_STATUS;
#define EFAULT 14
#define ERESTARTSYS 512
#define QDF_STATUS_E_INVAL 22
#define dp_info(...) ((void)0)
#define QDF_DEBUG_PANIC(...) ((void)0)
#define qdf_set_user_nice(...) ((void)0)
#define qdf_set_wake_up_idle(...) ((void)0)
enum {DP_RX_THREADS_RUNNING, DP_RX_THREADS_SUSPENDING, DP_RX_THREADS_SUSPENDED, DP_RX_THREADS_INVALID};
#define DP_RX_TM_MAX_REO_RINGS 4
enum {RX_POST_EVENT,RX_SUSPEND_EVENT,RX_SHUTDOWN_EVENT,RX_VDEV_DEL_EVENT};
enum dp_rx_gro_flush_code {DP_RX_GRO_NOT_FLUSH=0,DP_RX_GRO_NORMAL_FLUSH,DP_RX_GRO_LOW_TPUT_FLUSH};
enum {PLD_BUS_WIDTH_IDLE=1,PLD_BUS_WIDTH_LOW};
#define PKT_HASH_TYPE_L4 3
typedef int gro_result_t; enum {GRO_NORMAL=3,GRO_DROP=4};
struct sk_buff {struct sk_buff *next,*ext; int n,ctx,vdev,id;}; typedef struct sk_buff *qdf_nbuf_t;
#define QDF_NBUF_CB_RX_NUM_ELEMENTS_IN_LIST(s) ((s)->n)
#define QDF_NBUF_CB_RX_CTX_ID(s) ((s)->ctx)
#define QDF_NBUF_CB_RX_VDEV_ID(s) ((s)->vdev)
#define QDF_NBUF_CB_RX_FLOW_ID(s) 0
#define skb_set_hash(...) do{}while(0)
/* Model separate CPUs or defer the producer until local BHs are enabled. */
static int step, inject_at, bh_off, producer_pending, producer_running, remote, wakes;
static const char *point, *injected;
static int injected_bh;
static void packet2(void);

static void hook_at(const char *where)
{
    if (producer_running)
        return;
    if (step++ == inject_at) {
        producer_pending = 1;
        point = where;
    }
    if (producer_pending && (remote || !bh_off)) {
        injected = point;
        injected_bh = bh_off;
        producer_pending = 0;
        producer_running = 1;
        packet2();
        producer_running = 0;
    }
}
#define hook() hook_at(__func__)
static void local_bh_disable(void) { bh_off++; hook(); }
static void local_bh_enable(void) { bh_off--; hook(); }

typedef struct {int v;} qdf_atomic_t;
static int qdf_atomic_read(qdf_atomic_t *a) { hook(); return a->v; }
static void qdf_atomic_set(qdf_atomic_t *a, int v) { hook(); a->v = v; hook(); }
static int atomic_xchg(qdf_atomic_t *a, int v)
{
    int old;
    hook();
    old = a->v;
    a->v = v;
    hook();
    return old;
}
#define smp_mb__before_atomic() hook_at("publish barrier")
static int qdf_atomic_test_bit(int b, unsigned long *w) { hook(); return (*w >> b) & 1; }
static void qdf_set_bit(int b, unsigned long *w) { hook(); *w |= 1ul << b; hook(); }
static void qdf_atomic_clear_bit(int b, unsigned long *w) { hook(); *w &= ~(1ul << b); hook(); }
#define qdf_clear_bit qdf_atomic_clear_bit
static int qdf_atomic_test_and_clear_bit(int b, unsigned long *w)
{
    hook();
    int was_set = (*w >> b) & 1;
    *w &= ~(1ul << b);
    hook();
    return was_set;
}

typedef int qdf_wait_queue_head_t;
typedef int qdf_event_t;
static void qdf_event_set(qdf_event_t *event);
static void qdf_wait_single_event(qdf_event_t *event, int timeout);
static void qdf_wake_up_interruptible(qdf_wait_queue_head_t *queue) { wakes++; hook(); }

/* One wake during a condition check makes the modeled waiter retest. */
#define qdf_wait_queue_interruptible(queue, condition) ({ \
    int before, ready; \
    do { before = wakes; ready = (condition); } while (!ready && before != wakes); \
    ready ? 0 : -ERESTARTSYS; \
})
#define qdf_get_current_comm() ""
#define qdf_get_current_pid() 0
struct list{struct sk_buff *h,*t;};
struct napi_struct{int (*poll)(void); struct list rx_list; int rx_count;};
struct nq{struct sk_buff *h,*t;int l;};
struct dp_rx_tm_handle_cmn { int unused; };
struct dp_rx_thread;
struct dp_rx_tm_handle {
    struct dp_rx_tm_handle_cmn common;
    qdf_atomic_t allow_dropping;
    int state, num_dp_rx_threads;
    struct dp_rx_thread *rx_thread[1];
};
struct dp_txrx_handle_cmn{int x;};
struct dp_rx_thread{int id;unsigned long event_flag;qdf_atomic_t gro_flush_ind;struct nq nbuf_queue;qdf_wait_queue_head_t wait_q;
 void *task; qdf_event_t start_event, suspend_event,resume_event,vdev_del_event,shutdown_event;struct napi_struct napi;struct dp_rx_tm_handle_cmn*rtm_handle_cmn;
 struct{unsigned nbuf_queued[4],nbuf_queued_total,dropped_enq_fail,nbufq_max_len,nbuf_dequeued,dropped_invalid_os_rx_handles,nbuf_sent_to_stack,rx_nbufq_loop_yield,gro_flushes,gro_flushes_by_vdev_del;}stats;};
#define dp_rx_tm_walk_skb_list(x) do{}while(0)
#define dp_check_and_update_pending(x) do{}while(0)
#define qdf_nbuf_get_ext_list(s) ((s)->ext)
#define qdf_nbuf_append_ext_list(s,e,l) ((s)->ext=(e))
#define qdf_nbuf_set_next(s,x) ((s)->next=(x))
#define qdf_nbuf_next(s) ((s)->next)
#define qdf_nbuf_get_gso_segs(s) 0
static void qdf_nbuf_list_free(qdf_nbuf_t n){}
static void qdf_nbuf_queue_head_enqueue_tail(struct nq*q,qdf_nbuf_t s){s->next=0;if(q->t)q->t->next=s;else q->h=s;q->t=s;q->l++;}
static qdf_nbuf_t qdf_nbuf_queue_head_dequeue(struct nq*q){hook();qdf_nbuf_t s=q->h;if(s){q->h=s->next;if(!q->h)q->t=0;s->next=0;q->l--;}hook_at(s ? "after head dequeue" : "after empty dequeue");return s;}
#define qdf_nbuf_queue_head_qlen(q) ((q)->l)
/* ---- stack stand-ins: napi_gro_receive keeps up to 7 packets (gro_normal_batch 8) as net/core/gro.c does ---- */
static int delivered[12], order[12], count, full_flushes, bh_errors;
static void lput(struct list*l,qdf_nbuf_t s){s->next=0;if(l->t)l->t->next=s;else l->h=s;l->t=s;}
static void netif_receive_skb_list(struct list*l){for(qdf_nbuf_t s=l->h;s;s=s->next){ delivered[s->id]++; order[count++] = s->id; }}
static void qdf_init_list_head(struct list*l){l->h=l->t=0;}
#define CNT rx_count
#define LST rx_list
static int napi_gro_receive(struct napi_struct*n,struct sk_buff*s){lput(&n->LST,s);if(++n->CNT>=8){netif_receive_skb_list(&n->LST);qdf_init_list_head(&n->LST);n->CNT=0;}return GRO_NORMAL;}
static void napi_gro_flush(struct napi_struct *n, bool old)
{
    if (!bh_off)
        bh_errors++;
    full_flushes++;
    hook();
}
struct hdd_context{int level;struct{qdf_atomic_t rx_aggregation;int gro_force_flush[4];}dp_agg_param;};
struct hdd_adapter{struct hdd_context*hdd_ctx;qdf_atomic_t gro_disallowed;int gro_flushed[4];struct{struct{unsigned rx_gro_low_tput_flush;}tx_rx_stats;}hdd_stats;};
static int level; static int hdd_get_current_throughput_level(struct hdd_context*c){return level;}
#define HDD_IS_EXTRA_GRO_FLUSH_NECESSARY(r) ((r)!=GRO_DROP)
#define GRO_DROP_UPDATE_STATUS(r,s) do{}while(0)
typedef void*ol_osif_vdev_handle; typedef int*ol_txrx_soc_handle; typedef QDF_STATUS(*ol_txrx_rx_fp)(void*,qdf_nbuf_t);
static int socd; static struct dp_txrx_handle_cmn cmn; static struct hdd_context hc; static struct hdd_adapter ad={.hdd_ctx = &hc};
static struct dp_txrx_handle_cmn*dp_rx_thread_get_txrx_handle(void*x){return &cmn;}
static ol_txrx_soc_handle dp_txrx_get_soc_from_ext_handle(void*x){return &socd;}
static struct dp_rx_thread T; static QDF_STATUS stack(void*,qdf_nbuf_t);
static void cdp_get_os_rx_handles_from_vdev(void*s,int v,ol_txrx_rx_fp*f,void**o){*f=stack;*o=&ad;}

@FUNCTIONS@

static struct dp_rx_tm_handle tm;
static struct sk_buff packets[12];
static int mode, failures, controls, resume_waits, requeue_on_ack, teardown_waits;

static int (*volatile run_shutdown_worker)(void *) = dp_rx_thread_loop;

static int poll0(void) { return 0; }

static QDF_STATUS stack(void *adapter, qdf_nbuf_t packet)
{
    while (packet) {
        qdf_nbuf_t next = packet->next;
        hdd_gro_rx_bh_disable(adapter, &T.napi, packet);
        packet = next;
    }
    return QDF_STATUS_SUCCESS;
}

static void enqueue(int id)
{
    packets[id] = (struct sk_buff){.n = 1, .id = id};
    dp_rx_tm_thread_enqueue(&T, &packets[id]);
}

static void indication(int code)
{
    dp_rx_tm_thread_gro_flush_ind(&T, code);
}

static void receive(int id)
{
    enqueue(id);
    indication(mode);
}

static void packet2(void) { receive(2); }

static void check(bool passed, const char *label)
{
    controls++;
    printf("%s %s\n", passed ? "PASS" : "FAIL", label);
    failures += !passed;
}

static void post(int event)
{
    qdf_set_bit(event, &T.event_flag);
    qdf_wake_up_interruptible(&T.wait_q);
}

static void qdf_event_set(qdf_event_t *event)
{
    (*event)++;
    if (event == &T.vdev_del_event && requeue_on_ack) {
        check(delivered[1] && full_flushes == 1, "vdev ack follows forced full flush");
        receive(2);
    }
}

static void qdf_wait_single_event(qdf_event_t *event, int timeout)
{
    if (event == &T.resume_event) {
        resume_waits++;
        check(T.suspend_event == 1 && delivered[1], "suspend ack follows drain and flush");
        enqueue(2);
        indication(mode);
        check(!delivered[2] && T.nbuf_queue.l == 1 &&
              (T.event_flag & (1ul << RX_POST_EVENT)),
              "post is pending while waiting for resume");
        check(dp_rx_tm_resume(&tm) == 0 && *event == 1, "resume signals the parked RX worker");
    } else {
        teardown_waits++;
        run_shutdown_worker(&T);
        check(event == &T.shutdown_event && *event == 1, "teardown waits for worker shutdown");
    }
}

static void reset(int code)
{
    memset(&T, 0, sizeof(T));
    memset(&tm, 0, sizeof(tm));
    memset(&hc, 0, sizeof(hc));
    memset(&ad, 0, sizeof(ad));
    memset(delivered, 0, sizeof(delivered));
    ad.hdd_ctx = &hc;
    hc.dp_agg_param.rx_aggregation.v = 1;
    tm.rx_thread[0] = &T;
    tm.num_dp_rx_threads = 1;
    T.rtm_handle_cmn = &tm.common;
    T.task = &T;
    T.napi.poll = poll0;
    mode = code;
    /* Use the dynamic aggregation path without its per-packet idle flush. */
    level = PLD_BUS_WIDTH_LOW + 1;
    step = bh_off = producer_running = producer_pending = wakes = 0;
    count = full_flushes = bh_errors = resume_waits = requeue_on_ack = teardown_waits = 0;
    inject_at = -1;
    injected = NULL;
}

static void sweep(int code, int other_cpu)
{
    reset(code);
    receive(1);
    step = 0;
    dp_rx_thread_loop(&T);
    int steps = step, stuck = 0, tested = 0, bh_hits = 0;
    for (int i = 0; i < steps; i++) {
        reset(code);
        remote = other_cpu;
        receive(1);
        step = 0;
        inject_at = i;
        dp_rx_thread_loop(&T);
        if (!injected) {
            printf("FAIL injection point %d was missed\n", i);
            stuck++;
            continue;
        }
        tested++;
        bh_hits += !!injected_bh;
        if (count != 2 || order[0] != 1 || order[1] != 2 ||
            delivered[1] != 1 || delivered[2] != 1 || T.napi.rx_count ||
            T.nbuf_queue.l || T.gro_flush_ind.v || bh_errors || bh_off) {
            stuck++;
            printf("FAIL code=%d remote=%d step=%d %s bh=%d delivered=%d/%d buffered=%d\n",
                   code, other_cpu, i, injected, injected_bh, delivered[1],
                   delivered[2], T.napi.rx_count);
        }
    }
    printf("SWEEP code=%d remote=%d tested=%d bh_off=%d failures=%d\n",
           code, other_cpu, tested, bh_hits, stuck);
    failures += stuck + (other_cpu && !bh_hits);
}

int main(void)
{
    sweep(DP_RX_GRO_NORMAL_FLUSH, 0);
    sweep(DP_RX_GRO_NORMAL_FLUSH, 1);
    sweep(DP_RX_GRO_LOW_TPUT_FLUSH, 0);
    sweep(DP_RX_GRO_LOW_TPUT_FLUSH, 1);

    reset(DP_RX_GRO_NORMAL_FLUSH);
    post(RX_POST_EVENT);
    dp_rx_thread_loop(&T);
    check(!count && !full_flushes && !T.stats.gro_flushes, "empty post takes no GRO callback");

    reset(DP_RX_GRO_NORMAL_FLUSH);
    enqueue(1);
    dp_rx_thread_loop(&T);
    check(!count && T.napi.rx_count == 1 && !T.stats.gro_flushes,
          "enqueue-only wake drains FIFO without fabricating a flush");
    indication(mode);
    dp_rx_thread_loop(&T);
    check(count == 1 && order[0] == 1 && full_flushes == 1 && !T.napi.rx_count,
          "indication after worker idle wakes it and flushes once");

    reset(DP_RX_GRO_LOW_TPUT_FLUSH);
    for (int id = 1; id <= 8; id++)
        enqueue(id);
    dp_rx_thread_loop(&T);
    const int expected_order[] = {1, 2, 3, 4, 5, 6, 7, 8};
    check(count == 8 && !memcmp(order, expected_order, sizeof(expected_order)) && !full_flushes &&
          !T.stats.gro_flushes && T.stats.nbuf_dequeued == 8, "eight-packet FIFO GRO batch fast path");

    reset(DP_RX_GRO_NORMAL_FLUSH);
    T.napi.poll = NULL;
    indication(mode);
    dp_rx_thread_loop(&T);
    check(!count && !full_flushes && !T.gro_flush_ind.v, "no-poll indication has no NAPI callback");

    reset(DP_RX_GRO_LOW_TPUT_FLUSH);
    receive(1);
    dp_rx_thread_loop(&T);
    check(count == 1 && !full_flushes && T.stats.gro_flushes == 1, "low mode only flushes GRO_NORMAL");

    reset(DP_RX_GRO_NORMAL_FLUSH);
    enqueue(1);
    indication(DP_RX_GRO_NORMAL_FLUSH);
    indication(DP_RX_GRO_LOW_TPUT_FLUSH);
    dp_rx_thread_loop(&T);
    check(count == 1 && !full_flushes && T.stats.gro_flushes == 1,
          "publications before claim retain latest-mode coalescing");

    reset(DP_RX_GRO_LOW_TPUT_FLUSH);
    requeue_on_ack = 1;
    receive(1);
    post(RX_VDEV_DEL_EVENT);
    dp_rx_thread_loop(&T);
    check(count == 2 && order[0] == 1 && order[1] == 2 &&
          T.vdev_del_event == 1 && full_flushes == 1 &&
          T.stats.gro_flushes == 2 && !T.gro_flush_ind.v, "vdev requeue preserves the new low indication");

    reset(DP_RX_GRO_NORMAL_FLUSH);
    tm.state = DP_RX_THREADS_SUSPENDING;
    receive(1);
    post(RX_SUSPEND_EVENT);
    dp_rx_thread_loop(&T);
    check(resume_waits == 1 && tm.state == DP_RX_THREADS_RUNNING &&
          count == 2 && order[1] == 2 && full_flushes == 2,
          "worker drains a pending post after resume");

    reset(DP_RX_GRO_NORMAL_FLUSH);
    receive(1);
    post(RX_SUSPEND_EVENT);
    dp_rx_tm_shutdown(&tm);
    check(!count && !T.stats.gro_flushes && !T.stats.nbuf_dequeued &&
          T.nbuf_queue.l == 1 && T.suspend_event == 1 && !resume_waits &&
          teardown_waits == 1 && tm.state == DP_RX_THREADS_INVALID &&
          T.gro_flush_ind.v == DP_RX_GRO_NORMAL_FLUSH,
          "shutdown takes precedence over pending flush and suspend park");

    printf("SUMMARY controls=%d failures=%d\n", controls, failures);
    return failures != 0;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O2", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-Wall",
                        "-Wno-unused-function", "-Wno-unused-but-set-variable", "-Wno-unused-variable",
                        t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY controls=15 " in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print("\n".join(l for l in out.splitlines() if l.startswith(("FAIL", "SWEEP", "SUMMARY"))))
if rc:
    sys.exit("a flush request is lost")

claim = re.search(r"\t\tgro_flush_code = atomic_xchg\([^;]+;\n", functions).group()
drain = "\t\tdp_rx_thread_process_nbufq(rx_thread);\n"
flush = "\t\t\tdp_rx_thread_gro_flush(rx_thread, gro_flush_code);\n"
forced = "\t\t\tgro_flush_code = DP_RX_GRO_NORMAL_FLUSH;\n"
mistakes = {
    "claim after the queue": (claim + drain, drain + claim),
    "request wiped after the flush": (flush, "{" + flush + "\t\t\tqdf_atomic_set(&rx_thread->gro_flush_ind, 0);}\n"),
    "request read and not claimed": (claim, "\t\tgro_flush_code = qdf_atomic_read(&rx_thread->gro_flush_ind);\n"),
    "interface removal without its flush": (forced, "\t\t\t;\n"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
