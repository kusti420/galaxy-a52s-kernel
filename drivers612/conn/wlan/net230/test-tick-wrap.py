#!/usr/bin/env python3
"""Run the fragment flush and the two EP wait loops across the 32 bit millisecond wrap (5 min after boot, then 49.7 days)."""
from pathlib import Path
import subprocess
import sys
import tempfile

common = Path(sys.argv[1])
defrag = (common / "dp/wifi3.0/dp_rx_defrag.c").read_text()
err = (common / "dp/wifi3.0/dp_rx_err.c").read_text()
ipci = (common / "hif/src/ipcie/if_ipci.c").read_text()


def cut(text, start, end, after=0):
    assert text.count(start) >= 1, start
    a = text.index(start, after)
    return text[a:text.index(end, a) + len(end)]


flush = cut(defrag, "void dp_rx_defrag_waitlist_flush(struct dp_soc *soc)", "\n}\n")
flush = flush[:flush.index("qdf_spin_unlock_bh(&soc->rx.defrag.defrag_lock);")] + "}\n"
gate = cut(err, "if (soc->rx.flags.defrag_timeout_check) {", "\n\t}\n")
loops, at = [], 0
for _ in range(2):
    at = ipci.index("start_time = curr_time = ", at)
    loops.append(cut(ipci, "start_time = curr_time = ", "\n\t}\n", at))
    at += 1

code = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/queue.h>
#ifndef TAILQ_FOREACH_SAFE
#define TAILQ_FOREACH_SAFE(v, h, f, t) \
    for ((v) = TAILQ_FIRST(h); (v) && ((t) = TAILQ_NEXT(v, f), 1); (v) = (t))
#endif
#define DP_MAX_TIDS 17
#define DP_STATS_DEC(...) ((void)0)
#define dp_debug(...) ((void)0)
#define qdf_assert(x) ((void)0)
#define qdf_spin_lock_bh(x) ((void)0)
#define EP_WAKE_RESET_DELAY_TIMEOUT_MS 10
#define EP_WAKE_DELAY_TIMEOUT_MS 10
#define EP_VOTE_POLL_TIME_CNT 3
#define EP_VOTE_POLL_TIME_US 50
#define EP_WAKE_RESET_DELAY_US 100
#define EP_WAKE_DELAY_US 200
static uint64_t us;                      /* the fake clock */
static uint32_t qdf_system_ticks(void) { return us / 1000; }
#define qdf_system_ticks_to_msecs(x) (x)
#define qdf_udelay(x) (us += (x))
#define qdf_sleep_us(x) (us += (x))
static int awake;
static int pld_is_pci_ep_awake(int d) { us += 1; return awake; }
struct dev { int dev; };
struct scn { struct dev *qdf_dev; };
struct dp_rx_tid { uint32_t tid, defrag_timeout_ms; TAILQ_ENTRY(dp_rx_tid) defrag_waitlist_elem; };
struct dp_soc { struct {
    struct { TAILQ_HEAD(, dp_rx_tid) waitlist; uint32_t next_flush_ms, timeout_ms; int defrag_lock; } defrag;
    struct { int defrag_timeout_check; } flags; } rx; };
@FLUSH@
static void interrupt(struct dp_soc *soc) {
@GATE@
}
static void add(struct dp_soc *soc, struct dp_rx_tid *t) {   /* as dp_rx_defrag_waitlist_add */
    t->defrag_timeout_ms = qdf_system_ticks() + soc->rx.defrag.timeout_ms;
    if (TAILQ_EMPTY(&soc->rx.defrag.waitlist)) soc->rx.defrag.next_flush_ms = t->defrag_timeout_ms;
    TAILQ_INSERT_TAIL(&soc->rx.defrag.waitlist, t, defrag_waitlist_elem);
}
static int waiting(struct dp_soc *soc) {
    int n = 0; struct dp_rx_tid *t;
    TAILQ_FOREACH(t, &soc->rx.defrag.waitlist, defrag_waitlist_elem) n++;
    return n;
}
static uint64_t wait_us(int loop, uint64_t at) {
    struct dev d = {0}; struct scn s = {&d}, *scn = &s;
    uint32_t start_time, curr_time; int count = 0;
    us = at;
    if (loop) { awake = 0;
@LOOP1@
    } else { awake = 1;
@LOOP0@
    }
    return us - at;
}
int main(void) {
    int bad = 0, checks = 0;
    const uint64_t wrap = 1ULL << 32;
#define CHECK(x, ...) do { checks++; if (!(x)) { bad++; printf(__VA_ARGS__); } } while (0)
    /* a fragment is put on the list DT ms before the wrap, the next interrupt comes GAP ms later */
    int64_t before[] = { 3600000, 101, 100, 99, 50, 1, 0, -1 };
    uint32_t gap[] = { 0, 99, 100, 150, 5000, 86400000 };
    for (unsigned i = 0; i < sizeof before / sizeof *before; i++)
        for (unsigned j = 0; j < sizeof gap / sizeof *gap; j++) {
            struct dp_soc s; memset(&s, 0, sizeof s);
            struct dp_rx_tid a = {.tid = 1}, b = {.tid = 2};
            TAILQ_INIT(&s.rx.defrag.waitlist);
            s.rx.defrag.timeout_ms = 100; s.rx.flags.defrag_timeout_check = 1;
            uint64_t t0 = wrap - before[i];
            us = t0 * 1000; add(&s, &a);
            us = (t0 + gap[j]) * 1000; interrupt(&s);
            CHECK(waiting(&s) == (gap[j] < 100), "flush: added %lld ms before the wrap, %u ms later: %d waiting\n",
                  (long long)before[i], gap[j], waiting(&s));
            add(&s, &b); us += 200000; interrupt(&s);
            CHECK(waiting(&s) == 0, "flush: added %lld ms before the wrap, gap %u: later fragment never flushed\n",
                  (long long)before[i], gap[j]);
        }
    /* an endpoint that never answers: both loops give up after about 10 ms */
    for (int loop = 0; loop < 2; loop++)
        for (int ms = 0; ms <= 30; ms++) {
            uint64_t t = wait_us(loop, (wrap - ms) * 1000);
            CHECK(t >= 10000 && t < 12500, "EP loop %d, %d ms before the wrap: gave up after %llu us\n",
                  loop, ms, (unsigned long long)t);
        }
    printf("%d of %d tick wrap checks failed\n", bad, checks);
    return bad != 0;
}
"""
for name, text in (("FLUSH", flush), ("GATE", gate), ("LOOP0", loops[0]), ("LOOP1", loops[1])):
    code = code.replace(f"@{name}@", text)
with tempfile.TemporaryDirectory() as d:
    exe = Path(d) / "wrap"
    subprocess.run(["cc", "-O1", "-w", "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    try:
        sys.exit(subprocess.run([exe], timeout=60).returncode)
    except subprocess.TimeoutExpired:
        sys.exit("a wait loop does not end")
