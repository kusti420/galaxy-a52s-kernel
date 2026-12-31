#!/usr/bin/env python3
"""The RX refill pool: a pass of the refill thread ends in a memory shortage, and no buffer is handed out twice.

Runs the real functions of the source:
- the refill thread with an allocator (or a DMA mapping) which fails completely, partly or for a while. Every pass has to
  end, the next replenish has to schedule the thread again and that pass has to fill the pool,
- the thread and the replenish side at the same time under ThreadSanitizer. It reports two accesses to a slot which no
  release/acquire pair orders. That is the rule arm64 needs; an x86 host does not show the wrong order itself, and the
  test says nothing about how often a phone would hit it. One producer and one consumer, as in the driver: the consumers
  hold the lock of the refill ring.
Then the same with planted mistakes, each of them has to be found.
Usage: test-refill-pool.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth, name
    return found[nth]


DP = "qca-wifi-host-cmn/dp/wifi3.0/"
RX = "qcacld-3.0/core/dp/txrx3.0/"
pool = fn(DP + "dp_rx_buffer_pool.c", "dp_rx_refill_buff_pool_enqueue") + "\n" \
    + fn(DP + "dp_rx_buffer_pool.c", "dp_rx_refill_buff_pool_dequeue_nbuf")
thread = "\n".join([fn(RX + "dp_txrx.c", "dp_rx_refill_thread_schedule"), fn(DP + "dp_rx_buffer_pool.h", "dp_rx_schedule_refill_thread"),
                    fn(RX + "dp_rx_thread.c", "dp_rx_refill_thread_sub_loop"), fn(RX + "dp_rx_thread.c", "dp_rx_refill_thread_loop")])
types = (S / DP / "dp_types.h").read_text(errors="replace")
sizes = "\n".join(re.findall(r"^#define DP_RX_REFILL_(?:BUFF_POOL_SIZE|BUFF_POOL_BURST|THRD_THRESHOLD) .*$", types, re.M))
assert sizes.count("\n") == 2
ring = re.search(r"^struct rx_refill_buff_pool \{.*?^\};\n", types, re.M | re.S)[0]

COMMON = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <pthread.h>
#include <sched.h>
typedef int QDF_STATUS;
typedef struct nbuf { int mapped, taken; } *qdf_nbuf_t;
typedef void *qdf_device_t;
struct dp_pdev { long refilled; };
@SIZES@
@RING@
struct rx_desc_pool { int buf_size, buf_alignment; };
struct cdp_soc_t;
typedef struct cdp_soc_t *ol_txrx_soc_handle;
struct ol_if_ops { void (*dp_rx_sched_refill_thread)(struct cdp_soc_t *); };
struct cdp_soc_t { struct ol_if_ops *ol_ops; };
struct dp_soc { struct cdp_soc_t cdp_soc; qdf_device_t osdev; struct rx_desc_pool rx_desc_buf[1];
	struct rx_refill_buff_pool rx_refill_buff_pool; };
#define dp_soc_to_cdp_soc_t(s) (&(s)->cdp_soc)
#define qdf_likely(x) (x)
#define qdf_unlikely(x) (x)
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_DMA_FROM_DEVICE 0
#define RX_BUFFER_RESERVATION 0
#define FALSE 0
#define DP_STATS_INC(p, field, n) ((p)->refilled += (n))
#define smp_store_release(p, v) __atomic_store_n(p, v, __ATOMIC_RELEASE)
#define smp_load_acquire(p) __atomic_load_n(p, __ATOMIC_ACQUIRE)
#define relaxed_store(p, v) __atomic_store_n(p, v, __ATOMIC_RELAXED)
#define relaxed_load(p) __atomic_load_n(p, __ATOMIC_RELAXED)
static struct dp_pdev pdev;
static struct dp_soc soc = { .rx_desc_buf = { { 2048, 128 } }, .rx_refill_buff_pool = { .is_initialized = true, .dp_pdev = &pdev } };
static qdf_nbuf_t qdf_nbuf_alloc(qdf_device_t d, int size, int reserve, int align, int prio);
static int qdf_nbuf_map_nbytes_single(qdf_device_t d, qdf_nbuf_t n, int dir, int size);
static void qdf_nbuf_free(qdf_nbuf_t n);
@POOL@
'''

SHORTAGE = COMMON + r'''
#define ERESTARTSYS 512
enum { RX_REFILL_POST_EVENT, RX_REFILL_SUSPEND_EVENT, RX_REFILL_SHUTDOWN_EVENT };
struct dp_rx_refill_thread { unsigned long event_flag; int wait_q, suspend_event, resume_event, start_event, shutdown_event;
	ol_txrx_soc_handle soc; };
struct dp_txrx_handle { struct dp_rx_refill_thread refill_thread; };
static struct dp_txrx_handle hdl = { .refill_thread = { .soc = (void *)&soc } };
#define cdp_soc_get_dp_txrx_handle(s) (&hdl)
#define qdf_set_bit(b, f) (*(f) |= 1ul << (b))
#define qdf_atomic_test_bit(b, f) (*(f) >> (b) & 1)
#define qdf_atomic_clear_bit(b, f) (*(f) &= ~(1ul << (b)))
static bool qdf_atomic_test_and_clear_bit(int b, unsigned long *f) { bool r = *f >> b & 1; *f &= ~(1ul << b); return r; }
#define qdf_wake_up_interruptible(q) ((void)0)
#define qdf_event_set(e) (*(e) = 1)
#define qdf_wait_single_event(e, t) ((void)0)
#define qdf_get_current_comm() ""
#define qdf_get_current_pid() 0
#define qdf_get_current_task() 0
#define qdf_set_user_nice(t, n) ((void)0)
#define qdf_set_wake_up_idle(x) ((void)0)
#define dp_err(...) ((void)0)
#define dp_info(...) ((void)0)
#define dp_debug(...) ((void)0)
#define QDF_DEBUG_PANIC(...) abort()
static void next_event(void);
#define qdf_wait_queue_interruptible(q, cond) ({ while (!(cond)) next_event(); 0; })
@THREAD@

static int allow, every, map_error, allocs, live, step, controls;
static qdf_nbuf_t qdf_nbuf_alloc(qdf_device_t d, int size, int reserve, int align, int prio)
{
	if (++allocs > 100000) {
		printf("FAIL step %d: the pass never ends, the thread spins\nSUMMARY controls=%d\n", step, controls);
		exit(1);
	}
	if (allow == 0 || (every && allocs % every))
		return NULL;
	allow -= allow > 0;
	live++;
	return calloc(1, sizeof(struct nbuf));
}
static int qdf_nbuf_map_nbytes_single(qdf_device_t d, qdf_nbuf_t n, int dir, int size) { n->mapped = 1; return map_error; }
static void qdf_nbuf_free(qdf_nbuf_t n) { live--; free(n); }

static void check(bool ok, const char *what)
{
	controls++;
	if (!ok) {
		printf("FAIL step %d: %s\nSUMMARY controls=%d\n", step, what, controls);
		exit(1);
	}
}
static int filled(void)
{
	struct rx_refill_buff_pool *p = &soc.rx_refill_buff_pool;

	return (p->head - p->tail + DP_RX_REFILL_BUFF_POOL_SIZE) % DP_RX_REFILL_BUFF_POOL_SIZE;
}
/* one replenish of the RX path: it takes buffers and schedules the thread, dp_rx.c */
static void replenish(int n, int new_allow, int new_every, int new_map_error)
{
	while (n--) {
		qdf_nbuf_t b = dp_rx_refill_buff_pool_dequeue_nbuf(&soc);

		check(b && b->mapped && !b->taken, "a bad buffer came out of the pool");
		b->taken = 1;
		qdf_nbuf_free(b);
	}
	allow = new_allow; every = new_every; map_error = new_map_error; allocs = 0;
	dp_rx_schedule_refill_thread(&soc);
	check(qdf_atomic_test_bit(RX_REFILL_POST_EVENT, &hdl.refill_thread.event_flag), "the replenish did not schedule the thread");
}
/* the thread sleeps: the last pass is over. Check it, then the next event. */
static void next_event(void)
{
	const int full = DP_RX_REFILL_BUFF_POOL_SIZE - 1;

	check(filled() == live, "buffers lost or counted twice");
	switch (step++) {
	case 0: replenish(0, 0, 0, 0); break;                /* nothing can be allocated */
	case 1: check(filled() == 0, "a buffer out of nothing");
		replenish(0, -1, 0, 0); break;               /* the shortage is over */
	case 2: check(filled() == full, "the next event did not fill the pool");
		replenish(700, 100, 0, 0); break;            /* memory runs out within the pass */
	case 3: check(filled() == full - 600, "the buffers before the shortage are lost");
		replenish(0, -1, 0, 1); break;               /* the mapping fails */
	case 4: check(filled() == full - 600, "an unmapped buffer is in the pool");
		replenish(0, -1, 3, 0); break;               /* two of three allocations fail */
	case 5: check(filled() > full - DP_RX_REFILL_BUFF_POOL_BURST, "a pass gave up although buffers came in");
		replenish(filled(), 0, 0, 0); break;             /* empty again and nothing to be had */
	case 6: check(filled() == 0, "a buffer out of nothing");
		replenish(0, -1, 0, 0); break;
	case 7: check(filled() == full, "the next event did not fill the pool");
		qdf_set_bit(RX_REFILL_SHUTDOWN_EVENT, &hdl.refill_thread.event_flag);
		qdf_set_bit(RX_REFILL_POST_EVENT, &hdl.refill_thread.event_flag); break;
	default: check(false, "the thread did not stop");
	}
}
int main(void)
{
	struct ol_if_ops ops = { dp_rx_refill_thread_schedule };

	soc.cdp_soc.ol_ops = &ops;
	dp_rx_refill_thread_loop(&hdl.refill_thread);
	check(step == 8 && hdl.refill_thread.shutdown_event, "the thread ended early");
	printf("SUMMARY controls=%d\n", controls);
	return 0;
}
'''

ORDER = COMMON + r'''
static volatile int stop;
static qdf_nbuf_t qdf_nbuf_alloc(qdf_device_t d, int size, int reserve, int align, int prio) { return calloc(1, sizeof(struct nbuf)); }
static int qdf_nbuf_map_nbytes_single(qdf_device_t d, qdf_nbuf_t n, int dir, int size) { n->mapped = 1; return 0; }
static void qdf_nbuf_free(qdf_nbuf_t n) { free(n); }
static void *producer(void *arg)
{
	while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) {
		dp_rx_refill_buff_pool_enqueue(&soc);
		sched_yield();
	}
	return NULL;
}
int main(void)
{
	pthread_t t;
	qdf_nbuf_t b;
	int n = 0;

	pthread_create(&t, NULL, producer, NULL);
	while (n < 5 * DP_RX_REFILL_BUFF_POOL_SIZE) {
		b = dp_rx_refill_buff_pool_dequeue_nbuf(&soc);
		if (!b) {
			sched_yield();
			continue;
		}
		if (!b->mapped || b->taken++) {
			printf("FAIL a buffer was handed out twice\n");
			return 1;
		}
		n++;
	}
	__atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
	pthread_join(t, NULL);
	printf("SUMMARY buffers=%d\n", n);
	return 0;
}
'''


def run(harness, pool_text, tsan):
    text = harness
    for key, value in (("@SIZES@", sizes), ("@RING@", ring), ("@POOL@", pool_text), ("@THREAD@", thread)):
        text = text.replace(key, value)
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(text)
        flags = ["-fsanitize=thread"] if tsan else ["-fsanitize=undefined", "-fno-sanitize-recover=all"]
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-w", "-pthread", *flags, t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run(["setarch", "-R", t + "/t"] if tsan else [t + "/t"], capture_output=True, text=True, timeout=120,
                           env={"TSAN_OPTIONS": "halt_on_error=1 exitcode=66", "PATH": "/usr/bin:/bin"})
    race = re.search(r"WARNING: ThreadSanitizer: data race.*?#0 (\w+)", p.stderr, re.S)
    if tsan and race:
        assert p.returncode == 66, p.stderr
        return 1, f"FAIL unordered access to the pool ({race[1]})\n"
    assert p.returncode in (0, 1) and ("SUMMARY" in p.stdout or "FAIL" in p.stdout), p.stdout + p.stderr
    return p.returncode, p.stdout


bad = 0
for name, harness, tsan in (("shortage", SHORTAGE, False), ("order", ORDER, True)):
    rc, out = run(harness, pool, tsan)
    print(f"{name}: {out.strip()}")
    bad |= rc
if bad:
    sys.exit("the refill thread spins or the pool is not ordered")

mistakes = {
    "an empty round does not end the pass": (SHORTAGE, "if (!count)", "if (0)"),
    "one failed allocation ends the pass": (SHORTAGE, "\t\t\tif (qdf_unlikely(!nbuf))\n\t\t\t\tcontinue;", "\t\t\tif (qdf_unlikely(!nbuf))\n\t\t\t\treturn;"),
    "the head is published without a barrier": (ORDER, "smp_store_release(&buff_pool->head", "relaxed_store(&buff_pool->head"),
    "the slots are read before the head": (ORDER, "smp_load_acquire(&buff_pool->head", "relaxed_load(&buff_pool->head"),
    "the slot is free before it was read": (ORDER, "smp_store_release(&buff_pool->tail", "relaxed_store(&buff_pool->tail"),
    "the slot is filled before the tail is known": (ORDER, "smp_load_acquire(&buff_pool->tail", "relaxed_load(&buff_pool->tail"),
}
for name, (harness, old, new) in mistakes.items():
    assert pool.count(old) == 1, name
    rc, out = run(harness, pool.replace(old, new), harness is ORDER)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
