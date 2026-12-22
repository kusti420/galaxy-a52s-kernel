#!/usr/bin/env python3
"""Exercise rmnet PM, packet and polling code against a single-threaded queue.

Based on the kernel-loop suspend harness. Run directly or pass qmi_rmnet.c.
This checks callback ordering, not scheduling or modem firmware behavior.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(__file__).parent / "src/datarmnet/core/qmi_rmnet.c"
source = Path(sys.argv[1]) if len(sys.argv) > 1 else source
s = source.read_text()
wda = source.with_name('wda_qmi.c').read_text()


def fn(sig, text=s):
    start = text.index(sig)
    return text[start:text.index("\n}\n", start) + 3]


cb = fn('static int qmi_rmnet_pm_notify_cb(struct notifier_block *notifier,\n\t\tunsigned long pm_event, void *unused)\n{')
chk = fn('static void qmi_rmnet_check_stats_2(struct work_struct *work)\n{')
restart = fn('static void qmi_rmnet_work_restart(void *port)\n{')
maybe = fn('void qmi_rmnet_work_maybe_restart(void *port, void *desc, struct sk_buff *skb)\n{')

legacy = fn('static void qmi_rmnet_check_stats(struct work_struct *work)\n{')
helpers = ''.join(fn(signature) for signature in (
    'static void qmi_rmnet_ps_idle(',
    'static void qmi_rmnet_ps_refresh(',
    'static bool qmi_rmnet_ps_reconcile(',
) if signature in s)
transport = (fn('static int wda_set_powersave_mode_req(', wda)
             + fn('int wda_set_powersave_mode(', wda)
             + (fn('static int qmi_rmnet_wda_ps(') if 'static int qmi_rmnet_wda_ps(' in s else '')
             + fn('int qmi_rmnet_set_powersave_mode('))
# Split teardown only at the grace period so the single-threaded scheduler
# can resume the extracted tail after the last SRCU reader exits.
teardown = fn('void qmi_rmnet_work_exit(void *port)\n{')
prefix, tail = teardown.split('synchronize_srcu(&qmi_info_srcu);')
headers = r'''

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64;
typedef uint8_t u8;
enum { PM_SUSPEND_PREPARE = 3, PM_POST_SUSPEND = 4 };
enum { NOTIFY_DONE = 0 };
enum { PS_WORK_ACTIVE_BIT = 0 };
#define READ_ONCE(v) (v)
#define PS_WORK_ACTIVE 1UL
#define PS_WORK_PACKET 2UL
static unsigned long xchg(unsigned long *p, unsigned long value) {
    unsigned long old = *p;
    *p = value;
    return old;
}
static unsigned long cmpxchg(unsigned long *p, unsigned long expected, unsigned long value) {
    unsigned long old = *p;
    if (old == expected)
        *p = value;
    return old;
}
#define NO_DELAY 0
#define PS_INTERVAL_JF 250
#define unlikely(x) (x)
#define smp_mb()
#define pr_err(...)
#define rcu_read_lock()
#define rcu_read_unlock()
static int readers, draining, freed, race, stale, cancels;
static void finish_exit(void *port);
static void begin_exit(void *port);
static void unlock_reader(void);
#define srcu_read_lock(x) (++readers)
#define srcu_read_unlock(x, i) unlock_reader()
#define srcu_dereference(p, s) (p)
#define container_of(p, t, m) ((t *)(p))
#define to_delayed_work(w) (w)
#define trace_dfc_pm_event(x)
struct notifier_block {
    int x;
};
struct work_struct {
    int x;
};
struct rmnet_port {
    int x;
};
struct qmi_info {
    bool ps_enabled, ps_ignore_grant, dl_msg_active;
    unsigned long ps_work_active;
    void *wda_client;
    void *port;
};
struct rmnet_powersave_work {
    struct work_struct work;
    void *port;
    u64 old_rx_pkts, old_tx_pkts;
    bool wda_entry_unconfirmed;
};
static struct rmnet_port P;
static struct qmi_info Q;
static struct rmnet_powersave_work W = {.port = &P}, *rmnet_work = &W;
static struct qmi_info *qmi_info_srcu_ptr = &Q;
static int qmi_info_srcu;
static bool rmnet_work_quit, rmnet_work_inited = true, dfc_qmap = true;
static u8 ps_bearer_id[32];
static void *rmnet_ps_wq;
static int queued = -1, cmds, inject, failed, inactive, notified, refresh, queried;
static void packet(void);
static bool rmnet_all_flows_enabled(void *p) {return true;}
static void rmnet_enable_all_flows(void *p) {}
static void qmi_rmnet_query_flows(void *q) {if (!dfc_qmap) refresh++;}
struct rmnet_endpoint {void *egress_dev;} endpoint;
struct rmnet_bearer_map {int bearer_id, seq;} bearers[]={{1,2},{2,3}};
struct qos_info {int x;} mock_qos;
#define hash_for_each_rcu(table,bkt,ep,member) for(ep=&endpoint;ep;ep=NULL)
#define list_for_each_entry(b,head,member) for(b=bearers;b<bearers+2;b++)
#define qmi_rmnet_log_stopped(...)
#define spin_lock_bh(l)
#define spin_unlock_bh(l)
#define rmnet_get_qos_pt(d) (&mock_qos)
#define DFC_ACK_TYPE_THRESHOLD 2
static void dfc_qmap_send_ack(struct qos_info *qos, int id, int seq, int type) {
    if (!Q.ps_ignore_grant && dfc_qmap && type == DFC_ACK_TYPE_THRESHOLD)
        queried |= 1 << id;
}
static u64 RX;
static void cancel_delayed_work_sync(struct work_struct *w) {
    cancels++;
    if (race) {
        race = 0;
        begin_exit(&P);
        /* PM just obtained the work address. Can exit free it before use? */
        stale += freed;
    }
    queued = -1;
}
static void queue_delayed_work(void *q, struct work_struct *w, int d) {
    if (queued < 0)
        queued = d;
}
static void set_bit(int b, unsigned long *p) { *p |= 1ul << b; }
static void clear_bit(int b, unsigned long *p) { *p &= ~(1ul << b); }
struct sk_buff;
static bool test_bit(int b, unsigned long *p) { return !!(*p & (1ul << b)); }
static bool test_and_set_bit(int b, unsigned long *p) {
    bool was = test_bit(b, p);
    set_bit(b, p);
    return was;
}
#define rmnet_module_hook_aps_data_active(...) ((void)0)
static int dfc_qmap_set_powersave(u8 e, u8 n, u8 *b) {
    cmds++;
    if (e && inject == 2) packet();
    return e && failed ? -5 : 0;
}
/* Production WDA request and wait, with a separate modem-side state. */
#include <errno.h>
#include <stdlib.h>
#define kzalloc(n,g) calloc(1,n)
#define kfree free
#define PS_MAX_BEARERS 32
#define QMI_RESULT_SUCCESS_V01 0
#define trace_wda_set_powersave_mode(e)
struct wda_qmi_data {void *rmnet_port;} client = {&P};
struct wda_set_powersave_mode_req_msg_v01 {
    u8 powersave_control_flag, allow_dfc_notify_valid, allow_dfc_notify;
    u8 allow_bearer_id_list_valid, allow_bearer_id_list_len, allow_bearer_id_list[32];
    u8 auto_shut_allow_bearer_valid, auto_shut_allow_bearer;
};
struct wda_set_powersave_mode_resp_msg_v01 {struct {int result;} resp;};
struct qmi_txn {struct wda_set_powersave_mode_resp_msg_v01 *reply;};
enum {NORMAL, SEND_TIMEOUT, REJECT, DROP_ENTRY, DROP_EXIT, REPLY_DECODE};
static int fault, modem, exits, off, waits;
#define qmi_txn_init(h,t,ei,r) (((t)->reply = (r)), 0)
#define qmi_txn_cancel(t) ((void)0)
#define qmi_send_request(h,d,t,id,len,ei,r) send_request((r)->powersave_control_flag)
static int send_request(int e) {
    cmds++;
    if (e && inject == 2) packet();
    if (e && failed) return -5;
    if (fault == SEND_TIMEOUT) return -ETIMEDOUT;
    if (!e) exits++;
    if (fault != REJECT) modem = e;
    return 0;
}
#define qmi_txn_wait(t,timeout) wait_response(t)
static int wait_response(struct qmi_txn *t) {
    waits++;
    if (fault == REJECT) t->reply->resp.result = 1;
    if (fault == REPLY_DECODE) return -EBADMSG;
    if (fault == DROP_ENTRY || fault == DROP_EXIT) return -ETIMEDOUT;
    return 0;
}
static void rmnet_module_hook_aps_data_inactive(void) {inactive++;}
static void rmnet_prepare_ps_bearers(void *p, u8 *n, u8 *b) {}
static int rmnet_get_powersave_notif(void *p) { return 1; }
static void qmi_rmnet_ps_on_notify(void *p) {notified++;}
static void qmi_rmnet_ps_off_notify(void *p) {off++;}
static void *rmnet_get_qmi_pt(void *p) { return &Q; }
static void rmnet_get_packets(void *p, u64 *r, u64 *t) {
    *r = RX;
    *t = 0;
    if (inject == 1) packet();
}
'''

lifecycle = r'''
static struct qmi_info *qmi_info_ptr = &Q;
#define RCU_INIT_POINTER(p,v) ((p) = (v))
#define synchronize_rcu() ((void)0)
#define destroy_workqueue(q) ((void)0)
#define qmi_rmnet_work_set_active(p,v) (Q.ps_work_active = (v))
#undef kfree
#define kfree(p) (freed++)
''' + prefix.replace('qmi_rmnet_work_exit', 'begin_exit') + r'''
    if (readers) draining = 1;
    else finish_exit(port);
}
static void finish_exit(void *port) {
    draining = 0;
''' + tail + r'''
static void unlock_reader(void) {
    if (!--readers && draining) finish_exit(&P);
}
'''
tests = r'''

static void packet(void) {
    RX++;
    qmi_rmnet_work_maybe_restart(&P, NULL, NULL);
}
static void run(void) {
    if (queued >= 0) {
        queued = -1;
        qmi_rmnet_check_stats_2(&W.work);
    }
}
static int suspend(void) {
    int c = cmds;
    qmi_rmnet_pm_notify_cb(0, PM_SUSPEND_PREPARE, 0);
    int r = cmds - c;
    qmi_rmnet_pm_notify_cb(0, PM_POST_SUSPEND, 0);
    return r;
}
int main(void) {
    int bad = 0;
#define CHECK(c)                                                               \
    do {                                                                       \
        int ok = !!(c);                                                        \
        printf("%s %s\n", ok ? "ok  " : "FAIL", #c);                           \
        bad += !ok;                                                            \
    } while (0)
    Q.port = &P; Q.wda_client = &client;
    Q.ps_enabled = true;
    /* Packet arrives before PREPARE, worker has not run. No further packet. */
    packet();
    CHECK(queued == 0);
    CHECK(suspend() == 0);
    CHECK(queued == 0 && (Q.ps_work_active & 1));
    run();
    CHECK(!Q.ps_enabled && queued == PS_INTERVAL_JF);
    run();
    CHECK(Q.ps_enabled && queued < 0);
    packet();
    run();
    CHECK(!Q.ps_enabled && queued == PS_INTERVAL_JF);
    int sent = suspend();
    CHECK(sent == 0); /* command in PREPARE = self abort */
    CHECK(Q.ps_enabled ||
          queued >= 0); /* powersave is reached or still pending */
    run();
    run();
    CHECK(Q.ps_enabled && queued < 0); /* idle: converges to powersave */
    CHECK(suspend() == 0 && queued < 0 &&
          !(Q.ps_work_active & 1)); /* already in powersave: nothing to do */
    packet();
    CHECK(queued == 0);
    run();
    CHECK(!Q.ps_enabled); /* next packet restarts the work */
    packet();
    suspend();
    run();
    CHECK(!Q.ps_enabled &&
          queued == PS_INTERVAL_JF); /* traffic: stays out, polls */
    for (int mode = 0; mode < 3; mode++) {
        void (*poll)(struct work_struct *) = mode ? qmi_rmnet_check_stats_2 : qmi_rmnet_check_stats;
        dfc_qmap = mode == 2;
        for (int error = 0; error <= 1; error++) {
            for (int where = 0; where <= 2; where++) {
                printf("mode=%d error=%d packet=%d\n", mode, error, where);
                Q = (struct qmi_info){.port=&P, .ps_work_active=1, .wda_client=&client};
                RX = W.old_rx_pkts = 0;
                queued = -1;
                inactive = notified = refresh = queried = cmds = 0;
                inject = where;
                failed = error;
                poll(&W.work);
                inject = failed = 0;
                CHECK(cmds == 1);
                CHECK(notified == !error && inactive == (mode && !error && !where));
                if (error) {
                    CHECK(!Q.ps_enabled && !Q.ps_ignore_grant);
                    CHECK(queued == PS_INTERVAL_JF && (Q.ps_work_active & 1));
                    CHECK(refresh == (mode == 1) && queried == (mode == 2 ? 6 : 0));
                } else if (where) {
                    CHECK(queued == 0 && !Q.ps_ignore_grant);
                    CHECK(suspend() == 0 && queued == 0);
                    queued = -1;
                    poll(&W.work);
                    CHECK(!Q.ps_enabled && queued == PS_INTERVAL_JF && cmds == 2);
                } else {
                    CHECK(Q.ps_enabled && Q.ps_ignore_grant && queued < 0);
                }
            }
        }
    }
    dfc_qmap = false;
    for (int ext = 0; ext < 2; ext++) {
        void (*poll)(struct work_struct *) = ext ? qmi_rmnet_check_stats_2 : qmi_rmnet_check_stats;
        int cases[] = {SEND_TIMEOUT, REJECT, DROP_ENTRY, REPLY_DECODE};
        for (unsigned i = 0; i < sizeof(cases)/sizeof(cases[0]); i++) {
            Q = (struct qmi_info){.port=&P, .ps_work_active=1, .wda_client=&client};
            W = (struct rmnet_powersave_work){.port=&P};
            RX = 0;
            queued = -1;
            modem = cmds = waits = exits = inactive = notified = off = refresh = 0;
            fault = cases[i];
            int uncertain = fault == DROP_ENTRY || fault == REPLY_DECODE;
            poll(&W.work);
            printf("ext=%d fault=%d modem_ps=%d local_ps=%d waits=%d\n",
                   ext, fault, modem, Q.ps_enabled, waits);
            CHECK(cmds == 1 && modem == uncertain && waits == (fault != SEND_TIMEOUT));
            CHECK(!notified && !inactive && !Q.ps_enabled && !Q.ps_ignore_grant);
            CHECK(queued == PS_INTERVAL_JF && refresh == (ext && !uncertain));
            fault = uncertain ? DROP_EXIT : NORMAL;
            packet();
            CHECK(suspend() == 0 && queued == 0);
            queued = -1;
            poll(&W.work);
            CHECK(exits == uncertain && !modem && queued == PS_INTERVAL_JF);
            CHECK(!off && !notified && !Q.ps_ignore_grant);
            CHECK(refresh == (ext && !uncertain));
            fault = NORMAL;
            for (int step = 0; step < 3; step++) {
                packet();
                queued = -1;
                poll(&W.work);
            }
            printf("after traffic modem_ps=%d exits=%d refresh=%d\n", modem, exits, refresh);
            CHECK(exits == 2 * uncertain && !modem && !Q.ps_enabled);
            CHECK(refresh == (ext || uncertain) && !off && !notified);
            CHECK(queued == PS_INTERVAL_JF);
            queued = -1;
            poll(&W.work);
            CHECK(modem && Q.ps_enabled && notified == 1 && queued < 0);
        }
        /* Service-only restart keeps the work. Client deletion drains and
         * frees it, then work_init allocates zeroed work. New client setup
         * starts ps_enabled to register DFC with an explicit exit.
         */
        for (int teardown = 0; teardown < 2; teardown++) {
            Q = (struct qmi_info){.port=&P, .ps_work_active=1, .wda_client=&client};
            W = (struct rmnet_powersave_work){.port=&P};
            RX = 0;
            queued = -1;
            modem = cmds = waits = exits = inactive = notified = off = refresh = 0;
            fault = DROP_ENTRY;
            poll(&W.work);
            CHECK(modem && W.wda_entry_unconfirmed && !Q.ps_enabled && queued == PS_INTERVAL_JF);
            modem = 0; /* simulated subsystem reset */
            if (teardown) {
                cancel_delayed_work_sync(&W.work);
                W = (struct rmnet_powersave_work){.port=&P};
                Q = (struct qmi_info){.port=&P, .ps_work_active=1, .ps_enabled=true};
            }
            fault = SEND_TIMEOUT;
            for (int down = 0; down < 3; down++) {
                queued = -1;
                poll(&W.work);
                CHECK(queued == PS_INTERVAL_JF && !exits && !notified);
                CHECK(W.wda_entry_unconfirmed == !teardown);
            }
            CHECK(cmds == (teardown ? 1 : 4));
            Q.wda_client = &client;
            fault = REJECT;
            queued = -1;
            poll(&W.work);
            CHECK(exits == 1 && queued == PS_INTERVAL_JF && !notified);
            CHECK(W.wda_entry_unconfirmed == !teardown);
            fault = NORMAL;
            queued = -1;
            poll(&W.work);
            CHECK(exits == 2 && !W.wda_entry_unconfirmed && !Q.ps_enabled);
            CHECK(queued == PS_INTERVAL_JF && !notified && off == teardown);
            queued = -1;
            poll(&W.work);
            CHECK(modem && Q.ps_enabled && notified == 1 && queued < 0);
            printf("restart ext=%d teardown=%d exits=%d resumed=%d\n", ext, teardown, exits, modem);
        }
    }
    rmnet_work_quit = true;
    queued = -1;
    Q.ps_enabled = false;
    suspend();
    CHECK(queued < 0); /* teardown */
    qmi_info_srcu_ptr = 0;
    CHECK(suspend() == 0);
    /* Race PREPARE against teardown, then notify again after unpublish. */
    rmnet_work_quit = false;
    rmnet_work_inited = true;
    rmnet_ps_wq = &P;
    qmi_info_srcu_ptr = &Q;
    race = 1;
    cancels = 0;
    qmi_rmnet_pm_notify_cb(0, PM_SUSPEND_PREPARE, 0);
    CHECK(!race && !stale && cancels == 2);
    CHECK(!readers && !draining && freed == 1 && !rmnet_work && !rmnet_ps_wq);
    CHECK(!qmi_info_srcu_ptr && suspend() == 0 && !readers && cancels == 2);
    printf("failures: %d\n", bad);
    return bad != 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    exe = Path(d) / 't'
    src.write_text(headers + transport + restart + helpers + legacy + chk + cb + maybe + lifecycle + tests)
    subprocess.run(['cc', '-std=c11', '-Werror', '-o', exe, src], check=True)
    sys.exit(subprocess.run([exe]).returncode)
