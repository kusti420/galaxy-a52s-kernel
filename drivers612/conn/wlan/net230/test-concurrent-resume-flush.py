#!/usr/bin/env python3
"""Replay TX and REO producers committed to deferral during a resume scan.

Run with a source directory prepared by bsp612/round/wlan/source.sh.
Compile the TX wrappers, REO publication blocks, and runtime resume
from the prepared source. Mock PM entry, ring MMIO and timer operations.
"""
import pathlib
import re
import subprocess
import sys
import tempfile


root = pathlib.Path(sys.argv[1]) / "qca-wifi-host-cmn/dp/wifi3.0"
tx = (root / "dp_tx.c").read_text()
pm_region = tx[tx.index("void\ndp_tx_ring_access_end_wrapper(") :]
wrappers = re.findall(r"^void\ndp_tx_ring_access_end_wrapper\(.*?^}", pm_region,
                      re.MULTILINE | re.DOTALL)
assert len(wrappers) == 2, "expected runtime-PM and system-only TX wrappers"
main = (root / "dp_main.c").read_text()
flush = re.search(r"^(?:static )?void dp_flush_ring_hptp\(.*?^}", main,
                  re.MULTILINE | re.DOTALL)
assert flush, "expected common flush function"
runtime_resume = re.search(
    r"^static QDF_STATUS dp_runtime_resume\(struct cdp_soc_t \*soc_hdl, uint8_t pdev_id\)"
    r"\n\{.*?^}", main, re.MULTILINE | re.DOTALL)
assert runtime_resume, "expected runtime resume function"

reo_functions = []
reo_names = []
for hal in ("li", "be"):
    source = (root.parents[1] / f"hal/wifi3.0/{hal}/hal_{hal}_reo.c").read_text()
    blocks = re.findall(
        r"\tif \(hif_pm_runtime_get\(hal_soc->hif_handle,\n"
        r"\s*RTPM_ID_HAL_REO_CMD, (?:true|false)\) == 0\) \{.*?^\t}$",
        source, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 3, (hal, len(blocks))
    for operation, block in zip(("get_queue_stats", "flush_cache", "update_rx_reo_queue"),
                                blocks):
        name = f"reo_{hal}_{operation}"
        reo_names.append(name)
        reo_functions.append(f"""
static void {name}(struct dp_soc *hal_soc, struct ring *hal_ring_hdl)
{{
    void *hal_soc_hdl = hal_soc->hal_soc;
{block}
}}
""")

support = r"""
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { HAL_SRNG_FLUSH_EVENT, RTPM_ID_DW_TX_HW_ENQUEUE, HIF_PM_LINK_STATE_UP,
       RTPM_ID_HAL_REO_CMD, MAX_TCL_DATA_RINGS = 2, DP_INTR_POLL = 1,
       DP_INTR_POLL_TIMER_MS = 1, DP_FLUSH_WAIT_CNT = 10,
       DP_RUNTIME_SUSPEND_WAIT_MS = 10, QDF_STATUS_SUCCESS = 0 };
typedef int QDF_STATUS;
struct ring {
    pthread_mutex_t lock;
    int sw, hw, kicks, refreshes, flushes, stamp;
    atomic_int mark;
};
typedef struct ring *hal_ring_handle_t;
struct cdp_soc_t { int unused; };
struct dp_soc {
    void *hif_handle, *hal_soc;
    atomic_int tx_pending_rtpm, refs;
    int puts, intr_mode, int_timer;
    struct { struct ring *hal_srng; } tcl_data_ring[MAX_TCL_DATA_RINGS], reo_cmd_ring;
};
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static bool sampled, scan_entered, scan_done, concurrent;
static int pm_get;
static atomic_bool on;
static _Thread_local bool ring_locked, scanner;

static void scan_point(void)
{
    if (!concurrent || !scanner)
        return;
    pthread_mutex_lock(&gate);
    scan_entered = true;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&gate);
}

static bool sample_state(void)
{
    bool state = atomic_load(&on);

    if (concurrent) {
        pthread_mutex_lock(&gate);
        sampled = true;
        pthread_cond_broadcast(&cv);
        while (!scan_entered)
            pthread_cond_wait(&cv, &gate);
        pthread_mutex_unlock(&gate);
    }
    return state;
}

static int hal_srng_lock(struct ring *r)
{
    scan_point();
    if (ring_locked)
        abort();
    pthread_mutex_lock(&r->lock);
    ring_locked = true;
    return 0;
}

static int hal_srng_unlock(struct ring *r)
{
    if (!ring_locked)
        abort();
    ring_locked = false;
    pthread_mutex_unlock(&r->lock);
    if (concurrent && !scanner) {
        /* Hold a producer that dropped the lock until the scan finishes. */
        pthread_mutex_lock(&gate);
        while (!scan_done)
            pthread_cond_wait(&cv, &gate);
        pthread_mutex_unlock(&gate);
    }
    return 0;
}

static int hal_srng_access_start_unlocked(void *soc, struct ring *r)
{
    if (!ring_locked)
        abort();
    r->refreshes++;
    return 0;
}

static int hal_srng_access_start(void *soc, struct ring *r)
{
    hal_srng_lock(r);
    return hal_srng_access_start_unlocked(soc, r);
}

static void hal_srng_access_end(void *soc, struct ring *r)
{
    r->hw = r->sw;
    r->kicks++;
    hal_srng_unlock(r);
}

static int hal_srng_get_clear_event(struct ring *r, int ev)
{
    int mark = atomic_exchange(&r->mark, 0);

    if (!ring_locked)
        scan_point();
    return mark;
}

#define dp_tx_hal_ring_access_end_reap(s, r) hal_srng_unlock(r)
#define hal_srng_access_end_reap(s, r) hal_srng_unlock(r)
#define dp_tx_ring_access_end(s, r, c) hal_srng_access_end((s)->hal_soc, r)
#define hal_srng_set_event(r, e) atomic_store(&(r)->mark, 1)
#define hal_srng_inc_flush_cnt(r) ((r)->flushes++)
#define hal_srng_set_flush_last_ts(r) ((r)->stamp++)
#define hif_system_pm_state_check(h) (!sample_state())
#define hif_pm_get_link_state(h) (sample_state() ? HIF_PM_LINK_STATE_UP : 0)
#define dp_get_rtpm_tput_policy_requirement(s) 0
static int hif_pm_runtime_get(void *hif, int id, bool critical)
{
    if (id == RTPM_ID_HAL_REO_CMD || pm_get == -EAGAIN)
        return sample_state() ? 0 : pm_get;
    return pm_get;
}

#define hif_pm_runtime_put(h, i) (((struct dp_soc *)(h))->puts++)
#define dp_runtime_get(s) ((void)atomic_fetch_add(&(s)->refs, 1))
#define dp_runtime_put(s) ((void)atomic_fetch_sub(&(s)->refs, 1))
#define dp_runtime_get_refcount(s) atomic_load(&(s)->refs)
#define qdf_atomic_inc(p) ((void)atomic_fetch_add(p, 1))
#define qdf_atomic_set(p, n) atomic_store(p, n)
#define qdf_sleep(ms) sched_yield()
#define qdf_timer_mod(...) ((void)0)
#define dp_rx_fst_update_pm_suspend_status(...) ((void)0)
#define cdp_soc_t_to_dp_soc(s) ((struct dp_soc *)(s))
#define dp_debug(...) ((void)0)
"""
driver = r"""
static struct ring ring = { .lock = PTHREAD_MUTEX_INITIALIZER };
static struct dp_soc soc;
static void (*reo_send)(struct dp_soc *, struct ring *);

static void *send_one(void *unused)
{
    hal_srng_lock(&ring);
    ring.sw++;
    if (reo_send)
        reo_send(&soc, &ring);
    else
        dp_tx_ring_access_end_wrapper(&soc, &ring, 0);
    return NULL;
}

static void *resume_one(void *unused)
{
    scanner = true;
    if (concurrent) {
        pthread_mutex_lock(&gate);
        while (!sampled)
            pthread_cond_wait(&cv, &gate);
        pthread_mutex_unlock(&gate);
    }
    atomic_store(&on, true);
    if (TEST_RUNTIME && pm_get)
        dp_runtime_resume((struct cdp_soc_t *)&soc, 0);
    else
        dp_flush_ring_hptp(&soc, &ring);
    pthread_mutex_lock(&gate);
    scan_done = true;
    pthread_cond_broadcast(&cv);
    pthread_mutex_unlock(&gate);
    scanner = false;
    return NULL;
}

static void reset(int get, bool race)
{
    ring.sw = ring.hw = ring.kicks = ring.refreshes = ring.flushes = ring.stamp = 0;
    soc = (struct dp_soc){ .hif_handle = &soc };
    atomic_store(&ring.mark, 0);
    atomic_store(&on, false);
    sampled = scan_entered = scan_done = false;
    reo_send = NULL;
    pm_get = get;
    concurrent = race;
}

static int check(const char *name, int defers, int puts)
{
    int mark = atomic_load(&ring.mark);
    int ok = ring.sw == 1 && ring.hw == 1 && ring.kicks == 1 && !mark &&
        ring.flushes == defers && ring.stamp == defers &&
        atomic_load(&soc.tx_pending_rtpm) == 0 && soc.puts == puts &&
        !atomic_load(&soc.refs);
    printf("%s %s SW=%d HW=%d mark=%d bells=%d flushes=%d pending=%d puts=%d\n",
           ok ? "PASS" : "FAIL", name, ring.sw, ring.hw, mark, ring.kicks,
           ring.flushes, atomic_load(&soc.tx_pending_rtpm), soc.puts);
    return !ok;
}

static int concurrent_send(const char *name, int get,
                           void (*reo)(struct dp_soc *, struct ring *))
{
    pthread_t tx, resume;
    reset(get, true);
    reo_send = reo;
    if (reo)
        soc.reo_cmd_ring.hal_srng = &ring;
    else
        soc.tcl_data_ring[1].hal_srng = &ring;
    if (pthread_create(&tx, NULL, send_one, NULL) ||
        pthread_create(&resume, NULL, resume_one, NULL) ||
        pthread_join(tx, NULL) || pthread_join(resume, NULL))
        abort();
    return check(name, 1, TEST_RUNTIME && !get);
}

int main(void)
{
    int failures = 0;
    reset(0, false);
    dp_flush_ring_hptp(&soc, NULL);
    dp_flush_ring_hptp(&soc, &ring);
    if (ring.kicks || ring.refreshes || ring.stamp || atomic_load(&ring.mark))
        return 2;
    puts("PASS no-mark and absent-ring controls");

    send_one(NULL);
    resume_one(NULL);
    failures += check("mark before scan", 1, TEST_RUNTIME);

    reset(0, false);
    resume_one(NULL);
    send_one(NULL);
    failures += check("TX samples ON", 0, TEST_RUNTIME);

    failures += concurrent_send("system PM, TX sampled SUSPENDING before scan", 0, NULL);
#if TEST_RUNTIME
    failures += concurrent_send("runtime PM, EBUSY and link-down sampled before scan", -EBUSY, NULL);
    failures += concurrent_send("runtime PM, EINPROGRESS and link-down sampled before scan", -EINPROGRESS, NULL);
    failures += concurrent_send("runtime PM, EAGAIN from SUSPENDING before scan", -EAGAIN, NULL);
    REO_CASES

    reset(-EBUSY, false);
    resume_one(NULL);
    send_one(NULL);
    failures += check("EBUSY with link already up", 0, 0);

    reset(-EAGAIN, false);
    resume_one(NULL);
    reo_send = reo_li_get_queue_stats;
    send_one(NULL);
    failures += check("REO with runtime PM already available", 0, 1);
#endif
    return !!failures;
}
"""

failures = 0
with tempfile.TemporaryDirectory() as work:
    for runtime, wrapper in enumerate(reversed(wrappers)):
        print("FEATURE_RUNTIME_PM" if runtime else "DP_POWER_SAVE", flush=True)
        executable = pathlib.Path(work) / "resume-flush"
        subprocess.run(["clang", "-std=c11", "-Wall", "-Werror", "-Wno-unused-function",
                        "-pthread", f"-DTEST_RUNTIME={runtime}", "-x", "c", "-",
                        "-o", executable],
                       input=support + wrapper + "\n" + flush[0] + "\n"
                       + runtime_resume[0] + "".join(reo_functions)
                       + driver.replace("REO_CASES", "\n".join(
                           f'failures += concurrent_send("{name} after resume scan", '
                           f'-EAGAIN, {name});' for name in reo_names)),
                       text=True, check=True)
        failures += subprocess.run([executable], timeout=10).returncode != 0
sys.exit(bool(failures))
