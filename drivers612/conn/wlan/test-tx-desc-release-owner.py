#!/usr/bin/env python3
"""A TX descriptor is released once, by the completion of its packet, also when the scan gave the packet up before.

Runs the real functions of the source: the completion arrives at every point of the scan which gives up overdue
descriptors, the scan at every point of the completion, for every kind of completion, and a new packet may take the
descriptor in between. At the end every buffer is freed once, the count of packets on their way is right and the free
list holds every descriptor once.
Then the completion which comes after its packet was given up and any number of new packets were sent: for every kind of
completion, and in random schedules in which packets, scans, completions, interfaces and pools come and go inside each
other. A packet is released by its own completion only, no new packet gets its descriptor before, and no completion writes
into the descriptor of another packet. The memory of the pools is the subject of test-tx-desc-lifetime.py.
Then the same with planted mistakes, each of them has to be found.
Usage: test-tx-desc-release-owner.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

DP = Path(sys.argv[1]) / "qca-wifi-host-cmn/dp/wifi3.0"


def fn(path, name, optional=False):
    text = (DP / path).read_text(errors="replace")
    # the first one: with flow control V2, AC based flow control and descriptor tracking, as the driver is built
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


functions = "\n".join(
    [fn("dp_tx_desc.h", n, True) for n in ("dp_tx_desc_id_gen", "dp_tx_desc_magic_inuse")]
    + [fn("dp_tx_desc.h", "dp_tx_desc_set_magic")]
    + [fn("dp_tx.c", n, True) for n in ("dp_tx_desc_give_up", "dp_tx_desc_claim_lost")]
    + [fn("dp_tx_desc.h", n, True) for n in ("dp_tx_desc_in_use", "dp_tx_desc_claim_release", "dp_tx_desc_retire_cookie",
                                             "dp_tx_comp_claim")] + [fn("dp_tx_desc.h", "dp_tx_desc_find")]
    + [fn("dp_tx_desc.h", n) for n in ("dp_tx_get_desc_flow_pool", "dp_tx_put_desc_flow_pool",
                                       "dp_tx_is_threshold_reached", "dp_tx_adjust_flow_pool_state",
                                       "dp_tx_desc_alloc", "dp_tx_desc_free")]
    + [fn("dp_tx.c", n) for n in ("dp_tx_desc_release", "dp_tx_comp_free_buf", "dp_tx_comp_process_desc_list",
                                  "dp_tx_desc_check_corruption")]
    + [fn("li/dp_li_tx.c", n) for n in ("dp_tx_comp_get_params_from_hal_desc_li", "dp_tx_process_htt_completion_li",
                                        "dp_tx_desc_pool_init_li")] + [fn("dp_tx.c", "dp_tx_comp_handler")]
    + [fn("dp_main.c", n) for n in ("dp_tx_comp_delay_check", "dp_find_missing_tx_comp")])
types = (DP / "dp_types.h").read_text(errors="replace")
MAGIC = "\n".join(re.findall(r"^#define DP_TX_MAGIC_PATTERN_\w+\s+\w+$", types, re.M))
MAGIC += "\n" + "\n".join(re.findall(r"^#define DP_TX_DESC_(?:ID_\w+\s+\w+|MAX_LOST\(.*)$", (DP / "dp_tx_desc.h").read_text(), re.M))
PARAMS = "".join(re.findall(r"^struct dp_tx_comp_params \{\n.*?^\};\n", types, re.M | re.S))
FLAGS = "\n".join(re.findall(r"^#define DP_TX_DESC_FLAG_\w+\s+\w+$", (DP / "dp_tx.h").read_text(), re.M))

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
@MAGIC@
@FLAGS@
typedef struct buf { int freed, packet; } *qdf_nbuf_t;
@PARAMS@
typedef uint64_t qdf_time_t;
typedef void *hal_ring_handle_t;
typedef int qdf_spinlock_t;
typedef enum { QDF_STATUS_SUCCESS } QDF_STATUS;
struct dp_intr { int dp_intr_id; };
struct dp_vdev { int stats; };
struct dp_peer { int stats; };
struct dp_tx_ext_desc_elem_s { void *vaddr, *tso_desc, *tso_num_desc, *me_buffer; };
struct hal_tx_completion_status { int peer_id, tid, release_src, ppdu_id, ack_frame_rssi, tsf, first_msdu, last_msdu, status; };
struct cdp_tid_tx_stats { int htt_status_cnt[16]; };
struct dp_soc;
struct dp_pdev { struct dp_soc *soc; int num_tx_outstanding, is_pdev_down, pdev_id, delay_stats_flag;
	struct { struct { struct cdp_tid_tx_stats tid_tx_stats[1][9]; } tid_stats; } stats; };
struct dp_tx_desc_s { struct dp_tx_desc_s *next; qdf_nbuf_t nbuf; uint16_t length; uint32_t magic; uint16_t flags;
	uint32_t id; uint64_t dma_addr, timestamp; uint8_t vdev_id, tx_status, pool_id, buffer_src, frm_type; uint16_t peer_id;
	struct dp_pdev *pdev; struct dp_tx_ext_desc_elem_s *msdu_ext_desc; int comp; };
#define fallthrough __attribute__((__fallthrough__))
enum dp_fl_ctrl_threshold { DP_TH_BE_BK, DP_TH_VI, DP_TH_VO, DP_TH_HI, FL_TH_MAX };
enum flow_pool_status { FLOW_POOL_ACTIVE_UNPAUSED, FLOW_POOL_ACTIVE_PAUSED, FLOW_POOL_BE_BK_PAUSED, FLOW_POOL_VI_PAUSED,
	FLOW_POOL_VO_PAUSED, FLOW_POOL_INVALID, FLOW_POOL_INACTIVE, FLOW_POOL_ACTIVE_UNPAUSED_REATTACH };
struct dp_tx_desc_pool_s { uint16_t pool_size, avail_desc, start_th[4], stop_th[4]; int status, pkt_drop_no_desc, flow_pool_id;
	qdf_time_t latest_pause_time[4], max_pause_time[4]; struct dp_tx_desc_s *freelist; qdf_spinlock_t flow_pool_lock;
	struct { void **cacheable_pages; int num_element_per_page, num_pages; } desc_pages; int elem_size; uint8_t cookie_gen;
	uint16_t num_lost; struct dp_tx_desc_mem *mem; };
struct dp_tx_desc_mem { struct { void **cacheable_pages; int num_element_per_page, num_pages; } pages; int elem_size; };
#ifndef DP_TX_MAGIC_PATTERN_LOST
#define DP_TX_MAGIC_PATTERN_LOST 0
#endif
struct dp_srng { int x; };
#define MAX_TXDESC_POOLS 1
struct dp_soc { struct dp_tx_desc_pool_s tx_desc[1]; struct { int pkt_drop_no_pool; } pool_stats; void *hal_soc, *htt_handle,
	*osdev, *hif_handle; struct dp_srng tx_comp_ring[1]; int num_tx_exception;
	void (*pause_cb)(int, int, int);
	struct { void (*tx_comp_get_params_from_hal_desc)(struct dp_soc *, void *, struct dp_tx_desc_s ** @ARG1@);
		 void (*dp_tx_process_htt_completion)(struct dp_soc *, struct dp_tx_desc_s * @ARG2@, uint8_t *, uint8_t); } arch_ops; };
struct htt_soc { void *htt_logger_handle; };
struct dp_tx_stall_scan { int in_use, freed_no_vdev; };
enum netif_action_type { WLAN_WAKE_ALL_NETIF_QUEUE, WLAN_NETIF_ACTION_TYPE_NONE, WLAN_NETIF_BE_BK_QUEUE_OFF,
	WLAN_NETIF_VI_QUEUE_OFF, WLAN_NETIF_VO_QUEUE_OFF, WLAN_NETIF_PRIORITY_QUEUE_OFF, WLAN_NETIF_BE_BK_QUEUE_ON,
	WLAN_NETIF_VI_QUEUE_ON, WLAN_NETIF_VO_QUEUE_ON, WLAN_NETIF_PRIORITY_QUEUE_ON };
enum netif_reason_type { WLAN_DATA_FLOW_CTRL_BE_BK, WLAN_DATA_FLOW_CTRL_VI, WLAN_DATA_FLOW_CTRL_VO, WLAN_DATA_FLOW_CTRL_PRI };
enum dp_tx_event_type { DP_TX_COMP_UNMAP, DP_TX_COMP_MSDU_EXT };
enum { HAL_TX_COMP_RELEASE_SOURCE_TQM, HAL_TX_COMP_RELEASE_SOURCE_FW = 3, HAL_TX_COMP_RELEASE_SOURCE_REO = 9 };
enum { HTT_TX_FW2WBM_TX_STATUS_OK, HTT_TX_FW2WBM_TX_STATUS_DROP, HTT_TX_FW2WBM_TX_STATUS_TTL,
	HTT_TX_FW2WBM_TX_STATUS_REINJECT, HTT_TX_FW2WBM_TX_STATUS_INSPECT, HTT_TX_FW2WBM_TX_STATUS_MEC_NOTIFY,
	HTT_TX_FW2WBM_TX_STATUS_VDEVID_MISMATCH };
enum { HAL_TX_TQM_RR_FRAME_ACKED, HAL_TX_TQM_RR_REM_CMD_REM, HAL_TX_TQM_RR_REM_CMD_TX };
enum { DP_MOD_ID_TX_COMP, DP_MOD_ID_HTT_COMP, QDF_MODULE_ID_DP, QDF_TRACE_LEVEL_ERROR, WBM_INT_ERROR_ALL,
	HAL_TX_COMP_RELEASE_REASON_FW, dp_tx_frm_tso = 5, QDF_DMA_TO_DEVICE, HTT_INVALID_PEER, HTT_INVALID_TID,
	CDP_MAX_DATA_TIDS = 9, CDP_MAX_TX_HTT_STATUS = 16, DP_TX_NAPI_BUDGET_DIV_MASK = 0, HAL_TX_COMP_HTT_STATUS_LEN = 16,
	RTPM_ID_DP_TX_DESC_ALLOC_FREE, QDF_TX_DESC_LEAK };
#define DP_INVALID_VDEV_ID 0xff
#define DP_INVALID_PEER 0xffff
#define DP_TX_COMP_MAX_LATENCY_MS 60000
#define likely(x) (x)
#define qdf_likely(x) (x)
#define qdf_unlikely(x) (x)
#define qdf_assert(x) ((void)0)
#define qdf_assert_always(x) do { if (!(x)) { bugs++; } } while (0)
#define HTT_TX_WBM_COMPLETION_V2_TX_STATUS_GET(x) (htt_status)
#define HTT_TX_WBM_COMPLETION_V2_VALID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_SW_PEER_ID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_TID_NUM_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_SCH_CMD_ID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_ACK_FRAME_RSSI_GET(x) 0

static void hook(void);
static struct dp_soc soc_;
static struct dp_pdev pdev = { &soc_ };
static struct dp_tx_desc_s descs[4];
static void *pages[1] = { descs };
static struct dp_tx_desc_mem mem = { { pages, 4, 1 }, sizeof(descs[0]) };
/* the completion ring */
static struct comp { uint32_t cookie; int source, status, peer, packet; } comps[16];
static unsigned int comp_head, comp_tail;
static void freed(struct buf *b);
static void pool_free(void);
static struct htt_soc htt;
static struct dp_vdev the_vdev;
static int htt_status, bugs, resets, recoveries, now_ms = 1000000;

#define LOG(...) hook()
#define dp_err_rl LOG
#define dp_err LOG
#define dp_tx_comp_info_rl LOG
#define dp_tx_comp_alert LOG
#define dp_tx_comp_err LOG
#define dp_tx_debug LOG
#define QDF_TRACE LOG
#define DP_STATS_INC(...) hook()
#define DP_STATS_INCC(...) ((void)0)
#define DP_STATS_INC_PKT(...) ((void)0)
#define DP_HIST_INIT() ((void)0)
#define DP_TX_HIST_STATS_PER_PDEV() ((void)0)
#define DP_HIST_PACKET_COUNT_INC(x) hook()
#define IS_TX_DESC_POOL_STATUS_INACTIVE(p) ((p)->status == FLOW_POOL_INACTIVE)
#define cmpxchg(p, o, n) (hook(), __sync_val_compare_and_swap(p, o, n))
#define qdf_atomic_dec(p) (--*(p))
#define qdf_atomic_read(p) (*(p))
static void qdf_spin_lock_bh(qdf_spinlock_t *l) { hook(); if (*l) bugs++; *l = 1; }
static void qdf_spin_unlock_bh(qdf_spinlock_t *l) { *l = 0; hook(); }
/* no buffer any more: somebody else released this descriptor before */
static void qdf_nbuf_free(qdf_nbuf_t b) { hook(); if (b) { b->freed++; freed(b); } else bugs++; hook(); }
#define rcu_read_lock() ((void)0)
#define rcu_read_unlock() hook()
#define rcu_dereference_raw(p) (p)
#define dp_tx_desc_rtpm_get(s) ((void)0)
#define dp_tx_desc_rtpm_put(s) ((void)0)
#define qdf_nbuf_orphan(b) ((void)(b)->freed)
static void dp_tx_outstanding_inc(struct dp_pdev *p) { p->num_tx_outstanding++; }
static void dp_tx_outstanding_dec(struct dp_pdev *p) { hook(); p->num_tx_outstanding--; }
#define dp_tx_unmap(s, d) hook()
#define qdf_nbuf_unmap_nbytes_single_paddr(...) hook()
#define qdf_get_system_timestamp() 0
#define qdf_system_ticks() now_ms
#define qdf_system_ticks_to_msecs(x) (x)
#define qdf_ktime_to_ms(x) 0
#define qdf_ktime_real_get() 0
#define dp_tx_pkt_tracepoints_enabled() false
#define READ_ONCE(x) (x)
#define dp_tx_stall_add(...) hook()
#define dp_tx_stall_report(...) ((void)0)
#define dp_tx_desc_pool_deinit(...) ((void)0)
#define dp_tx_desc_pool_free(...) pool_free()
#define dp_tx_get_event_type(f) 0
#define dp_non_std_htt_tx_comp_free_buff(s, d) ((void)0)
#define dp_mesh_tx_comp_free_buff(s, d) ((void)0)
#define dp_tx_desc_history_add(...) ((void)0)
#define dp_tx_tso_seg_history_add(...) ((void)0)
#define dp_tx_tso_unmap_segment(...) ((void)0)
#define dp_tx_tso_desc_release(...) ((void)0)
#define dp_tx_me_free_buf(...) ((void)0)
#define dp_tx_ext_desc_free(...) ((void)0)
#define hal_tx_ext_desc_get_tso_enable(v) 0
#define qdf_nbuf_is_cloned(b) 0
#define qdf_nbuf_len(b) 0
#define hal_tx_comp_get_release_reason(...) 0
#define hal_tx_comp_get_status(...) ((void)0)
#define hal_tx_comp_get_tx_status(h) (((struct comp *)(h))->status + 1)
#define hal_tx_comp_get_htt_desc(h, x) (htt_status = ((struct comp *)(h))->status)
#define hal_tx_comp_desc_sync(h, c, x) (hook(), *(c) = ((struct comp *)(h))->cookie + 1)
#define hal_tx_comp_get_desc_id(h) (((struct comp *)(h))->cookie)
#define hal_tx_comp_get_peer_id(h) (((struct comp *)(h))->peer)
#define hal_dump_comp_desc(...) ((void)0)
#define hal_get_wbm_internal_error(...) 0
#define hal_tx_comp_get_buffer_type(...) 0
#define dp_handle_wbm_internal_error(...) ((void)0)
#define hal_tx_comp_get_buffer_source(s, h) (((struct comp *)(h))->source)
#define dp_tx_comp_process_tx_status(...) hook()
#define dp_tx_comp_process_desc(s, d, t, p) dp_tx_comp_free_buf(s, d)
#define dp_tx_update_peer_basic_stats(...) ((void)0)
#define dp_peer_get_ref_by_id(...) NULL
#define dp_peer_unref_delete(...) ((void)0)
#define dp_vdev_get_ref_by_id(...) (&the_vdev)
#define dp_vdev_unref_delete(...) ((void)0)
#define dp_is_vdev_tx_delay_stats_enabled(v) 0
#define dp_tx_compute_delay(...) ((void)0)
#define htt_wbm_event_record(...) ((void)0)
#define dp_tx_process_mec_notify_li(...) ((void)0)
/* both end with the release, as the real ones */
#define dp_tx_reinject_handler(s, v, d, x) (dp_tx_comp_free_buf(s, d), dp_tx_desc_release(d, (d)->pool_id))
#define dp_tx_inspect_handler(s, v, d, x) (dp_tx_comp_free_buf(s, d), dp_tx_desc_release(d, (d)->pool_id))
#define hal_srng_get_num_entries(...) 4
#define dp_tx_comp_get_loop_pkt_limit(s) 64
#define dp_srng_test_and_update_nf_params(...) 0
#define dp_srng_access_start(...) 0
#define dp_srng_access_end(...) hook()
#define hal_srng_dst_num_valid(...) (comp_tail - comp_head)
#define hal_srng_dst_num_valid_locked(...) 0
#define hal_srng_dst_peek_sync_locked(...) NULL
#define dp_srng_dst_inv_cached_descs(...) ((void)0)
#define dp_srng_dst_get_next(...) (comp_head != comp_tail ? (void *)&comps[comp_head++ % 16] : NULL)
#define dp_tx_comp_loop_pkt_limit_hit(...) 0
#define dp_tx_comp_enable_eol_data_check(s) 0
#define hif_exec_should_yield(...) 0
static int rnd, most_lost;
/* too many of the four descriptors wait for a lost completion */
#define qdf_trigger_self_recovery(...) (rnd && most_lost > 1 ? resets++ : recoveries++)
static void pause_cb(int a, int b, int c) { }

@FUNCTIONS@

enum { TQM, SIMPLE, FW, MEC, KINDS = MEC + 4 };   /* then REINJECT, INSPECT and a wrong vdev */
static int step, inject_at, injected, mode, kind, resend, twice, busy, failures, controls;
static struct buf bufs[2];
static uint32_t first_cookie;

static struct dp_tx_desc_s *send(int n, int age, int vdev_id, int simple)
{
	struct dp_tx_desc_s *d = dp_tx_desc_alloc(&soc_, 0);

	if (!d)
		return NULL;
	d->nbuf = &bufs[n]; d->pdev = &pdev; d->vdev_id = vdev_id; d->peer_id = 1; d->timestamp = now_ms - age;
	d->flags |= DP_TX_DESC_FLAG_QUEUED_TX | (simple ? DP_TX_DESC_FLAG_SIMPLE : 0);
	pdev.num_tx_outstanding++;
	return d;
}

static void report(int k, uint32_t cookie, int peer, int packet)
{
	comps[comp_tail++ % 16] = (struct comp){ cookie,
		k >= FW ? HAL_TX_COMP_RELEASE_SOURCE_FW : HAL_TX_COMP_RELEASE_SOURCE_TQM,
		(int[]){ 0, 0, HTT_TX_FW2WBM_TX_STATUS_OK, HTT_TX_FW2WBM_TX_STATUS_MEC_NOTIFY,
			 HTT_TX_FW2WBM_TX_STATUS_REINJECT, HTT_TX_FW2WBM_TX_STATUS_INSPECT,
			 HTT_TX_FW2WBM_TX_STATUS_VDEVID_MISMATCH }[k], peer, packet };
}

static void reap(void)
{
	struct dp_intr i = { 0 };

	dp_tx_comp_handler(&i, &soc_, &soc_, 0, 64);
}

static void complete(void)
{
	report(kind, first_cookie, 1, 0);
	if (twice)
		report(kind, first_cookie, 1, 0);
	if (kind == MEC)   /* that one is no completion of the packet */
		report(TQM, first_cookie, 1, 0);
	reap();
	if (resend)
		send(1, 0, 3, 0);
}

static void random_hook(void);
static void hook(void)
{
	if (soc_.tx_desc[0].num_lost > most_lost)
		most_lost = soc_.tx_desc[0].num_lost;
	if (rnd) {
		random_hook();
		return;
	}
	if (busy || injected || soc_.tx_desc[0].flow_pool_lock)
		return;
	if (++step != inject_at)
		return;
	busy = injected = 1;
	if (mode)
		dp_find_missing_tx_comp(&soc_);
	else
		complete();
	busy = 0;
}

static int run_one(void)
{
	struct dp_tx_desc_pool_s *p = &soc_.tx_desc[0];
	struct dp_tx_desc_s *d;
	int i, n, seen = 0, ok, in_use = 0, unused = 0;

	memset(descs, 0, sizeof(descs)); memset(bufs, 0, sizeof(bufs)); memset(p, 0, sizeof(*p));
	p->pool_size = 4; p->desc_pages.cacheable_pages = pages; p->desc_pages.num_element_per_page = 4;
	p->desc_pages.num_pages = 1; p->elem_size = sizeof(descs[0]); p->mem = &mem; comp_head = comp_tail = 0;
	memset(p->stop_th, 0xff, sizeof(p->stop_th)); memset(p->start_th, 0xff, sizeof(p->start_th));
	soc_.pause_cb = pause_cb; soc_.htt_handle = &htt;
	soc_.arch_ops.tx_comp_get_params_from_hal_desc = dp_tx_comp_get_params_from_hal_desc_li;
	soc_.arch_ops.dp_tx_process_htt_completion = dp_tx_process_htt_completion_li;
	pdev.num_tx_outstanding = 0; bugs = recoveries = 0;
	busy = 1;
	for (i = 3; i >= 0; i--) {
		descs[i].id = i; descs[i].vdev_id = DP_INVALID_VDEV_ID; descs[i].pdev = &pdev;
		dp_tx_desc_set_magic(&descs[i], DP_TX_MAGIC_PATTERN_FREE);
		dp_tx_put_desc_flow_pool(p, &descs[i]);
	}
	d = send(0, 100000, 2, kind == SIMPLE);
	first_cookie = d->id;
	d->vdev_id = DP_INVALID_VDEV_ID;   /* the interface is gone: dp_tx_desc_flush() */
	busy = step = injected = 0;
	if (mode)
		complete();
	else
		dp_find_missing_tx_comp(&soc_);
	ok = injected;
	busy = 1;
	if (!injected) {   /* the last point: afterwards */
		if (mode)
			dp_find_missing_tx_comp(&soc_);
		else
			complete();
	}
	for (n = 0, d = p->freelist; d && n < 8; d = d->next, n++)
		seen |= 1 << (d - descs);
	for (i = 0; i < 4; i++) {
		in_use += descs[i].magic == DP_TX_MAGIC_PATTERN_INUSE;
		unused += descs[i].magic == DP_TX_MAGIC_PATTERN_FREE;
	}
	controls++;
	if (bugs || recoveries || p->num_lost || bufs[0].freed != 1 || bufs[1].freed || pdev.num_tx_outstanding != resend ||
	    n != 4 - resend || p->avail_desc != n || __builtin_popcount(seen) != n || in_use != resend || unused != n) {
		failures++;
		if (failures < 12)
			printf("FAIL %s at point %d of the %s, kind %d, new packet %d, twice %d: buffer freed %d times, "
			       "new one %d, on the way %d, free list %d (%d different), recoveries %d, bugs %d\n",
			       mode ? "scan" : "completion", inject_at, mode ? "completion" : "scan", kind, resend, twice,
			       bufs[0].freed, bufs[1].freed, pdev.num_tx_outstanding, n, __builtin_popcount(seen), recoveries, bugs);
	}
	return ok;
}

/*
 * The second part. A packet has its own completion, which the hardware writes once, early or late. The scan gives the
 * packet up before, when its interface is gone and 60 seconds are over, but only the completion releases it.
 */
enum { PACKETS = 64, OLDEST_MS = 900000 };
static struct packet { struct buf buf; struct dp_tx_desc_s *d, was; uint32_t cookie; int kind, sent_ms, gone, reported; }
	pk[PACKETS];
static int packets, depth, scanning, wrong, stale, recreated;
static unsigned long long seed;

static int rnd_below(int n)
{
	seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
	return (int)((seed >> 33) % n);
}

static int lost(struct packet *p)
{
	return !p->buf.freed && p->d->magic == DP_TX_MAGIC_PATTERN_LOST;
}

/* a completion frees the buffer of its own packet, the scan none */
static void freed(struct buf *b)
{
	struct packet *p = (struct packet *)b;

	if (!rnd)
		return;
	if (b->freed != 1 || scanning || !p->reported)
		wrong++;
}

static void pool_free(void)
{
	struct dp_tx_desc_pool_s *p = &soc_.tx_desc[0];

	p->desc_pages.cacheable_pages = NULL; p->mem = NULL; p->freelist = NULL; p->pool_size = p->avail_desc = 0;
	p->status = FLOW_POOL_INACTIVE;
}

static void pool_create(void)
{
	struct dp_tx_desc_pool_s *p = &soc_.tx_desc[0];
	int i;

	memset(descs, 0, sizeof(descs));
	for (i = 0; i < 4; i++) {
		descs[i].next = i < 3 ? &descs[i + 1] : NULL; descs[i].vdev_id = DP_INVALID_VDEV_ID; descs[i].pdev = &pdev;
	}
	p->freelist = descs; p->pool_size = p->avail_desc = 4; p->elem_size = sizeof(descs[0]);
	p->desc_pages.cacheable_pages = pages; p->desc_pages.num_element_per_page = 4; p->desc_pages.num_pages = 1;
	memset(p->stop_th, 0xff, sizeof(p->stop_th)); memset(p->start_th, 0xff, sizeof(p->start_th));
	p->mem = &mem;
	dp_tx_desc_pool_init_li(&soc_, 4, 0);
	p->status = FLOW_POOL_ACTIVE_UNPAUSED;
}

static struct packet *packet(int k)
{
	struct packet *p;
	struct dp_tx_desc_s *d;
	int i;

	/* other packets can come inside the allocation */
	if (packets >= PACKETS - 4 || !(d = dp_tx_desc_alloc(&soc_, 0)))
		return NULL;
	p = &pk[packets++];
	d->nbuf = &p->buf; d->vdev_id = 2; d->peer_id = 500; d->tx_status = 99; d->comp = 0; d->timestamp = now_ms;
	d->buffer_src = 7; d->flags |= DP_TX_DESC_FLAG_QUEUED_TX | (k == SIMPLE ? DP_TX_DESC_FLAG_SIMPLE : 0);
	pdev.num_tx_outstanding++;
	for (i = 0; i < packets - 1; i++)
		if (!pk[i].buf.freed && pk[i].d == d)   /* two packets with one descriptor */
			wrong++;
	*p = (struct packet){ .d = d, .was = *d, .cookie = d->id, .kind = k, .sent_ms = now_ms };
	return p;
}

static void hardware(struct packet *p)
{
	if (p->reported || comp_tail - comp_head >= 14)
		return;
	p->reported = 1;
	stale += lost(p);
	report(p->kind, p->cookie, 100 + (int)(p - pk), (int)(p - pk));
}

static void interface_gone(void)
{
	struct dp_tx_desc_pool_s *pool = &soc_.tx_desc[0];
	int i;

	for (i = 0; i < 4; i++)
		if (descs[i].flags & DP_TX_DESC_FLAG_ALLOCATED)
			descs[i].vdev_id = DP_INVALID_VDEV_ID;
	for (i = 0; i < packets; i++)
		pk[i].gone = 1;
	if (pool->status == FLOW_POOL_ACTIVE_UNPAUSED && pool->avail_desc < 4)
		pool->status = FLOW_POOL_INVALID;
}

static void interface_back(void)
{
	struct dp_tx_desc_pool_s *pool = &soc_.tx_desc[0];

	if (pool->status == FLOW_POOL_INACTIVE) {
		pool_create();
		recreated++;
	} else {
		pool->status = FLOW_POOL_ACTIVE_UNPAUSED;
	}
}

static void scan(void)
{
	int was = scanning;

	scanning = 1; most_lost = soc_.tx_desc[0].num_lost;
	dp_find_missing_tx_comp(&soc_);
	scanning = was;
}

static void interrupt(void)
{
	int was = scanning;

	scanning = 0;
	reap();
	scanning = was;
}

static void any_hardware(void)
{
	if (packets)
		hardware(&pk[rnd_below(packets)]);
}

/* The other CPU, at any point where no lock is held. One runs at a time: a scan and a completion are never in themselves */
static int in_scan, in_reap;
static void event(void)
{
	static const int kinds[] = { TQM, SIMPLE, FW, MEC + 1, MEC + 2, MEC + 3 };
	int i;

	switch (rnd_below(depth ? 9 : 10)) {
	case 0: case 1: case 2:
		packet(kinds[rnd_below(6)]);
		break;
	case 3:
		any_hardware();
		break;
	case 4:
		interface_gone();
		break;
	case 5:
		interface_back();
		break;
	case 6:
		if (!in_scan) {
			in_scan = 1; scan(); in_scan = 0;
		}
		break;
	case 7: case 8:
		if (!in_reap) {
			if (!rnd_below(4) && comp_tail - comp_head < 14)
				report(MEC, rnd_below(4), 600, -1);
			in_reap = 1; interrupt(); in_reap = 0;
		}
		break;
	case 9:   /* what is older than this has been returned, or the pool runs dry */
		for (i = 0; i < packets; i++)
			if (now_ms - pk[i].sent_ms > OLDEST_MS)
				hardware(&pk[i]);
		interrupt();
		now_ms += 61000;
	}
}

static void random_hook(void)
{
	if (soc_.tx_desc[0].flow_pool_lock || depth == 2 || rnd_below(rnd))
		return;
	depth++;
	event();
	depth--;
}

/* a packet on its way has its descriptor for itself */
static void check_packets(void)
{
	int i;

	for (i = 0; i < packets; i++) {
		struct packet *p = &pk[i];
		struct dp_tx_desc_s *d = p->d, *w = &p->was;

		if (p->reported)
			continue;
		if (p->buf.freed || (d->magic != w->magic &&
		    (!lost(p) || !p->gone || now_ms - p->sent_ms < DP_TX_COMP_MAX_LATENCY_MS)) || d->nbuf != w->nbuf || d->id != w->id || d->flags != w->flags ||
		    d->peer_id != w->peer_id || d->buffer_src != w->buffer_src || d->tx_status != w->tx_status ||
		    d->comp != w->comp || d->timestamp != w->timestamp)
			wrong++;
	}
}

static void start(int hooks)
{
	memset(pk, 0, sizeof(pk)); memset(&soc_.tx_desc[0], 0, sizeof(soc_.tx_desc[0]));
	packets = depth = scanning = wrong = bugs = recoveries = in_scan = in_reap = 0;
	comp_head = comp_tail = 0; pdev.num_tx_outstanding = 0; now_ms = 1000000; rnd = hooks;
	pool_create();
}

/* the hardware returns everything, then all is as in the beginning */
static int finish(void)
{
	struct dp_tx_desc_pool_s *p = &soc_.tx_desc[0];
	struct dp_tx_desc_s *d;
	int i, n = 0;

	check_packets();
	rnd = 1 << 30;
	for (i = 0; i < packets; i++) {
		hardware(&pk[i]);
		interrupt();
	}
	for (i = 0; i < packets; i++)
		wrong += pk[i].buf.freed != 1;
	if (p->status == FLOW_POOL_INACTIVE)
		pool_create();
	for (d = p->freelist; d && n < 8; d = d->next)
		n++;
	wrong += n != 4 || p->avail_desc != 4 || p->num_lost || pdev.num_tx_outstanding;
	rnd = 0;
	return wrong || bugs || recoveries;
}

/* the scan gives up, new packets come and go, then the old completion arrives */
static int late(int k, int new, int times)
{
	struct packet *old, *p = NULL;
	int i;

	start(1 << 30);
	old = packet(k);
	for (i = 0; i < times; i++) {
		if (p) {
			hardware(p);
			interrupt();
		}
		interface_gone();
		now_ms += 61000;
		scan();
		wrong += !lost(old);
		interface_back();
		p = packet(new & 2 ? SIMPLE : TQM);
		if (!p)
			return ++wrong;
		wrong += p->d == old->d;
	}
	hardware(old);
	interrupt();
	check_packets();
	wrong += old->buf.freed != 1 || p->buf.freed;
	return finish();
}

static int second(int schedules)
{
	int i, n, new, bad = 0, first = -1, orders = 0;

	for (kind = 0; kind < KINDS; kind++)
		for (new = 0; new < 4; new += 2)
			for (n = 1; n < 50 && kind != MEC; n++, orders++)
				if (late(kind, new, n) && !bad++)
					printf("FAIL kind %d: the late completion after %d scans\n", kind, n);
	printf("LATE orders=%d failures=%d\n", orders, bad);
	failures += bad;
	stale = recreated = resets = 0;
	for (bad = i = 0; i < schedules; i++) {
		seed = 1000003ULL * i + 7;
		start(4 + i % 24);
		for (n = 0; n < 60; n++) {
			event();
			check_packets();
		}
		if (finish() && !bad++)
			first = i;
	}
	printf("RANDOM schedules=%d late completions=%d pools made again=%d recoveries=%d failures=%d first=%d\n",
	       schedules, stale, recreated, resets, bad, first);
	if (!stale || !recreated || !resets)
		failures++;
	failures += bad;
	return bad;
}

int main(void)
{
	int points = 0;

	for (mode = 0; mode < 2; mode++)
		for (kind = 0; kind < KINDS; kind++)
			for (resend = 0; resend < 2; resend++)
				for (twice = 0; twice < 2; twice++)
					for (inject_at = 1; run_one(); inject_at++)
						points++;
	second(20000);
	printf("SUMMARY points=%d controls=%d failures=%d\n", points, controls, failures);
	return failures != 0;
}
'''


def run(text, planted=False):
    with tempfile.TemporaryDirectory() as t:
        code = HARNESS.replace("@FUNCTIONS@", text).replace("@MAGIC@", MAGIC).replace("@FLAGS@", FLAGS)
        code = code.replace("@PARAMS@", PARAMS).replace("@ARG1@", ", struct dp_tx_comp_params *" if PARAMS else "")
        code = code.replace("@ARG2@", ", const struct dp_tx_comp_params *" if PARAMS else "")
        (Path(t) / "t.c").write_text(code)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-w", t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=300)
    # a planted mistake may also end in the sanitizer
    assert planted or p.returncode in (0, 1) and "SUMMARY points=" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a TX descriptor is released twice or never")

mistakes = {
    "the scan releases a lost packet": (
        '\t\t\t\t\t\tdp_err_rl("Gave up tx_desc %u",', "\t\t\t\t\t\tdp_tx_desc_claim_release(tx_desc);\n"
        '\t\t\t\t\t\tdp_tx_comp_free_buf(soc, tx_desc);\n\t\t\t\t\t\tdp_tx_desc_release(tx_desc, i);\n\t\t\t\t\t\tdp_err_rl("Gave up tx_desc %u",'),
    "the scan gives up every packet": ("tx_desc->vdev_id == DP_INVALID_VDEV_ID) {\n\t\t\t\t\tlost", "true) {\n\t\t\t\t\tlost"),
    "a late completion is dropped": ("magic == DP_TX_MAGIC_PATTERN_LOST &&\n\t\tdp_tx_desc_claim_lost(tx_desc)", "false"),
    "a late completion is not counted": ("\t\tdp_tx_outstanding_inc(tx_desc->pdev);\n", ""),
    "a late completion does not take the lock": (
        "\tqdf_spin_lock_bh(&pool->flow_pool_lock);\n\tif (tx_desc->magic == DP_TX_MAGIC_PATTERN_LOST) {", "\t{",
        "\t\tclaimed = true;\n\t}\n\tqdf_spin_unlock_bh(&pool->flow_pool_lock);\n", "\t\tclaimed = true;\n\t}\n",
        "return magic == DP_TX_MAGIC_PATTERN_LOST &&\n", "return\n"),
    "too many lost packets do not matter": ("\t\t\t\t\t\trecover = true;\n", "\t\t\t\t\t\t;\n"),
    "the completion does not claim": (
        "\t\t\tif (qdf_unlikely(!dp_tx_comp_claim(tx_desc, &params,\n\t\t\t\t\t\t\t   buffer_src))) {", "\t\t\tif (0) {"),
    "the completion of the firmware does not claim": (
        "\n\tif (qdf_unlikely(!dp_tx_comp_claim(tx_desc, params,\n\t\t\t\t\t   HAL_TX_COMP_RELEASE_SOURCE_FW))) {",
        "\n\tif (0) {"),
    "the scan gives up without the pool lock": (
        "\t\t\t\tqdf_spin_lock_bh(&tx_desc_pool->flow_pool_lock);\n", "", "\t\t\t\tqdf_spin_unlock_bh(\n"
        "\t\t\t\t\t\t&tx_desc_pool->flow_pool_lock);\n", ""),
    "a claimed descriptor is corruption": ("\t    magic != DP_TX_MAGIC_PATTERN_RELEASING &&\n\t    magic", "\t    magic"),
    "the peer is written before the claim": (
        "\tparams->hal_desc = tx_comp_hal_desc;\n",
        "\tparams->hal_desc = tx_comp_hal_desc;\n\t(*r_tx_desc)->peer_id = hal_tx_comp_get_peer_id(tx_comp_hal_desc);\n"),
    "the source is written before the claim": (
        "\t\tif (qdf_unlikely(buffer_src ==\n\t\t\t\t\tHAL_TX_COMP_RELEASE_SOURCE_FW)) {\n",
        "\t\ttx_desc->buffer_src = buffer_src;\n"
        "\t\tif (qdf_unlikely(buffer_src ==\n\t\t\t\t\tHAL_TX_COMP_RELEASE_SOURCE_FW)) {\n"),
    "the data of the firmware are written before the claim": (
        "\t\t\tsoc->arch_ops.dp_tx_process_htt_completion(\n", "\t\t\thal_tx_comp_desc_sync(tx_comp_hal_desc, &tx_desc->comp, 1);\n"
        "\t\t\tsoc->arch_ops.dp_tx_process_htt_completion(\n"),
    "the descriptor stays claimed": ("tx_desc->flags = 0;\n\tdp_tx_desc_set_magic(tx_desc, DP_TX_MAGIC_PATTERN_FREE);",
                                     "tx_desc->flags = 0;"),
}
for name, change in mistakes.items():
    text = functions
    for old, new in zip(change[::2], change[1::2]):
        assert text.count(old) == 1, name
        text = text.replace(old, new)
    rc, out = run(text, True)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
