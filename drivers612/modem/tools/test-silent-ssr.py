"""Host only. Pass a staged soc-repo directory. Never issues an ioctl.

Compiles the real functions from the tree against mocks and runs every
interleaving of requests, a modem crash, the recovery worker, and stop/boot.
The rproc_* actors mirror remoteproc_core.c of the ACK this tree builds against.
"""
import pathlib
import re
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1])
rp = root / 'drivers/remoteproc'
qr = (root / 'net/qrtr/af_qrtr.c').read_text()
pas = (rp / 'qcom_q6v5_pas.c').read_text()
q6 = (rp / 'qcom_q6v5.c').read_text()
hdr = (rp / 'qcom_q6v5.h').read_text()

# Replay the real dispatch for an unrecognized command and the Samsung ABI.
# Ordinary TIOC/SIOC branches require a live socket and are excluded.
dispatch = qr.split('static int qrtr_ioctl(', 1)[1].split('\n}', 1)[0]
before_lock = dispatch.split('int rc = 0;', 1)[1].split('lock_sock(sk);', 1)[0]
fallback = dispatch.split('default:', 1)[1].split('break;', 1)[0]
probe = """
#include <stdio.h>
#define ENOIOCTLCMD 515
#define QRTR_RIL_RESET 0x8024c800U
#define qrtr_ril_reset(p) 0
static int dispatch(unsigned int cmd) {
    int rc = 0;
""" + before_lock + fallback + """
    return rc;
}
int main(void) {
    if (dispatch(QRTR_RIL_RESET) != 0) {
        puts("FAIL silent modem request fell through QRTR");
        return 1;
    }
    return dispatch(QRTR_RIL_RESET ^ 1) != -ENOIOCTLCMD;
}
"""
with tempfile.TemporaryDirectory() as d:
    exe = d + '/dispatch'
    subprocess.run(['cc', '-x', 'c', '-o', exe, '-'], text=True, input=probe, check=True)
    subprocess.run([exe], check=True)


def function(src, name, optional=False):
    m = re.search(r'^(?:static |inline )*[a-z][\w ]*[ *]' + name + r'\([^;{]*\)\n\{.*?^\}\n', src, re.M | re.S)
    if not m:
        assert optional, name
        return ''
    return m.group(0)


enum = re.search(r'^enum qcom_q6v5_restart \{.*?^\};\n', hdr, re.M | re.S)
code = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <ucontext.h>
typedef unsigned int u32;
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define __user
#define HZ 1
#define UINT_MAX (~0U)
#define BIT(n) (1U << (n))
#define CAP_NET_ADMIN 12
#define KUIDT_INIT(x) (x)
#define QCOM_SMEM_HOST_ANY 0
#define IS_ERR(p) (0)
#define EXPORT_SYMBOL_GPL(x)
#define container_of(p,t,m) ((t *)((char *)(p) - __builtin_offsetof(t, m)))
enum rproc_crash_type { RPROC_MMUFAULT, RPROC_WATCHDOG, RPROC_FATAL_ERROR };
enum { RPROC_OFFLINE, RPROC_SUSPENDED, RPROC_RUNNING, RPROC_CRASHED };
struct completion { int done; };
struct rproc_subdev { int (*start)(struct rproc_subdev *); };
struct device_node { int phandle; } node = {7};
struct work_struct { int unused; };
struct rproc { int lock, state; bool recovery_disabled; void *priv; struct work_struct crash_handler; struct { void *parent; } dev; struct { void *stop; } *ops; };
''' + (enum.group(0) if enum else '') + r'''
struct qcom_q6v5 {
    void *dev; struct rproc *rproc; int state; unsigned stop_bit; int handover_irq; void *path;
    struct rproc_subdev *ssr_subdev; struct work_struct crash_handler;
    bool handover_issued; struct completion start_done, stop_done, subsys_booted;
    int crash_reason, crash_stack; unsigned smem_host_id; bool running;
    unsigned long long seq, crash_seq; bool early_boot, always_ssr; int ws;
''' + ('    int restart_lock; enum qcom_q6v5_restart restart; unsigned long restart_claim; u32 stop_reason; struct rproc_subdev restart_subdev;\n' if enum else '') + r'''
};
struct qcom_adsp { struct qcom_q6v5 q6v5; void *sysmon; u32 ril_stop_reason; bool subsys_recovery_disabled; };
struct qcom_sysmon;

static struct qcom_adsp adsp;
static struct rproc rp;
static struct rproc_subdev ssr;
static int adsp_stop(void) { return 0; }
static typeof(*((struct rproc *)0)->ops) ops = {adsp_stop};
static int uid, cap, loaded, dt, bound, refs, atomic;

/* Observations, independent of the state the code keeps. */
static int gen, serving, restarts, pending, queued, panics, timeouts, blocked, early, uevents;
static unsigned bits, seen;
static int awake, awake_core;
static bool dies_on_stop;
#define GENS 12
static int trigger[GENS], late[GENS], stopped_orderly;
/* The worker already waits on rproc->lock when an orderly stop discards queued work. */
static bool waiting_worker, overtaken, unannounced;
static bool leaving;	/* orderly stop until the next start began */
struct req { int gen, serving, down, ret, done, seen; } rq[3];
static int crash_gen;
static int me;
static struct req *cur[8];
static bool waiting[8];	/* for rproc->lock */

static void step(void);
static void fail(const char *why);
static void arrive(void) {
    struct req *r = cur[me];
    if (!r || r->seen) return;
    r->seen = 1; r->gen = gen; r->serving = serving; r->down = leaving;
    if (serving) trigger[gen]++;
}
#define spin_lock_irq(l) (arrive(), (*(l) ? fail("spinlock recursion") : (void)0), *(l) = 1, atomic++)
#define spin_unlock_irq(l) (*(l) = 0, atomic--, step())
#define spin_lock_irqsave(l, f) ((void)(f = 0), spin_lock_irq(l))
#define spin_unlock_irqrestore(l, f) spin_unlock_irq(l)
static void mutex_lock(int *l) {
    arrive();
    if (atomic) fail("mutex in atomic context");
    if (*l && cur[me]) blocked++;
    while (*l) { waiting[me] = true; step(); }
    waiting[me] = false;
    *l = 1;
}
static void mutex_unlock(int *l) { *l = 0; step(); }
#define dev_err(d, ...) step()
#define dev_info(d, ...) step()
#define trace_rproc_qcom_event(...) ((void)0)
#define dev_name(d) ""
#define get_cycles() 0ULL
#define complete(c) ((void)((c)->done = 1))
#define completion_done(c) ((c)->done)
#define reinit_completion(c) ((c)->done = 0)
#define icc_set_bw(...) 0
#define q6v5_load_state_toggle(...) 0
#define enable_irq(i) ((void)0)
#define disable_irq(i) ((void)0)
#define qcom_sysmon_shutdown_acked(s) false
#define qcom_q6v5_conditional_recovery(q, m) ((void)0)
#define __pm_stay_awake(w) (awake = 1)
#define __pm_relax(w) (awake = 0)
#define pm_relax(d) (awake_core = 0)
#define system_unbound_wq 0
static char *smem(void) { step(); return "crash"; }
#define qcom_smem_get(h, i, l) (*(l) = 5, smem())
static void qcom_notify_early_ssr_clients(struct rproc_subdev *s) { (void)s; if (atomic) fail("sleeping notifier in atomic context"); early++; step(); }
#define qcom_q6v5_send_modem_crash_uevent(q, t, c) ((void)uevents++)
static void rproc_report_crash(struct rproc *r, enum rproc_crash_type t) { (void)r; (void)t; pending = 1; queued++; awake_core = 1; }
static bool cancel_work(struct work_struct *w) { bool was = pending; (void)w; if (atomic) fail("cancel in atomic context"); pending = 0; return was; }
#define queue_work(q, w) (panics++)
static void qcom_smem_state_update_bits(int s, unsigned m, unsigned v) {
    (void)s;
    bits = (bits & ~m) | (v & m);
    if (bits & 1) seen = bits;
}
static irqreturn_t q6v5_fatal_interrupt(int irq, void *data);
static int wait_for_completion_timeout(struct completion *c, int t) {
    (void)t;
    if (dies_on_stop) q6v5_fatal_interrupt(0, &adsp.q6v5);
    else c->done = 1;
    step();
    if (!c->done) timeouts++;
    return c->done;
}
#define uid_eq(a, b) ((a) == (b))
#define current_euid() uid
#define capable(c) cap
#define copy_from_user(d, s, n) ((s) ? (memcpy(d, s, n), 0) : 1)
#define symbol_get(x) (loaded ? x : NULL)
#define symbol_put(x) ((void)0)
#define of_find_compatible_node(a, b, c) (strcmp(c, "qcom,yupik-modem-pas") ? (fail("compatible"), &node) : dt ? &node : NULL)
#define of_node_put(n) ((void)0)
#define rproc_get_by_phandle(p) (bound ? (refs++, &rp) : NULL)
#define rproc_put(r) (refs--)
'''
for name in ('q6v5_claim_crash', 'q6v5_announce_crash', 'q6v5_queue_recovery', 'qcom_q6v5_request_restart',
             'q6v5_restart_done'):
    code += function(q6, name, optional=True)
for name in ('qcom_q6v5_prepare', 'qcom_q6v5_unprepare', 'q6v5_wdog_interrupt', 'q6v5_fatal_interrupt',
             'qcom_q6v5_request_stop'):
    code += function(q6, name)
code += function(pas, 'yupik_ril_silent_ssr')
code += qr[qr.index('struct qrtr_ril_request {'):qr.index('static int qrtr_ioctl(')]
stop = function(pas, 'adsp_stop')
first = 'if (adsp->ril_stop_reason)'
first = first if first in stop else 'ret = qcom_q6v5_request_stop('
code += 'static void pas_stop(struct qcom_adsp *adsp) { int ret;\n'
code += stop[stop.index(first):stop.index('if (ret == -ETIMEDOUT)')] + '(void)ret;\n'
code += r'''
    if (rp.state == RPROC_CRASHED) restarts++;
    else overtaken = waiting_worker;	/* past the point where the stop discards queued work */
    serving = 0;
    step();
    qcom_q6v5_unprepare(&adsp->q6v5);
    adsp->q6v5.seq++;
}
static void core_stop(void) {	/* rproc_stop */
    step();
    pas_stop(&adsp);
    rp.state = RPROC_OFFLINE;
    step();
}
static void core_start(void) {	/* rproc_start */
    qcom_q6v5_prepare(&adsp.q6v5);
    leaving = false;
    step();
    adsp.q6v5.seq++;
    step();
    /* The last subdevice and RUNNING follow each other under rproc->lock. */
    gen++;
    if (gen >= GENS) fail("endless restarts");
    serving = 1;
#ifdef TRACKED
    int spins = atomic;
    q6v5_restart_done(&adsp.q6v5.restart_subdev);
    if (atomic != spins) fail("lock imbalance");
#endif
    rp.state = RPROC_RUNNING;
}
static void core_worker(void) {	/* rproc_crash_handler_work, rproc_trigger_recovery */
    pending = 0;
    waiting_worker = true;
    step();
    mutex_lock(&rp.lock);
    bool stale = overtaken;
    waiting_worker = overtaken = false;
    if (rp.state == RPROC_CRASHED || rp.state == RPROC_OFFLINE) { mutex_unlock(&rp.lock); awake_core = pending; return; }
    if (stale && !trigger[gen]) late[gen]++;
    rp.state = RPROC_CRASHED;
    mutex_unlock(&rp.lock);
    if (rp.recovery_disabled) return;
    mutex_lock(&rp.lock);
    if (rp.state == RPROC_CRASHED) { core_stop(); core_start(); }
    mutex_unlock(&rp.lock);
    awake_core = pending;
}

/* Actors as coroutines. A run is a list of choices, replayed for every interleaving. */
enum { W, R1, R2, CRASH, DOG, STOP, DEBUGFS, N };
static ucontext_t sched, ctx[N];
static char stacks[N][65536];
static bool alive[N], running, parked;	/* parked: the worker waits for work */
static int request_id = 1;
static int choice[4096], width[4096], depth, len, last, budget, bound_max;
static const char *scenario;
static long runs, spurious, waits;
static void step(void) {
    if (atomic || !running) return;	/* a spinlock holder cannot be observed */
    swapcontext(&ctx[me], &sched);
}
static void fail(const char *why) {
    printf("FAIL %s: %s (restarts %d, returns %d %d, run %ld)\n", scenario, why, restarts, rq[0].ret, rq[1].ret, runs);
    exit(1);
}
/* Every kind of failure once per scenario, so one defect does not hide another. */
static int failures;
static void bad(const char *why) {
    static const char *known[256];
    static const char *where[256];
    for (int i = 0; i < failures; i++) if (known[i] == why && where[i] == scenario) return;
    printf("FAIL %s: %s (restarts %d, returns %d %d, run %ld)\n", scenario, why, restarts, rq[0].ret, rq[1].ret, runs);
    known[failures] = why; where[failures++] = scenario;
}
static void actor(void) {
    struct qrtr_ril_request q = {"modem", "", request_id};
    int i = me;
    switch (i) {
    case W: for (;;) { while (!pending) { parked = true; step(); } parked = false; core_worker(); }
    case R1: case R2:
        cur[i] = &rq[i - R1];
        rq[i - R1].ret = qrtr_ril_reset(&q);
        rq[i - R1].done = 1; cur[i] = NULL;
        break;
    case CRASH: case DOG:
        if (serving && adsp.q6v5.running) {	/* fires on a live modem */
            crash_gen = gen; trigger[gen]++;
            (i == CRASH ? q6v5_fatal_interrupt : q6v5_wdog_interrupt)(0, &adsp.q6v5);
        }
        break;
    case DEBUGFS:	/* the core's crash file reports without a claim */
        if (serving && rp.state == RPROC_RUNNING) {
            crash_gen = gen; trigger[gen]++; unannounced = true;
            rproc_report_crash(&rp, RPROC_FATAL_ERROR);
        }
        break;
    case STOP:
        mutex_lock(&rp.lock);
        if (rp.state == RPROC_RUNNING) {
            stopped_orderly = 1; trigger[gen]++; leaving = true;
            core_stop();
            mutex_unlock(&rp.lock);
            mutex_lock(&rp.lock);
            if (rp.state == RPROC_OFFLINE) core_start();
        }
        mutex_unlock(&rp.lock);
    }
    alive[i] = false;
    swapcontext(&ctx[i], &sched);
}
static void reset(void) {
    memset(&adsp, 0, sizeof(adsp)); memset(&rp, 0, sizeof(rp)); memset(rq, 0, sizeof(rq));
    memset(trigger, 0, sizeof(trigger)); memset(late, 0, sizeof(late)); memset(cur, 0, sizeof(cur)); memset(waiting, 0, sizeof(waiting));
    rp.ops = &ops; rp.priv = &adsp; adsp.q6v5.rproc = &rp; adsp.q6v5.ssr_subdev = &ssr;
    uid = 1001; cap = loaded = dt = bound = 1;
    refs = atomic = gen = serving = restarts = pending = queued = panics = timeouts = blocked = early = uevents = 0;
    stopped_orderly = 0; waiting_worker = overtaken = leaving = unannounced = false; awake = awake_core = 0; crash_gen = -1; bits = 0x80; seen = 0; running = false;
    core_start();
    gen = 0;
}
static void verify(void) {
    if (refs || rp.lock || pending) bad("leaked reference, lock or work");
    if (rp.state != RPROC_RUNNING || !serving) bad("modem left down");
    if (bits != 0x80 || adsp.ril_stop_reason) bad("stop bits left set");
    for (int g = 0; g < gen; g++)
        if (!trigger[g] && !late[g]) bad("second restart without a new request or crash");
    for (int g = 0; g < GENS; g++) spurious += late[g];
    for (int i = 0; i < 2; i++) {
        if (!rq[i].done) continue;
        if (rq[i].down ? rq[i].ret != -ENODEV && rq[i].ret : rq[i].ret) bad("request while up or restarting returned an error");
        if (!rq[i].ret && !rq[i].down && !(gen > rq[i].gen)) bad("accepted request never restarted the modem");
    }
    if (crash_gen >= 0 && gen <= crash_gen) bad("crash never recovered");
    if (timeouts) bad("waited out the stop handshake of a dead modem");
    if (!stopped_orderly && !unannounced && early < restarts) bad("restart without the early crash notification");
    if (!stopped_orderly && !unannounced && uevents < restarts) bad("restart without the crash uevent");
    if (awake_core) bad("wakelock of the recovery leaked");
    if (panics) bad("kernel panic queued");
    if (blocked) bad("request blocked on a running restart");
#ifdef TRACKED
    if (adsp.q6v5.restart != QCOM_Q6V5_UP || adsp.q6v5.stop_reason) bad("lifecycle did not end in UP");
#endif
}
static void explore(const char *name, unsigned actors, int preemptions, bool dies, bool disabled) {
    scenario = name; bound_max = preemptions; dies_on_stop = dies; len = 0; runs = spurious = 0;
    for (;;) {
        reset();
        rp.recovery_disabled = disabled;
        for (int i = 0; i < N; i++) {
            if (!(alive[i] = i == W || (actors & BIT(i)))) continue;
            getcontext(&ctx[i]);
            ctx[i].uc_stack.ss_sp = stacks[i]; ctx[i].uc_stack.ss_size = sizeof(stacks[i]);
            makecontext(&ctx[i], actor, 0);
        }
        running = true; depth = 0; last = -1; budget = bound_max;
        parked = true;
        for (;;) {
            int can[N], n = 0;
            /* The current actor first, so choice 0 is no preemption. */
            for (int k = 0; k <= N; k++) {
                int i = k ? k - 1 : last;
                if (i < 0 || (k && i == last) || !alive[i] || (waiting[i] && rp.lock)) continue;
                if (i == W && parked && !pending) continue;
                can[n++] = i;
            }
            if (!n) break;
            bool forced = last < 0 || can[0] != last;
            int max = forced || budget > 0 ? n : 1;
            int c = 0;
            if (depth < len) c = choice[depth];
            else { choice[depth] = 0; len = depth + 1; }
            width[depth++] = max;
            if (depth >= 4096) fail("no progress");
            me = can[c];
            if (c && !forced) budget--;
            swapcontext(&sched, &ctx[me]);
            last = me;
        }
        running = false;
        verify();
        runs++;
        for (len = depth; len > 0 && choice[len - 1] + 1 >= width[len - 1]; len--);
        if (!len) break;
        choice[len - 1]++;
    }
    printf("  %-52s %8ld interleavings, %ld with a late restart after stop and boot\n", name, runs, spurious);
}
static int call(int id, const char *reason) {
    struct qrtr_ril_request q = {"modem", "", id};
    strcpy(q.reason, reason);
    return qrtr_ril_reset(&q);
}
#define check(x) do { if (!(x)) bad(#x); } while (0)
int main(void) {
    struct qrtr_ril_request q = {"modem", "", 1};
    scenario = "one request";
    check(QRTR_RIL_RESET == 0x8024c800 && sizeof(q) == 36);
#define BAD(x, v) do { reset(); x = v; check(qrtr_ril_reset(&q) < 0); check(!refs && !rp.lock && !queued && !early); } while (0)
    BAD(uid, 2000); BAD(cap, 0); BAD(loaded, 0); BAD(dt, 0); BAD(bound, 0); BAD(ops.stop, NULL); ops.stop = adsp_stop;
    reset(); check(qrtr_ril_reset(NULL) == -EFAULT);
    for (int i = 0; i < 5; i++) { ((unsigned char *)&q)[i] ^= 1; reset(); check(qrtr_ril_reset(&q) < 0 && !queued); ((unsigned char *)&q)[i] ^= 1; }
    /* Reason bits as 5.4: 5 silent, 4 crash. Set for the stop request, cleared after it. */
    for (int id = 0; id < 2; id++) {
        reset(); dies_on_stop = false;
        check(!call(id, "CP_CRASH") && queued == 1);
        core_worker();
        check(restarts == 1 && gen == 1 && seen == (0x81u | (id ? 0x20 : 0x10)) && bits == 0x80);
        check(!call(id, "") && queued == 2);	/* after completion: a new restart */
        core_worker();
        check(restarts == 2 && gen == 2);
    }
    explore("one request", BIT(R1), 99, false, false);
    explore("one request, modem dies instead of stop-ack", BIT(R1), 99, true, false);
    explore("two overlapping requests", BIT(R1) | BIT(R2), 99, false, false);
    explore("request racing a fatal error", BIT(R1) | BIT(CRASH), 99, false, false);
    explore("request racing a watchdog", BIT(R1) | BIT(DOG), 4, false, false);
    explore("two requests and a crash", BIT(R1) | BIT(R2) | BIT(CRASH), 4, false, false);
    explore("fatal error and watchdog together", BIT(CRASH) | BIT(DOG), 99, false, false);
    explore("request racing stop and boot", BIT(R1) | BIT(STOP), 5, false, false);
    explore("two requests racing stop and boot", BIT(R1) | BIT(R2) | BIT(STOP), 3, false, false);
    explore("two requests, a crash, stop and boot", BIT(R1) | BIT(R2) | BIT(CRASH) | BIT(STOP), 2, false, false);
    explore("crash racing stop and boot", BIT(CRASH) | BIT(DOG) | BIT(STOP), 4, false, false);
    explore("request racing the debugfs crash file", BIT(R1) | BIT(DEBUGFS), 99, false, false);
    explore("silent request, restart level SYSTEM", BIT(R1), 99, false, true);
    explore("two silent requests, restart level SYSTEM", BIT(R1) | BIT(R2), 99, false, true);
    /* 5.4 resets the SoC for a reported crash at level SYSTEM. */
    scenario = "reported crash, restart level SYSTEM";
    reset(); rp.recovery_disabled = true; check(!call(0, "X") && panics == 1 && !queued);
    /* Down: nothing to restart. */
    scenario = "modem down";
    reset(); mutex_lock(&rp.lock); core_stop(); mutex_unlock(&rp.lock);
    check(call(1, "") == -ENODEV && !queued && !early);
    if (failures) { printf("%d kinds of failure\n", failures); return 1; }
    puts("Late: a recovery already waiting on rproc->lock when an orderly stop and boot overtake it restarts the new modem once.");
    puts("PASS permission, names, reason bits, joined requests, all explored interleavings, restart level SYSTEM");
}
'''
code = code.replace('#ifdef TRACKED', '#if %d' % bool(enum))
with tempfile.TemporaryDirectory() as d:
    exe = d + '/test'
    subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wno-unused', '-Wno-implicit-fallthrough', '-x', 'c', '-o', exe, '-'],
                   text=True, input=code, check=True)
    r = subprocess.run([exe])
    if r.returncode:
        raise SystemExit(f'test-silent-ssr failed ({r.returncode})')
