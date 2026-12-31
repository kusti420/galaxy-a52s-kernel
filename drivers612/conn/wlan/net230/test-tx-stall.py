#!/usr/bin/env python3
"""Run the real overdue-Tx scan and stall report on a model descriptor pool.

usage: test-tx-stall.py QCA_WIFI_HOST_CMN
Proves which lines are printed and when. Contexts, locks and the values a
phone would show are not exercised.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

text = (Path(sys.argv[1])/'dp/wifi3.0/dp_main.c').read_text(errors='replace')


def cut(first, last_start):
    """Source from `first` to the closing brace of the function at `last_start`."""
    a = text.index(first)
    b = text.index(last_start, a)
    return text[a:text.index('\n}', b)+2]+'\n'


end = cut('static void dp_tx_stall_print_lost(', 'static void dp_tx_stall_end(')
scan = cut('static bool dp_tx_comp_delay_check(', 'static bool dp_tx_comp_delay_check(')
scan += cut('#define DP_TX_STALL_MAX_IDS', 'static void dp_find_missing_tx_comp(')
suspend = cut('static QDF_STATUS dp_runtime_suspend(', 'static QDF_STATUS dp_runtime_suspend(')
suspend += cut('static QDF_STATUS dp_bus_suspend(', 'static QDF_STATUS dp_bus_suspend(')
deinit = cut('static void dp_soc_deinit(void', 'static void dp_soc_deinit(void')
assert 'dp_tx_stall_end(soc, "driver teardown")' in deinit

prefix = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define MAX_TXDESC_POOLS 2
#define MAX_TCL_DATA_RINGS 3
#define MAX_VDEV_CNT 6
#define POOL 16
#define DP_TX_COMP_MAX_LATENCY_MS 60000
#define DP_TX_MAGIC_PATTERN_INUSE 0xABCD
#define DP_TX_MAGIC_PATTERN_FREE 0xDEAD
#define DP_TX_MAGIC_PATTERN_RELEASING 0xBEEF
#define DP_TX_MAGIC_PATTERN_LOST 0xFACE
#define DP_TX_DESC_MAX_LOST(n) ((n) / 4)
#define READ_ONCE(x) (*(volatile __typeof__(x) *)&(x))
#define qdf_spin_lock_bh(l) assert(!(*(l))++)
#define qdf_spin_unlock_bh(l) assert(!--(*(l)))
#define rcu_read_lock() assert(!readers++)
#define rcu_read_unlock() assert(!--readers)
#define qdf_trigger_self_recovery(...) (recoveries++)
#define QDF_TX_DESC_LEAK 0
#define DP_INVALID_VDEV_ID 0xff
#define DP_TX_DESC_FLAG_FLUSH 0x2000
#define DP_MOD_ID_CDP 0
#define DP_INTR_POLL 1
#define SUSPEND_DRAIN_WAIT 100
#define HAL_SRNG_FLUSH_EVENT 0
#define FEATURE_HAL_DELAYED_REG_WRITE
#define WBM_INT_ERROR_ALL 0
#define QDF_ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define qdf_atomic_test_bit(n, p) (!!(*(p) & (1UL << (n))))
typedef void *hal_ring_handle_t;
struct hal_srng { unsigned long srng_event; uint8_t reg_write_in_progress; };
#define QDF_STATUS_SUCCESS 0
#define QDF_STATUS_E_INVAL 1
#define QDF_STATUS_E_AGAIN 2
#define QDF_STATUS_E_TIMEOUT 3
#define IS_TX_DESC_POOL_STATUS_INACTIVE(p) 0
#define qdf_unlikely(x) (x)
#define qdf_mb()
#define qdf_system_ticks() now
#define qdf_system_ticks_to_msecs(x) (x)
#define qdf_ktime_to_ms(x) (x)
#define qdf_ktime_real_get() now
#define dp_tx_pkt_tracepoints_enabled() 0
#define DP_STATS_INC(a, b, c)
typedef int QDF_STATUS;
typedef uint64_t qdf_time_t;
struct cdp_soc_t; struct cdp_pdev;
struct nbuf { uint32_t prio; int qmap; };
typedef struct nbuf *qdf_nbuf_t;
struct dp_tx_desc_s { uint32_t magic, id; uint16_t length, flags; uint8_t vdev_id;
    uint64_t timestamp; qdf_nbuf_t nbuf; };
struct dp_tx_desc_pool_s { uint32_t pool_size; uint16_t num_lost; int flow_pool_lock;
    struct { void *cacheable_pages; uint16_t num_element_per_page; } desc_pages; };
struct dp_vdev { uint8_t vdev_id; int refs; };
struct dp_peer { struct dp_vdev *vdev; uint16_t peer_id;
    struct { struct { unsigned long last_tx_ts; } tx; } stats; };
struct dp_tx_queue { uint8_t ring_id; };
struct dp_srng { void *hal_srng; };
struct model_stats {
    struct { uint32_t invalid_release_source, wbm_internal_error[2], non_wbm_internal_err,
        tx_comp_exception, tx_comp_force_freed, hp_oos2, near_full; } tx;
    struct { uint32_t err_ring_pkts; struct { uint32_t hal_ring_access_fail,
        hal_ring_access_full_fail, invalid_rbm, invalid_link_cookie, invalid_cookie, stale_cookie,
        hal_reo_dest_dup, hal_wbm_rel_dup, hal_rxdma_err_dup, reo_cmd_send_fail; } err; } rx; };
struct dp_soc { struct model_stats stats;
    struct dp_srng wbm_desc_rel_ring, reo_reinject_ring, reo_cmd_ring; struct dp_tx_desc_pool_s tx_desc[MAX_TXDESC_POOLS];
    uint32_t tx_stall_max; uint32_t tx_stall_reported; qdf_time_t tx_stall_start; void *hal_soc;
    uint8_t num_tcl_data_rings; int intr_mode, int_timer; int tx_pending_rtpm;
    struct dp_srng tcl_data_ring[MAX_TCL_DATA_RINGS], tx_comp_ring[MAX_TCL_DATA_RINGS]; };
struct dp_pdev { int unused; };
static uint64_t now = 1000000;
static struct dp_tx_desc_s desc[MAX_TXDESC_POOLS][POOL];
static struct nbuf bufs[MAX_TXDESC_POOLS][POOL];
static struct dp_vdev vdevs[MAX_VDEV_CNT];
static struct dp_peer peers[MAX_VDEV_CNT];
static int present[MAX_VDEV_CNT];
static struct dp_soc soc_; static struct dp_pdev pdev_;
static int pending, free_during_walk = -1, free_during_copy = -1, given_up, readers, recoveries;
static char out[8192]; static int lines;

static void log_line(const char *fmt, ...)
{
    size_t n = strlen(out); va_list ap; va_start(ap, fmt);
    n += vsnprintf(out + n, sizeof(out) - n, fmt, ap); va_end(ap);
    snprintf(out + n, sizeof(out) - n, "\n"); lines++;
    assert(strlen(out + n) < 2 && n < sizeof(out) - 2);
}
#define dp_err(...) log_line(__VA_ARGS__)
/* the old per-id lines are not under test */
#define dp_err_rl(...) ((void)0)
#define dp_info(...)
#define dp_info_rl(...)
#define dp_init_info(...)
static int scnprintf(char *b, size_t s, const char *f, ...)
{
    va_list ap; int n; va_start(ap, f); n = vsnprintf(b, s, f, ap); va_end(ap);
    return n >= (int)s ? (int)s - 1 : n;
}
static void release(struct dp_tx_desc_s *d)
{
    d->magic = DP_TX_MAGIC_PATTERN_FREE; d->timestamp = 0; d->nbuf = NULL;
    d->vdev_id = DP_INVALID_VDEV_ID;
}
static struct dp_tx_desc_s *dp_tx_desc_find(struct dp_soc *s, int pool, int page, int off)
{
    int id = page * 8 + off; assert(readers == 1);
    if (free_during_walk >= 0 && id == 0 && pool == 0)
        release(&desc[0][free_during_walk]);
    return &desc[pool][id];
}
/* no dp_tx_comp_free_buf(), no dp_tx_desc_release(): the scan leaves the packet to the hardware */
static bool dp_tx_desc_in_use(struct dp_tx_desc_s *d) {return d->magic == DP_TX_MAGIC_PATTERN_INUSE;}
static bool dp_tx_desc_give_up(struct dp_tx_desc_pool_s *p, struct dp_tx_desc_s *d)
{
    assert(p->flow_pool_lock && dp_tx_desc_in_use(d) && d->nbuf);
    d->magic = DP_TX_MAGIC_PATTERN_LOST; p->num_lost++; given_up++; pending--;
    return true;
}
static uint32_t qdf_nbuf_get_priority(qdf_nbuf_t b) {return b->prio;}
static struct dp_vdev *dp_vdev_get_ref_by_id(struct dp_soc *s, uint8_t id, int mod)
{
    if (id >= MAX_VDEV_CNT || !present[id]) return NULL;
    vdevs[id].refs++; return &vdevs[id];
}
static void dp_vdev_unref_delete(struct dp_soc *s, struct dp_vdev *v, int mod) {v->refs--;}
static void dp_vdev_iterate_peer(struct dp_vdev *v,
    void (*f)(struct dp_soc *, struct dp_peer *, void *), void *arg, int mod)
{
    assert(v->refs > 0); f(&soc_, &peers[v->vdev_id], arg);
}
static void dp_tx_get_queue(struct dp_vdev *v, qdf_nbuf_t b, struct dp_tx_queue *q)
{
    q->ring_id = b->qmap % 3;
    if (free_during_copy >= 0 && b == &bufs[0][free_during_copy])
        release(&desc[0][free_during_copy]);
}
static struct hal_srng srngs[10];
static void hal_get_sw_hptp(void *h, void *ring, uint32_t *tp, uint32_t *hp)
{
    uint32_t n = (struct hal_srng *)ring - srngs; *hp = n * 10; *tp = n * 10 + 1;
}
static struct dp_soc *cdp_soc_t_to_dp_soc(struct cdp_soc_t *s) {return (struct dp_soc *)s;}
static struct dp_pdev *dp_get_pdev_from_soc_pdev_id_wifi3(struct dp_soc *s, uint8_t id) {return &pdev_;}
static struct cdp_pdev *dp_pdev_to_cdp_pdev(struct dp_pdev *p) {return (struct cdp_pdev *)p;}
static int32_t dp_get_tx_pending(struct cdp_pdev *p) {return pending;}
static void hal_srng_set_event(void *r, int e) {}
static void dp_flush_ring_hptp(struct dp_soc *s, void *r) {}
static void qdf_atomic_set(int *a, int v) {*a = v;}
static int dp_runtime_get_refcount(struct dp_soc *s) {return 0;}
static void qdf_timer_stop(int *t) {}
static void dp_rx_fst_update_pm_suspend_status(struct dp_soc *s, bool b) {}
static void qdf_sleep(int ms) {now += ms;}
static void dp_monitor_pktlog_reap_pending_frames(struct dp_pdev *p) {}
static void dp_suspend_fse_cache_flush(struct dp_soc *s) {}
'''

suffix = r'''
static struct cdp_soc_t *cdp(void) {return (struct cdp_soc_t *)&soc_;}
static void reset(void) {out[0] = 0; lines = 0;}
static void hold(int pool, int id, int vdev, uint64_t age)
{
    struct dp_tx_desc_s *d = &desc[pool][id];
    bufs[pool][id] = (struct nbuf){6, id};
    *d = (struct dp_tx_desc_s){DP_TX_MAGIC_PATTERN_INUSE, pool << 15 | id, 90, 2, vdev,
                               now - age, &bufs[pool][id]};
    pending++;
}
static void complete(int pool, int id) {release(&desc[pool][id]); pending--;}
static int has(const char *s) {return strstr(out, s) != NULL;}
static int count(const char *s)
{
    int n = 0; for (char *p = out; (p = strstr(p, s)); p++) n++; return n;
}
static void unreferenced(void)
{
    for (int i = 0; i < MAX_VDEV_CNT; i++) assert(!vdevs[i].refs);
}

int main(int argc, char **argv)
{
    soc_.stats = (struct model_stats){ .tx = {1, {2, 99}, 3, 4, 5, 6, 7},
        .rx = {11, {12, 13, 14, 15, 16, 17, 18, 19, 20, 21}} };
    soc_.wbm_desc_rel_ring.hal_srng = &srngs[7];
    soc_.reo_reinject_ring.hal_srng = &srngs[8];
    soc_.reo_cmd_ring.hal_srng = &srngs[9];
    srngs[2].srng_event = 1; srngs[3].reg_write_in_progress = 1;
    for (int i = 0; i < MAX_TXDESC_POOLS; i++) {
        soc_.tx_desc[i] = (struct dp_tx_desc_pool_s){.pool_size = POOL, .desc_pages = {desc, 8}};
        for (int j = 0; j < POOL; j++) release(&desc[i][j]);
    }
    soc_.num_tcl_data_rings = 3;
    for (int i = 0; i < 3; i++) {
        soc_.tcl_data_ring[i].hal_srng = &srngs[i + 1];
        soc_.tx_comp_ring[i].hal_srng = &srngs[i + 4];
        /* below: second Tx ring flush pending, third queued */
    }
    for (int i = 0; i < 3; i++) {
        present[i] = 1; vdevs[i].vdev_id = i;
        peers[i] = (struct dp_peer){&vdevs[i], 10 + i, {{i ? now - 100 * i : 0}}};
    }

    /* no stall: a young packet, then nothing pending */
    hold(0, 1, 0, 100);
    assert(dp_runtime_suspend(cdp(), 0) == QDF_STATUS_E_AGAIN);
    complete(0, 1);
    assert(dp_runtime_suspend(cdp(), 0) == QDF_STATUS_SUCCESS);
    assert(dp_bus_suspend(cdp(), 0) == QDF_STATUS_SUCCESS);
    assert(!lines);

    /* one overdue */
    hold(0, 3, 0, 61000); hold(0, 4, 0, 10);
    dp_runtime_suspend(cdp(), 0); unreferenced();
    if (argc > 1) fputs(out, stdout);
    assert(lines == 9);
    assert(has("tx stall start: overdue=1 in_use=2 freed_no_vdev=0\n"));
    assert(has("oldest: id=3 pool=0 vdev=0 prio=6 tcl=0 len=90 flags=0x2 age_ms=61000\n"));
    assert(has("newest: id=3 "));
    assert(has("per vdev: v0=1 other=0\n"));
    assert(has("ms since tx completion: v0/p10=-1 v1/p11=100 v2/p12=200\n"));
    assert(has("lost: bad_src=1 wbm_err=2 not_wbm=3 exception=4 forced=5 hp_oos=6 near_full=7\n"));
    assert(has("links head/tail: rel=70/71 reinject=80/81 cmd=90/91 tcl_flush=0x2 tcl_queued=0x4\n"));
    assert(has("rx errors: err_pkts=11 ring_fail=12 ring_full=13 bad_rbm=14 bad_link=15 bad_cookie=16 "
               "stale=17 dup=18/19/20 cmd_fail=21\n"));
    assert(has("head/tail: tcl0=10/11 tcl1=20/21 tcl2=30/31 comp0=40/41 comp1=50/51 comp2=60/61\n"));

    /* still stalled: from 1 to 3 packets is one more report, then silence */
    reset(); hold(0, 5, 0, 70000); hold(0, 6, 0, 65000);
    for (int i = 0; i < 20; i++) { now += 500; dp_runtime_suspend(cdp(), 0); }
    assert(lines == 9 && has("tx stall grows: overdue=3 in_use=4 freed_no_vdev=0\n"));
    reset(); hold(0, 7, 0, 61000); dp_runtime_suspend(cdp(), 0); assert(!lines);   /* 4 < 2 * 3 */

    /* stall ends by a scan that finds none */
    complete(0, 3); complete(0, 5); complete(0, 6); complete(0, 7);
    dp_runtime_suspend(cdp(), 0);
    assert(lines == 2 && has("end (no overdue): seen_ms=10000 max_overdue=4\n"));

    /* second stall reports again: many overdue on two vdevs, bus suspend */
    reset(); complete(0, 4);
    for (int i = 0; i < 6; i++) hold(0, i, 0, 61000 + i);
    for (int i = 0; i < 3; i++) hold(1, i, 2, 90000 + i);
    assert(dp_bus_suspend(cdp(), 0) == QDF_STATUS_E_TIMEOUT); unreferenced();
    assert(count("tx stall start: overdue=9 in_use=9 freed_no_vdev=0\n") == 1 && lines == 9);
    assert(has("oldest: id=32770 pool=1 vdev=2 "));
    assert(has("newest: id=0 pool=0 vdev=0 "));
    assert(has("per vdev: v0=6 v2=3 other=0\n"));
    assert(has("completion: v0/p10=-1 v2/p12="));

    /* ends because nothing is pending: no scan runs then */
    reset();
    for (int i = 0; i < 6; i++) complete(0, i);
    for (int i = 0; i < 3; i++) complete(1, i);
    dp_runtime_suspend(cdp(), 0);
    assert(lines == 2 && has("end (no tx pending)") && has("max_overdue=9\n"));
    reset(); dp_bus_suspend(cdp(), 0); dp_tx_stall_end(&soc_, "x"); assert(!lines);

    /* freed during the walk: ahead of it, and while being copied */
    reset(); hold(0, 2, 0, 80000); hold(0, 9, 0, 61000); hold(0, 10, 1, 99000);
    free_during_walk = 9; free_during_copy = 10;
    dp_runtime_suspend(cdp(), 0); unreferenced();
    assert(has("overdue=1 in_use=2 freed_no_vdev=0\n") && has("oldest: id=2 ") && has("newest: id=2 "));
    assert(has("per vdev: v0=1 other=0\n"));
    free_during_walk = free_during_copy = -1;
    complete(0, 2); pending = 0; dp_runtime_suspend(cdp(), 0);

    /* more vdevs than listed; a descriptor whose vdev is gone */
    reset();
    for (int i = 0; i < 6; i++) hold(1, i, i, 61000);
    hold(0, 12, DP_INVALID_VDEV_ID, 62000);
    dp_runtime_suspend(cdp(), 0); unreferenced();
    assert(has("overdue=6 in_use=7 freed_no_vdev=1\n") && !has("id=12 "));
    assert(has("per vdev: v0=1 v1=1 v2=1 v3=1 other=2\n"));
    assert(has("oldest: id=32768 pool=1 vdev=0 "));
    assert(given_up == 1 && desc[0][12].nbuf);   /* once, and it keeps its buffer */
    dp_runtime_suspend(cdp(), 0); assert(given_up == 1 && !recoveries && !has("corrupted"));
    return 0;
}
'''

# the report must not repeat while one stall lasts
guard = 'if (scan->overdue < 2 * soc->tx_stall_reported)'
assert scan.count(guard) == 1

with tempfile.TemporaryDirectory() as tmp:
    def run(name, body, check):
        src = Path(tmp)/(name+'.c')
        src.write_text(prefix+end+body+suspend+suffix)
        exe = Path(tmp)/name
        subprocess.run(['gcc', '-std=gnu11', '-Wall', '-Werror', '-Wno-unused',
                        '-fsanitize=address,undefined', '-o', exe, src], check=True)
        return subprocess.run([exe], check=check, capture_output=not check)

    run('real', scan, True)
    mutant = run('mutant', scan.replace(guard, 'if (0)'), False)
    assert mutant.returncode, 'mutant that reports every scan passed'
    mutant = run('once', scan.replace(guard, 'if (soc->tx_stall_reported)'), False)
    assert mutant.returncode, 'mutant that never reports growth passed'
    mutant = run('swapped', scan.replace('flush |= 1 << i;', 'queued |= 1 << i;'), False)
    assert mutant.returncode, 'mutant that mixes up waiting Tx heads passed'
    print('test-tx-stall: ok (mutants that report every scan, or never growth: red)')
    if '--print' in sys.argv:
        subprocess.run([Path(tmp)/'real', 'print'], check=True)
