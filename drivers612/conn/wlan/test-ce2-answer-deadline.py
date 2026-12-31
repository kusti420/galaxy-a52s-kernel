#!/usr/bin/env python3
"""A control command whose answer lies unread in CE2 without an interrupt gets it read when its deadline has passed.

Runs the real deadline of HIF and the real credit accounting of HTC (send, failed send, credit report) with a model of time.
Random sequences of commands, failures, reports, lost interrupts, starts and stops are checked after every step:
work is armed only while an answer is owed, never after a stop, it ends without progress, and unread messages do not
outlive the deadline.
Then the same with planted mistakes, each of them has to be found.
Usage: test-ce2-answer-deadline.py SRC
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qca-wifi-host-cmn"


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static )?\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert found, name
    return found[0]


I, T = "hif/src/ipcie/if_ipci.c", "htc/htc_send.c"
code = "\n".join(re.findall(r"^#define HIF_CE2_ANSWER_.*$", (S / I).read_text(), re.M))
code += "\n" + re.search(r"^struct hif_ce2_answer \{.*?^\};\n", (S / "hif/src/ipcie/if_ipci.h").read_text(), re.M | re.S)[0]
code += "struct hif_ipci_softc { int x; struct hif_ce2_answer ce2_answer; };\n"
code += "\n".join(fn(I, n) for n in ("hif_ce2_answer_wait", "hif_ipci_answer_owed", "hif_ipci_answer_came", "hif_ce2_unread",
                                     "hif_ce2_answer_overdue", "hif_ce2_answer_start", "hif_ce2_answer_stop"))
code += "\n".join(fn(T, n) for n in ("htc_answer_owed", "htc_answer_came", "htc_restore_unsent_credits",
                                     "get_htc_send_packets_credit_based", "htc_process_credit_rpt"))
assert "hif_ce2_answer_stop(scn);" in fn(I, "hif_ipci_nointrs") and "hif_ce2_answer_start(scn);" in fn(I, "hif_configure_irq")
assert "INIT_DELAYED_WORK(&sc->ce2_answer.work, hif_ce2_answer_overdue);" in fn(I, "hif_ipci_open")

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <errno.h>
typedef int spinlock_t; typedef int wlan_rtpm_dbgid; typedef uint8_t HTC_ENDPOINT_ID;
static unsigned long jiffies = -300ul; static int locked;
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define U32_MAX (~0u)
#define msecs_to_jiffies(m) (((m) + 3) / 4)
#define jiffies_to_msecs(j) ((unsigned int)(j) * 4)
#define time_before(a, b) ((long)((a) - (b)) < 0)
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
struct work_struct { int x; }; struct delayed_work { struct work_struct work; bool armed; unsigned long at; };
static void *system_wq;
static void mod_delayed_work(void *q, struct delayed_work *w, unsigned long j) { w->armed = true; w->at = jiffies + j; }
static void cancel_delayed_work(struct delayed_work *w) { w->armed = false; }
static void die(const char *m) { printf("FAIL %s\n", m); exit(1); }
static void cancel_delayed_work_sync(struct delayed_work *w) { if (locked) die("waits for the work under its lock"); w->armed = false; }
static void spin_lock_bh(spinlock_t *l) { if (locked++) die("lock taken twice"); }
static void spin_unlock_bh(spinlock_t *l) { if (--locked) die("unlock"); }
#define hif_err(...) do { } while (0)
struct ring { void *srng_ctx; }; struct CE_state { struct ring *status_ring; };
struct hif_softc { struct CE_state *ce_id_to_state[3]; void *hal_soc; };
struct hif_opaque_softc; struct hif_ipci_softc;
static struct hif_softc scn_; static struct hif_ipci_softc *sc_;
#define HIF_GET_IPCI_SOFTC(x) sc_
#define HIF_GET_SOFTC(x) (&scn_)
#define GET_HIF_OPAQUE_HDL(x) ((struct hif_opaque_softc *)(x))
static uint32_t hp, tp; static int silent, reads; static unsigned long lost_at;
static void hal_get_sw_hptp(void *h, void *r, uint32_t *t, uint32_t *p) { *t = tp; *p = hp; }
static bool hif_ipci_retry_ce2(struct hif_opaque_softc *c, uint32_t *l, bool r);
/* HTC */
typedef struct _pkt { struct _pkt *next; int ActualLength; struct { struct { int CreditsUsed, SendFlags; } AsTx; } PktInfo; } HTC_PACKET;
typedef struct { HTC_PACKET *h; } HTC_PACKET_QUEUE;
#define INIT_HTC_PACKET_QUEUE(q) ((q)->h = NULL)
#define HTC_QUEUE_EMPTY(q) (!(q)->h)
#define HTC_PACKET_QUEUE_DEPTH(q) (!!(q)->h)
#define htc_get_pkt_at_head(q) ((q)->h)
#define HTC_PACKET_QUEUE_TRANSFER_TO_HEAD(a, b) do { } while (0)
#define HTC_PACKET_QUEUE_ITERATE_ALLOW_REMOVE(q, p) for ((p) = (q)->h; (p); (p) = (p)->next) {
#define HTC_PACKET_QUEUE_ITERATE_END }
static HTC_PACKET *htc_packet_dequeue(HTC_PACKET_QUEUE *q) { HTC_PACKET *p = q->h; if (p) q->h = p->next; return p; }
static void HTC_PACKET_ENQUEUE(HTC_PACKET_QUEUE *q, HTC_PACKET *p) { p->next = q->h; q->h = p; }
enum { ENDPOINT_0, WMI_CONTROL_SVC = 256, HTT_DATA_MSG_SVC, ENDPOINT_MAX = 4, HTC_HDR_LENGTH = 8, HTC_FLAGS_NEED_CREDIT_UPDATE = 1 };
struct _HTC_TARGET;
typedef struct { int Id, service_id, TxCredits, TxCreditSize, TxCreditsPerMaxMsg; HTC_PACKET_QUEUE TxQueue; struct _HTC_TARGET *target; } HTC_ENDPOINT;
typedef struct _HTC_TARGET { void *hif_dev; HTC_ENDPOINT endpoint[ENDPOINT_MAX]; } HTC_TARGET;
typedef struct { int ENDPOINTID, CREDITS; } HTC_CREDIT_REPORT;
#define HTC_GET_FIELD(p, t, f) ((p)->f)
#define AR_DEBUG_PRINTF(...) do { } while (0)
#define AR_DEBUG_ASSERT(x) do { } while (0)
#define INC_HTC_EP_STAT(...) do { } while (0)
#define QDF_ASSERT(x) do { } while (0)
#define LOCK_HTC_TX(t) do { } while (0)
#define UNLOCK_HTC_TX(t) do { } while (0)
#define htc_credit_record(...) do { } while (0)
#define hif_latency_detect_credit_record_time(...) do { } while (0)
#define extract_htc_pm_packets(...) do { } while (0)
#define extract_htc_system_resume_pkts(...) do { } while (0)
#define queue_htc_pm_packets(...) do { } while (0)
#define htc_send_pkts_rtpm_dbgid_get(x) 0
#define hif_pm_runtime_get(...) 0
#define hif_pm_runtime_put(...) do { } while (0)
#define hif_system_pm_state_check(...) 0
#define log_packet_info(...) do { } while (0)
#define htc_send_data_pkt(...) do { } while (0)
#define htc_try_send(...) do { } while (0)
typedef void *HTC_HANDLE;
#define HIF_IPCI
@CODE@
static struct hif_ipci_softc sc0; static HTC_TARGET T; static int owed, on, inring, quit, need, dead; static long asked;
/* the read goes through the interrupt: the host takes the messages, credits in them come back */
static void rx(int credits) { HTC_CREDIT_REPORT r = { 1, credits }; if (credits) { owed -= credits; htc_process_credit_rpt(&T, &r, 1, 0); } if (!owed) need = 0; }
static bool hif_ipci_retry_ce2(struct hif_opaque_softc *c, uint32_t *l, bool r)
{
	int n = inring;

	*l = tp;
	if (dead) { reads++; return true; }
	if (hp == tp) die("reads an empty ring");
	if (locked) die("reads under the lock");
	reads++; tp = hp; inring = 0; silent = 0; asked = jiffies; rx(n);
	return true;
}
static void check(void)
{
	struct hif_ce2_answer *a = &sc0.ce2_answer;

	if (locked) die("lock kept");
	if (!on && a->work.armed) die("armed after the interrupt is gone");
	if (on && a->owed != owed) die("credits owed are counted wrong");
	if (!owed && a->work.armed) die("armed although nothing is owed");
	/* 17 looks (6300 ms) without any answer: the driver gives up until the next command */
	if (!owed) quit = need = 0;
	else if (need && (long)jiffies - asked >= 1575) quit = 1;
	if (quit && a->work.armed) die("looks for ever");
	if (on && need && !quit && !a->work.armed) die("an answer is owed and nobody watches");
}
/* messages may lie unread before anybody waits: then the wait counts */
static long from(void) { return (long)lost_at > asked ? (long)lost_at : asked; }
static void tick(int n)
{
	struct delayed_work *w = &sc0.ce2_answer.work;

	while (n--) {
		jiffies++;
		if (w->armed && !time_before(jiffies, w->at)) { w->armed = false; hif_ce2_answer_overdue(&w->work); }
		/* lost for as long as the command waited before it, at most 400 ms, and one first deadline more */
		if (on && need && silent && !quit && (long)jiffies - from() > min(from() - asked, 100) + 27) die("unread messages outlive the deadline");
		check();
	}
}
int main(int c, char **v)
{
	static struct CE_state ce; static struct ring r; long seed, i; HTC_PACKET p; HTC_PACKET_QUEUE q; HTC_ENDPOINT *e = &T.endpoint[1];

	ce.status_ring = &r; scn_.ce_id_to_state[2] = &ce; sc_ = &sc0;
	for (seed = 1; seed <= 4000; seed++) {
		srand(seed); memset(&T, 0, sizeof T); memset(&sc0, 0, sizeof sc0); hp = tp = silent = owed = inring = on = quit = need = dead = 0;
		e->Id = 1; e->service_id = WMI_CONTROL_SVC; e->TxCredits = 2 + seed % 3; e->TxCreditSize = 100; e->TxCreditsPerMaxMsg = seed % 4; e->target = &T;
		T.endpoint[2] = *e; T.endpoint[2].Id = 2; T.endpoint[2].service_id = HTT_DATA_MSG_SVC;
		hif_ce2_answer_start(&scn_); on = 1;
		for (i = 0; i < 200; i++) {
			int k = rand() % 10, had = e->TxCredits;

			if (k < 3 && on) {	/* one command, sometimes HIF refuses it */
				p.ActualLength = 50 + rand() % 100; p.next = NULL; e->TxQueue.h = &p; q.h = NULL;
				get_htc_send_packets_credit_based(&T, e, &q); e->TxQueue.h = NULL;
				if (q.h && (p.PktInfo.AsTx.SendFlags & HTC_FLAGS_NEED_CREDIT_UPDATE) && (!need || quit)) { asked = jiffies; need = 1; quit = 0; }
				owed += had - e->TxCredits; check();
				if (q.h && !(rand() % 4)) { owed -= p.PktInfo.AsTx.CreditsUsed; asked = jiffies; htc_restore_unsent_credits(e, &q); }
			} else if (k == 3) {	/* another endpoint has no deadline here */
				p.ActualLength = 50; p.next = NULL; T.endpoint[2].TxQueue.h = &p; q.h = NULL;
				get_htc_send_packets_credit_based(&T, &T.endpoint[2], &q);
			} else if (k < 6 && owed > inring) {	/* the firmware answers, the interrupt is there or not */
				int n = 1 + rand() % (owed - inring);

				hp++; inring += n;
				if (rand() % 2 || !on) { tp = hp; n = inring; inring = 0; silent = 0; asked = jiffies; rx(n); }
				else if (!silent) { silent = 1; lost_at = jiffies; }
			} else if (k == 6) { hp++; if (!silent) { silent = 1; lost_at = jiffies; } }
			else if (k == 7 && !(rand() % 8)) {
				if (on) { hif_ce2_answer_stop(&scn_); on = 0; check(); tick(50);
					/* a new start has new credits */
					hp = tp = silent = inring = owed = need = quit = 0;
					/* a command while the interrupt is gone starts nothing */
					p.ActualLength = 50; p.next = NULL; e->TxQueue.h = &p; q.h = NULL; e->TxCredits = 1; get_htc_send_packets_credit_based(&T, e, &q);
					e->TxQueue.h = NULL; e->TxCredits = 2; check(); }
				hif_ce2_answer_start(&scn_); on = 1;
			} else tick(rand() % 200);
			check();
		}
		tick(3000);
		if (silent && need && !quit) die("the answer is never read");
		/* a replay that reads nothing: the looks end */
		if (on && e->TxCredits) {
			int n = reads;

			dead = 1; hp++; p.ActualLength = 50; p.next = NULL; e->TxQueue.h = &p; q.h = NULL; e->TxCreditsPerMaxMsg = 9;
			get_htc_send_packets_credit_based(&T, e, &q); e->TxQueue.h = NULL;
			for (i = 0; i < 1800; i++) { jiffies++; if (sc0.ce2_answer.work.armed && !time_before(jiffies, sc0.ce2_answer.work.at)) { sc0.ce2_answer.work.armed = false; hif_ce2_answer_overdue(&sc0.ce2_answer.work.work); } }
			if (sc0.ce2_answer.work.armed || reads - n > 18) die("reads a dead ring for ever");
			if (reads - n < 17) die("gives up early");
		}
	}
	if (reads < 1000) die("nothing was read");
	printf("reads %d\n", reads);
	return 0;
}
'''


def run(src):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.c"
        f.write_text(HARNESS.replace("@CODE@", src))
        b = subprocess.run(["gcc", "-O1", "-w", "-fsanitize=address,undefined", "-o", d + "/t", str(f)], capture_output=True, text=True)
        assert not b.returncode, b.stderr[:3000]
        r = subprocess.run([d + "/t"], capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout + r.stderr).strip()[:200]


rc, out = run(code)
print("driver:", rc, out)
PLANTS = {
    "a command starts no deadline": ("		hif_ipci_answer_owed(ep->target->hif_dev, credits, asked);\n", ";"),
    "a report ends no deadline": ("		htc_answer_came(pEndpoint, rpt_credits);\n", ""),
    "a failed send keeps the deadline": ("		htc_answer_came(ep, pkt->PktInfo.AsTx.CreditsUsed);\n", ""),
    "one answer ends the wait for all": ("max(ans->owed - credits, 0)", "0"),
    "a new command moves the deadline": ("if (asked && !ans->watch) {", "if (asked) {"),
    "a command that asks for nothing has a deadline": ("if (asked && !ans->watch) {", "if (!ans->watch) {"),
    "an empty ring is read": ("return hp != tp;", "return true;"),
    "one look only": ("if (ans->looks < HIF_CE2_ANSWER_LOOKS)", "if (0)"),
    "looks for ever": ("if (ans->looks < HIF_CE2_ANSWER_LOOKS)", "if (1)"),
    "a ring that does not move is progress": ("if (read && tail != ans->tail)", "if (read)"),
    "armed after a stop": ("	ans->on = false;\n", ""),
    "the stop cancels nothing": ("	cancel_delayed_work_sync(&ans->work);\n", ""),
    "the end cancels nothing": ("		cancel_delayed_work(&ans->work);\n", ""),
    "other endpoints count": ("	if (ep->service_id == WMI_CONTROL_SVC)\n", ""),
    "no read": ("	read = hif_ce2_unread(scn) &&", "	read = false && hif_ce2_unread(scn) &&"),
}
missed = []
for name, (a, b) in PLANTS.items():
    assert code.count(a) == 1, (name, code.count(a))
    r, o = run(code.replace(a, b))
    print(("found  " if r else "MISSED ") + name + ": " + o.splitlines()[0][:90])
    if not r:
        missed.append(name)
print("plants %d, missed %d" % (len(PLANTS), len(missed)))
sys.exit(bool(rc or missed))
