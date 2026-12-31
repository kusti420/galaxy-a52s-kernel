#!/usr/bin/env python3
"""A TX descriptor, its page and its packet buffer stay while the hardware or a reader on another CPU can use them.

Runs the real functions, from the callers down: the completion handler, bus suspend with the scan for overdue
descriptors, the deletion and the creation of an interface's pool, the detach of the vdev and the teardown after the
target was stopped. The pages of the descriptors and the packet buffers are heap memory which is really freed
(AddressSanitizer), RCU callbacks run as soon as no reader is left. The model of the hardware reads the buffer of each
packet until it reports its completion, early, late or never.
  pages     every operation at every point of every other one
  identity  a completion which comes after any number of other overdue packets
  suspend   lost completions do not block suspend, too many of them end in the recovery
  random    everything inside everything
  prealloc  preallocated pages are cleared before their next user gets them
Then the same with planted mistakes, each of them has to be found.
Usage: test-tx-desc-lifetime.py SRC [report]   (SRC = output of bsp612/round/wlan/source.sh; report = only the results)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(sys.argv[1])
DP = SRC / "qca-wifi-host-cmn/dp/wifi3.0"
MODES = ("pages", "identity", "suspend", "random")


def fn(path, name, optional=False, base=DP):
    text = (base / path).read_text(errors="replace")
    # the first one: with flow control V2, AC based flow control and descriptor tracking, as the driver is built
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


def struct(path, name, optional=False, base=DP):
    found = re.findall(r"^" + name + r" \{\n.*?^\};\n", (base / path).read_text(errors="replace"), re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


H, C, F, X = "dp_tx_desc.h", "dp_tx_desc.c", "dp_tx_flow_control.c", "dp_tx.c"
functions = "\n".join(
    [fn(H, n, True) for n in ("dp_tx_desc_id_gen", "dp_tx_desc_magic_inuse")] + [fn(H, "dp_tx_desc_set_magic")]
    + [fn(X, "dp_tx_outstanding_inc"), fn(X, "dp_tx_outstanding_dec")]
    + [fn(X, n, True) for n in ("dp_tx_desc_give_up", "dp_tx_desc_claim_lost")]
    + [fn(H, n, True) for n in ("dp_tx_desc_in_use", "dp_tx_desc_claim_release", "dp_tx_desc_retire_cookie", "dp_tx_comp_claim")]
    + [fn(H, n) for n in ("dp_tx_flow_pool_member_clean", "dp_tx_desc_find")]
    + [fn("dp_main.c", n) for n in ("dp_desc_multi_pages_mem_alloc", "dp_desc_multi_pages_mem_free")]
    + [fn("li/dp_li_tx.c", n) for n in ("dp_tx_desc_pool_init_li", "dp_tx_desc_pool_deinit_li")]
    + [fn(C, n) for n in ("dp_tx_desc_pool_counter_initialize", "dp_tx_desc_pool_alloc")]
    + [fn(C, "dp_tx_desc_mem_free", True)]
    + [fn(C, n) for n in ("dp_tx_desc_pool_free", "dp_tx_desc_pool_init", "dp_tx_desc_pool_deinit")]
    + [fn(H, n) for n in ("dp_tx_get_desc_flow_pool", "dp_tx_put_desc_flow_pool", "dp_tx_is_threshold_reached",
                          "dp_tx_adjust_flow_pool_state", "dp_tx_desc_alloc", "dp_tx_desc_free")]
    + [fn(X, n) for n in ("dp_tx_desc_release", "dp_tx_comp_free_buf", "dp_tx_comp_process_desc_list",
                          "dp_tx_desc_check_corruption")]
    + [fn("li/dp_li_tx.c", n) for n in ("dp_tx_comp_get_params_from_hal_desc_li", "dp_tx_process_htt_completion_li")]
    + [fn(X, n) for n in ("dp_tx_comp_handler", "dp_is_tx_desc_flush_match", "dp_tx_desc_flush", "dp_tx_vdev_detach")]
    + [fn(F, n) for n in ("dp_tx_initialize_threshold", "dp_tx_flow_pool_reattach", "dp_tx_flow_ctrl_reset_subqueues",
                          "dp_tx_create_flow_pool", "dp_tx_delete_flow_pool", "dp_tx_flow_pool_vdev_map",
                          "dp_tx_flow_pool_vdev_unmap", "dp_tx_flow_pool_map_handler", "dp_tx_flow_pool_unmap_handler",
                          "dp_tx_desc_pool_dealloc", "dp_tx_flow_control_deinit", "dp_tx_flow_pool_map",
                          "dp_tx_flow_pool_unmap")]
    + [fn("dp_main.c", n) for n in ("dp_tx_comp_delay_check", "dp_find_missing_tx_comp", "dp_get_tx_pending",
                                    "dp_bus_suspend", "dp_pdev_deinit")])

defines = lambda path, name: "\n".join(re.findall(r"^#define " + name + r".*$", (DP / path).read_text(errors="replace"), re.M))
TYPES = "\n".join([
    defines("dp_types.h", r"DP_TX_MAGIC_PATTERN_\w+\s"), defines(H, r"DP_TX_DESC_ID_\w+\s"), defines(H, r"DP_TX_DESC_MAX_LOST\("),
    defines("dp_tx.h", r"DP_TX_DESC_FLAG_\w+\s"), defines("dp_types.h", r"FL_TH_\w+"),
    struct("qdf/inc/qdf_mem.h", "struct qdf_mem_multi_page_t", base=SRC / "qca-wifi-host-cmn"),
    struct("dp_types.h", "enum dp_fl_ctrl_threshold"), struct("dp_types.h", "enum flow_pool_status"),
    struct("dp_types.h", "struct dp_tx_comp_params"), struct("dp_types.h", "struct dp_tx_desc_s"),
    struct("dp_types.h", "struct dp_tx_desc_mem", True), struct("dp_types.h", "struct dp_tx_desc_pool_s")])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#define DP_TX_TRACKING
#define QCA_LL_TX_FLOW_CONTROL_V2
#define QCA_AC_BASED_FLOW_CONTROL
#define DP_MEM_PRE_ALLOC
#define __rcu
typedef size_t qdf_size_t;
struct rcu_head { struct rcu_head *next; void (*func)(struct rcu_head *); };
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
struct packet;
typedef struct buf { int mapped; struct packet *packet; } *qdf_nbuf_t;
typedef uint64_t qdf_time_t, qdf_dma_addr_t;
typedef unsigned long qdf_dma_context_t;
typedef void *hal_ring_handle_t, *qdf_device_t;
typedef int qdf_spinlock_t;
struct qdf_mem_dma_page_t { int x; };
struct hal_tx_desc_comp_s { int x; };
enum htt_flow_type { FLOW_TYPE_VDEV };
struct dp_soc; struct dp_pdev; struct cdp_soc_t; struct cdp_pdev;
struct dp_tx_ext_desc_elem_s { void *vaddr, *tso_desc, *tso_num_desc, *me_buffer; };
@TYPES@
typedef enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAULT, QDF_STATUS_E_INVAL, QDF_STATUS_E_RESOURCES,
	QDF_STATUS_E_TIMEOUT } QDF_STATUS;
enum dp_desc_type { DP_TX_DESC_TYPE };
struct dp_intr { int dp_intr_id; };
struct dp_vdev { struct dp_pdev *pdev; struct dp_tx_desc_pool_s *pool; uint8_t vdev_id; int up; };
struct dp_peer { int stats; };
struct hal_tx_completion_status { int peer_id, tid, release_src, ppdu_id, ack_frame_rssi, tsf, first_msdu, last_msdu, status; };
struct cdp_tid_tx_stats { int htt_status_cnt[16]; };
struct dp_pdev { struct dp_soc *soc; int num_tx_outstanding, is_pdev_down, pdev_id, delay_stats_flag, pdev_deinit;
	int fw_peer_stats_event, tx_mutex, vdev_list_lock; void *invalid_peer; qdf_nbuf_t sojourn_buf, invalid_peer_head_msdu,
	invalid_peer_tail_msdu; struct { struct { struct cdp_tid_tx_stats tid_tx_stats[1][9]; } tid_stats; } stats; };
struct dp_srng { int x; };
#define MAX_TXDESC_POOLS 3
struct ol_ops { void (*dp_get_multi_pages)(int, size_t, int, void *, bool); void (*dp_put_multi_pages)(int, void *); };
struct dp_soc { struct { struct ol_ops *ol_ops; } cdp_soc; struct dp_tx_desc_pool_s tx_desc[MAX_TXDESC_POOLS];
	struct { int pkt_drop_no_pool, pool_map_count, pool_unmap_count; } pool_stats; void *hal_soc, *htt_handle, *osdev,
	*hif_handle, *wlan_cfg_ctx; struct dp_srng tx_comp_ring[1]; int num_tx_exception, num_tx_outstanding, flow_pool_array_lock,
	intr_mode, int_timer; void (*pause_cb)(int, int, int);
	struct { void (*tx_comp_get_params_from_hal_desc)(struct dp_soc *, void *, struct dp_tx_desc_s **, struct dp_tx_comp_params *);
		 void (*dp_tx_process_htt_completion)(struct dp_soc *, struct dp_tx_desc_s *, const struct dp_tx_comp_params *,
						      uint8_t *, uint8_t);
		 QDF_STATUS (*dp_tx_desc_pool_init)(struct dp_soc *, uint16_t, uint8_t);
		 void (*dp_tx_desc_pool_deinit)(struct dp_soc *, struct dp_tx_desc_pool_s *, uint8_t); } arch_ops; };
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
enum { DP_MOD_ID_TX_COMP, DP_MOD_ID_HTT_COMP, DP_MOD_ID_MISC, DP_MOD_ID_CDP, QDF_MODULE_ID_DP, QDF_TRACE_LEVEL_ERROR,
	QDF_TRACE_LEVEL_DEBUG, WBM_INT_ERROR_ALL, HAL_TX_COMP_RELEASE_REASON_FW, dp_tx_frm_tso = 5, QDF_DMA_TO_DEVICE,
	HTT_INVALID_PEER, HTT_INVALID_TID, CDP_MAX_DATA_TIDS = 9, CDP_MAX_TX_HTT_STATUS = 16, DP_TX_NAPI_BUDGET_DIV_MASK = 0,
	HAL_TX_COMP_HTT_STATUS_LEN = 16, QDF_TX_DESC_LEAK, DP_INTR_POLL, ENOMEM = 12, ENOENT = 2, EAGAIN = 11 };
#define fallthrough __attribute__((__fallthrough__))
#define DP_INVALID_VDEV_ID 0xff
#define DP_INVALID_PEER 0xffff
#define DP_TX_COMP_MAX_LATENCY_MS 60000
#define SUSPEND_DRAIN_WAIT 100

static void hook(void);
static void log_line(const char *text);
static int wrong, recoveries, soc_dead, orphaned;
static unsigned long now_ms;
static void bad(const char *what)
{
	if (!wrong++)
		printf("  first wrong: %s\n", what);
}

/* every condition is a point where the other CPUs can come in */
#define qdf_likely(x) ({ hook(); bool r_ = (x); hook(); r_; })
#define qdf_unlikely(x) qdf_likely(x)
#define READ_ONCE(x) ({ hook(); __typeof__(x) v_ = (x); hook(); v_; })
#define qdf_assert(x) ((void)0)
#define qdf_assert_always(x) do { if (!(x)) bad("assert " #x); } while (0)
#define QDF_ASSERT(x) qdf_assert_always(x)
#define QDF_BUG(x) qdf_assert_always(x)
#define FIRST(a, ...) a
#define dp_err_rl(...) log_line(FIRST(__VA_ARGS__))
#define dp_err dp_err_rl
#define dp_warn dp_err_rl
#define dp_info dp_err_rl
#define dp_debug(...) ((void)0)
#define dp_tx_comp_info_rl dp_err_rl
#define dp_tx_comp_alert dp_err_rl
#define dp_tx_comp_err dp_err_rl
#define dp_tx_debug(...) hook()
#define QDF_TRACE(...) hook()
#define DP_STATS_INC(...) hook()
#define DP_STATS_INCC(...) ((void)0)
#define DP_STATS_INC_PKT(...) ((void)0)
#define DP_HIST_INIT() ((void)0)
#define DP_TX_HIST_STATS_PER_PDEV() ((void)0)
#define DP_HIST_PACKET_COUNT_INC(x) ((void)(x), hook())
#define IS_TX_DESC_POOL_STATUS_INACTIVE(p) ((p)->status == FLOW_POOL_INACTIVE)
#define TX_DESC_POOL_MEMBER_CLEAN(p) dp_tx_flow_pool_member_clean(p)
#define TX_DESC_LOCK_CREATE(l) ((void)0)
#define TX_DESC_LOCK_DESTROY(l) ((void)0)
#define DP_TX_DESC_SIZE(a) qdf_get_pwr2(a)
static uint32_t qdf_get_pwr2(uint32_t v) { uint32_t n = 1; while (n < v) n *= 2; return n; }
#define cmpxchg(p, o, n) ({ hook(); __typeof__(*(p)) c_ = __sync_val_compare_and_swap(p, o, n); hook(); c_; })
#define qdf_atomic_inc(p) (++*(p))
#define qdf_atomic_dec(p) (--*(p))
#define qdf_atomic_read(p) (*(p))
#define dp_update_tx_desc_stats(p) ((void)0)
#define dp_tx_desc_rtpm_get(s) ((void)0)
#define dp_tx_desc_rtpm_put(s) ((void)0)
static int locked;
static void qdf_spin_lock_bh(qdf_spinlock_t *l) { hook(); if (*l) bad("lock taken twice"); *l = 1; locked++; }
static void qdf_spin_unlock_bh(qdf_spinlock_t *l) { *l = 0; locked--; hook(); }
#define qdf_spinlock_destroy(l) ((void)0)

/* RCU: a callback runs at the first moment without a reader */
static int readers, in_callback, callbacks;
static struct rcu_head *rcu_list;
static void rcu_run(void)
{
	while (!readers && !in_callback && rcu_list) {
		struct rcu_head *h = rcu_list;

		rcu_list = h->next; in_callback = 1; callbacks++;
		h->func(h);
		in_callback = 0;
	}
}
static void rcu_read_lock(void) { readers++; }
static void rcu_read_unlock(void) { readers--; hook(); }
static void call_rcu_hurry(struct rcu_head *h, void (*f)(struct rcu_head *)) { h->func = f; h->next = rcu_list; rcu_list = h; }
static void rcu_barrier(void) { if (readers) bad("rcu_barrier in a reader"); rcu_run(); }
#define rcu_dereference_raw(p) (p)
#define rcu_assign_pointer(p, v) ((p) = (v))
#define RCU_INIT_POINTER(p, v) ((p) = (v))

/* the pages, really freed */
static int live_pages;
#define PER_PAGE 4
static void qdf_mem_multi_pages_alloc(void *dev, struct qdf_mem_multi_page_t *p, size_t size, uint16_t num, unsigned long c, bool ca)
{
	int i;

	memset(p, 0, sizeof(*p));
	p->num_element_per_page = PER_PAGE; p->num_pages = (num + PER_PAGE - 1) / PER_PAGE;
	p->cacheable_pages = calloc(p->num_pages, sizeof(void *));
	for (i = 0; i < p->num_pages; i++, live_pages++)
		p->cacheable_pages[i] = calloc(PER_PAGE, size);
}
static void qdf_mem_multi_pages_free(void *dev, struct qdf_mem_multi_page_t *p, unsigned long c, bool ca)
{
	int i;

	if (soc_dead)
		bad("pages returned after the soc was freed");
	for (i = 0; i < p->num_pages; i++, live_pages--)
		free(p->cacheable_pages[i]);
	free(p->cacheable_pages);
	memset(p, 0, sizeof(*p));
}
static int qdf_mem_multi_page_link(void *dev, struct qdf_mem_multi_page_t *p, uint32_t size, uint32_t num, bool ca)
{
	uint32_t i;

	for (i = 0; i < num; i++)
		*(void **)((char *)p->cacheable_pages[i / PER_PAGE] + size * (i % PER_PAGE)) = i + 1 == num ? NULL :
			(char *)p->cacheable_pages[(i + 1) / PER_PAGE] + size * ((i + 1) % PER_PAGE);
	return 0;
}
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free free
#define qdf_mem_zero(p, n) memset(p, 0, n)

static void buffer_freed(qdf_nbuf_t b);
static void qdf_nbuf_free(qdf_nbuf_t b) { hook(); buffer_freed(b); free(b); hook(); }
static void qdf_nbuf_orphan(qdf_nbuf_t b) { b->mapped += 0; orphaned++; }
static void unmap(qdf_nbuf_t b) { hook(); if (!b->mapped) bad("buffer unmapped twice"); b->mapped = 0; hook(); }
#define dp_tx_unmap(s, d) unmap((d)->nbuf)
#define qdf_nbuf_unmap_nbytes_single_paddr(o, b, ...) unmap(b)
#define qdf_nbuf_next(b) NULL
#define qdf_get_system_timestamp() now_ms
#define qdf_system_ticks() now_ms
#define qdf_system_ticks_to_msecs(x) (x)
#define qdf_ktime_to_ms(x) 0
#define qdf_ktime_real_get() 0
#define dp_tx_pkt_tracepoints_enabled() false
#define dp_tx_stall_add(s, d, ...) (hook(), (void)*(volatile uint64_t *)&(d)->timestamp, hook())
#define dp_tx_stall_report(...) ((void)0)
#define dp_tx_stall_end(...) ((void)0)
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
#define hal_dump_comp_desc(...) ((void)0)
#define hal_get_wbm_internal_error(...) 0
#define hal_tx_comp_get_buffer_type(...) 0
#define dp_handle_wbm_internal_error(...) ((void)0)
#define dp_tx_comp_process_tx_status(...) hook()
#define dp_tx_comp_process_desc(s, d, t, p) dp_tx_comp_free_buf(s, d)
#define dp_tx_update_peer_basic_stats(...) ((void)0)
#define dp_peer_get_ref_by_id(...) NULL
#define dp_peer_unref_delete(...) ((void)0)
#define dp_vdev_unref_delete(...) hook()
#define dp_is_vdev_tx_delay_stats_enabled(v) 0
#define dp_tx_compute_delay(...) ((void)0)
#define htt_wbm_event_record(...) ((void)0)
#define dp_tx_process_mec_notify_li(...) hook()
/* both end with the release, as the real ones */
#define dp_tx_reinject_handler(s, v, d, x) (dp_tx_comp_free_buf(s, d), dp_tx_desc_release(d, (d)->pool_id))
#define dp_tx_inspect_handler dp_tx_reinject_handler
#define hal_srng_get_num_entries(...) 4
#define dp_tx_comp_get_loop_pkt_limit(s) 64
#define dp_srng_test_and_update_nf_params(...) 0
#define dp_srng_access_start(...) 0
#define dp_srng_access_end(...) hook()
#define hal_srng_dst_num_valid(...) (comp_tail - comp_head)
#define hal_srng_dst_num_valid_locked(...) 0
#define hal_srng_dst_peek_sync_locked(...) NULL
#define dp_srng_dst_inv_cached_descs(...) ((void)0)
#define dp_tx_comp_loop_pkt_limit_hit(...) 0
#define dp_tx_comp_enable_eol_data_check(s) 0
#define hif_exec_should_yield(...) 0
#define qdf_trigger_self_recovery(...) (recoveries++)
#define qdf_sleep(ms) (now_ms += (ms), hook())
#define qdf_timer_stop(...) ((void)0)
#define dp_monitor_pktlog_reap_pending_frames(...) ((void)0)
#define dp_suspend_fse_cache_flush(...) ((void)0)
#define qdf_event_destroy(...) ((void)0)
#define dp_tx_me_exit(...) ((void)0)
#define dp_rx_fst_detach(...) ((void)0)
#define dp_rx_pdev_buffers_free(...) ((void)0)
#define dp_rx_pdev_desc_pool_deinit(...) ((void)0)
#define dp_pdev_bkp_stats_detach(...) ((void)0)
#define dp_pdev_flush_pending_vdevs(...) ((void)0)
#define dp_monitor_pdev_deinit(...) ((void)0)
#define dp_pdev_srng_deinit(...) ((void)0)
#define dp_ipa_uc_detach(...) ((void)0)
#define dp_deinit_ipa_rx_refill_buf_ring(...) ((void)0)
#define dp_rxdma_ring_cleanup(...) ((void)0)
#define dp_wdi_event_detach(...) ((void)0)
enum { POOL = 16 };
#define wlan_cfg_get_num_tx_desc(c) POOL
#define wlan_cfg_get_tx_flow_stop_queue_th(c) 15
#define wlan_cfg_get_tx_flow_start_queue_offset(c) 10
#define cdp_soc_t_to_dp_soc(s) ((struct dp_soc *)(s))

static struct dp_soc soc_;
static struct dp_pdev pdev;
static struct dp_vdev vdevs[MAX_TXDESC_POOLS];
static struct htt_soc htt;
static struct ol_ops ops;
static struct dp_pdev *dp_get_pdev_from_soc_pdev_id_wifi3(struct dp_soc *s, int id) { return &pdev; }
static struct dp_vdev *dp_vdev_get_ref_by_id(struct dp_soc *s, int id, int mod)
{
	hook();
	return id < MAX_TXDESC_POOLS && vdevs[id].up ? &vdevs[id] : NULL;
}
/* the completion ring, so long that an entry in use is not written again */
enum { RING = 1 << 16 };
static struct comp { uint32_t cookie; int source, status; } comps[RING];
static unsigned int comp_head, comp_tail;
static int htt_status_now;
#define dp_srng_dst_get_next(...) (comp_head != comp_tail ? (void *)&comps[comp_head++ % RING] : NULL)
#define hal_tx_comp_get_tx_status(h) 1
#define hal_tx_comp_get_htt_desc(h, x) memset(x, ((struct comp *)(h))->status, HAL_TX_COMP_HTT_STATUS_LEN)
#define HTT_TX_WBM_COMPLETION_V2_TX_STATUS_GET(x) ((x) & 0xff)
#define HTT_TX_WBM_COMPLETION_V2_VALID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_SW_PEER_ID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_TID_NUM_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_SCH_CMD_ID_GET(x) 0
#define HTT_TX_WBM_COMPLETION_V2_ACK_FRAME_RSSI_GET(x) 0
#define hal_tx_comp_desc_sync(h, c, read_status) ((c)->x = 1, hook())
#define hal_tx_comp_get_desc_id(h) (((struct comp *)(h))->cookie)
#define hal_tx_comp_get_peer_id(h) 7
#define hal_tx_comp_get_buffer_source(s, h) (((struct comp *)(h))->source)
static void pause_cb(int a, int b, int c) { }

@FUNCTIONS@

static void log_line(const char *text)
{
	if (strstr(text, "corrupted"))
		bad("a good descriptor is called corrupted");
	hook();
}

/* the packets: the hardware reads the buffer until it reports the completion */
enum { TQM, SIMPLE, FW, REINJECT, MISMATCH, KINDS, MEC, PACKETS = 600 };
static struct packet { qdf_nbuf_t nbuf; struct dp_tx_desc_s *d; uint32_t cookie; int kind, vdev, reported, freed; } pk[PACKETS];
static int packets, sending, resetting, depth, rnd, reaping, suspending, changing, checks, buffers;
static struct { int packets, late, mec, freed_pools, made, resets, given_up; } seen;

static int is_lost(struct packet *p)
{
#ifdef DP_TX_MAGIC_PATTERN_LOST
	return !p->freed && p->d->magic == DP_TX_MAGIC_PATTERN_LOST;
#else
	return 0;
#endif
}

static void buffer_freed(qdf_nbuf_t b)
{
	struct packet *p = b->packet;

	if (b->mapped)
		bad("buffer freed while it is mapped");
	if (!p->reported && !resetting)
		bad("buffer freed while the hardware has it");
	if (p->freed++)
		bad("buffer freed twice");
	buffers--;
}

static struct packet *send(int v, int kind)
{
	struct dp_tx_desc_s *d;
	struct packet *p;

	if (packets >= PACKETS - 8 || !vdevs[v].up || !vdevs[v].pool)
		return NULL;
	sending++;
	d = dp_tx_desc_alloc(&soc_, v);
	sending--;
	if (!d)
		return NULL;
	p = &pk[packets++];
	*p = (struct packet){ .nbuf = malloc(sizeof(struct buf)), .d = d, .cookie = d->id, .kind = kind, .vdev = v };
	*p->nbuf = (struct buf){ 1, p };
	d->nbuf = p->nbuf; d->pdev = &pdev; d->vdev_id = v; d->timestamp = now_ms; d->msdu_ext_desc = NULL;
	d->flags |= DP_TX_DESC_FLAG_QUEUED_TX | (kind == SIMPLE ? DP_TX_DESC_FLAG_SIMPLE : 0);
	dp_tx_outstanding_inc(&pdev);
	buffers++; seen.packets++;
	return p;
}

static void ring(uint32_t cookie, int kind)
{
	static const int status[] = { 0, 0, HTT_TX_FW2WBM_TX_STATUS_OK, HTT_TX_FW2WBM_TX_STATUS_REINJECT,
		HTT_TX_FW2WBM_TX_STATUS_VDEVID_MISMATCH, 0, HTT_TX_FW2WBM_TX_STATUS_MEC_NOTIFY };

	if (comp_tail - comp_head > 1000)   /* the hardware waits for room */
		return;
	comps[comp_tail++ % RING] = (struct comp){ cookie, kind >= FW ? HAL_TX_COMP_RELEASE_SOURCE_FW :
		HAL_TX_COMP_RELEASE_SOURCE_TQM, status[kind] };
}

static void dma(struct packet *p)
{
	if (!p->reported && !p->freed && !p->nbuf->mapped)
		bad("the hardware reads a buffer which is not mapped");
	checks++;
}

static void report(struct packet *p)
{
	if (!p || p->reported || comp_tail - comp_head > 1000)
		return;
	dma(p);
	seen.late += is_lost(p);
	p->reported = 1;
	ring(p->cookie, p->kind);
}

static void reap(void)
{
	struct dp_intr i = { 0 };

	if (reaping > 1)   /* the rings are served by several CPUs */
		return;
	reaping++;
	dp_tx_comp_handler(&i, &soc_, &soc_, 0, 1000);
	reaping--;
}

static QDF_STATUS suspend(void)
{
	QDF_STATUS s;

	if (suspending)
		return QDF_STATUS_SUCCESS;
	suspending = 1;
	s = dp_bus_suspend((void *)&soc_, 0);
	suspending = 0;
	return s;
}

static void down(int v)
{
	int was = soc_.tx_desc[v].desc_pages.num_pages;

	if (changing || !vdevs[v].up)
		return;
	changing = 1;
	dp_tx_flow_pool_unmap((void *)&soc_, 0, v);
	dp_tx_vdev_detach(&vdevs[v]);
	vdevs[v].up = 0;
	changing = 0;
	seen.freed_pools += was && !soc_.tx_desc[v].desc_pages.num_pages;
}

static void up(int v)
{
	if (changing || vdevs[v].up)
		return;
	changing = 1;
	vdevs[v] = (struct dp_vdev){ .pdev = &pdev, .vdev_id = v, .up = 1 };
	seen.made += !soc_.tx_desc[v].desc_pages.num_pages;
	if (dp_tx_flow_pool_map((void *)&soc_, 0, v))
		bad("no pool");
	changing = 0;
}

static void start(void)
{
	int i;

	memset(&soc_, 0, sizeof(soc_)); memset(&pdev, 0, sizeof(pdev)); memset(vdevs, 0, sizeof(vdevs));
	soc_.cdp_soc.ol_ops = &ops; soc_.htt_handle = &htt; soc_.pause_cb = pause_cb; pdev.soc = &soc_;
	soc_.arch_ops.tx_comp_get_params_from_hal_desc = dp_tx_comp_get_params_from_hal_desc_li;
	soc_.arch_ops.dp_tx_process_htt_completion = dp_tx_process_htt_completion_li;
	soc_.arch_ops.dp_tx_desc_pool_init = dp_tx_desc_pool_init_li;
	soc_.arch_ops.dp_tx_desc_pool_deinit = dp_tx_desc_pool_deinit_li;
	for (i = 0; i < MAX_TXDESC_POOLS; i++)
		soc_.tx_desc[i].status = FLOW_POOL_INACTIVE;
	packets = comp_head = comp_tail = soc_dead = recoveries = 0; now_ms = 1000000;
}

/* the target is stopped: it forgets its packets, the interrupts are off */
static void reset(void)
{
	int i, was = rnd;

	rnd = 0;
	for (i = 0; i < MAX_TXDESC_POOLS; i++)
		down(i);
	resetting = 1; comp_head = comp_tail;
	dp_pdev_deinit((void *)&pdev, 1);
	if (pdev.num_tx_outstanding)
		bad("packets are pending after the reset");
	dp_tx_flow_control_deinit(&soc_);
	soc_dead = 1;
	rcu_run();
	resetting = 0;
	for (i = 0; i < packets; i++)
		if (pk[i].freed != 1)
			bad("a packet is not released by the reset");
	if (live_pages || buffers)
		bad("memory is left after the reset");
	seen.resets++;
	start();
	rnd = was;
}

/* what the hardware still has is untouched, the counts fit */
static void check(void)
{
	int i, pending = 0, lost = 0;

	for (i = 0; i < packets; i++) {
		struct packet *p = &pk[i];

		if (p->freed)
			continue;
		if (is_lost(p))
			lost++;
		else
			pending++;
		if (p->reported)   /* the completion is still in the ring */
			continue;
		dma(p);
		if (p->d->nbuf != p->nbuf || p->d->id != p->cookie || !(p->d->flags & DP_TX_DESC_FLAG_ALLOCATED) ||
		    p->d->magic == DP_TX_MAGIC_PATTERN_FREE)
			bad("the descriptor of a packet on its way was changed");
		checks++;
	}
	if (pdev.num_tx_outstanding != pending)
		bad("the count of pending packets");
#ifdef DP_TX_MAGIC_PATTERN_LOST
	for (i = 0; i < MAX_TXDESC_POOLS; i++)
		lost -= soc_.tx_desc[i].num_lost;
	if (lost)
		bad("the count of lost packets");
#endif
}

/* everything comes back, however late, then all is as in the beginning */
static void finish(void)
{
	int i, was = rnd;

	rnd = 0;
	hook();
	reap();
	check();
	for (i = 0; i < packets; i++)
		report(&pk[i]);
	reap();
	check();
	for (i = 0; i < packets; i++)
		if (pk[i].freed != 1)
			bad("a packet is not released by its completion");
	for (i = 0; i < MAX_TXDESC_POOLS; i++)
		if (soc_.tx_desc[i].status != FLOW_POOL_INACTIVE && soc_.tx_desc[i].avail_desc != POOL)
			bad("a descriptor is missing in its pool");
	rnd = was;
	reset();
}

static unsigned long long seed;
static int below(int n)
{
	seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
	return (int)((seed >> 33) % n);
}

static void event(void)
{
	int i, v = below(MAX_TXDESC_POOLS);

	switch (below(depth ? 12 : 16)) {
	case 0: case 1:
		send(v, below(KINDS)); break;
	case 2: case 3: case 4:
		if (packets) {
			report(&pk[below(packets)]); report(&pk[below(packets)]);
		}
		break;
	case 5: case 6:
		reap(); break;
	case 7:
		suspend(); break;
	case 8:
		down(v); break;
	case 9:
		up(v); break;
	case 10:   /* the notification comes after the completion of its packet, or with any cookie */
		ring(packets && below(8) ? pk[below(packets)].cookie : below(1 << 17), MEC); seen.mec++;
		reap(); break;
	case 11:   /* all of one interface: its pool can go */
		for (i = 0; i < packets; i++)
			if (pk[i].vdev == v)
				report(&pk[i]);
		reap(); break;
	case 12: case 13:
		now_ms += 61000; suspend(); break;
	case 14:
		if (!below(6))
			reset();
		break;
	default:
		if (recoveries)
			reset();
	}
}

/* pages: one operation, another one at its n-th point */
static int step, inject_at, injected, other, repeated;
static struct packet *claimed;
static void operation(int n)
{
	int i;

	switch (n) {
	case 0: suspend(); break;
	case 1: for (i = 0; i < packets; i++) report(&pk[i]); reap(); break;
	case 2: down(0); break;
	case 3: ring(pk[0].cookie, MEC); reap(); break;
	case 4: down(0); for (i = 0; i < packets; i++) report(&pk[i]); reap(); break;
	case 5: down(0); for (i = 0; i < packets; i++) report(&pk[i]); reap(); up(0); if (!repeated) send(0, TQM); break;
	case 6: up(0); if (!repeated) send(0, FW); break;
	case 7: down(0); now_ms += 61000; suspend(); break;
	case 8:   /* reported once more: harmless as long as no new packet has the descriptor */
		if (!pk[0].reported) {
			report(&pk[0]);
		} else if (packets == 2 && !sending) {
			repeated = 1; ring(pk[0].cookie, pk[0].kind);
		}
		reap(); break;
	case 9: report(&pk[0]); reap(); break;
	}
}

static void hook(void)
{
	struct dp_tx_comp_params params = { 0 };
	struct packet *p = claimed;

	if (resetting || in_callback)   /* a grace period can outlast the teardown */
		return;
	rcu_run();
	/* a completion which found its descriptor before claims it without the pool lock, whoever has that */
	if (locked) {
		if (inject_at && other == 9 && !injected && ++step == inject_at) {
			injected = 1;
			if (!pk[0].reported && pk[0].d->magic == DP_TX_MAGIC_PATTERN_INUSE &&
			    dp_tx_comp_claim(pk[0].d, &params, HAL_TX_COMP_RELEASE_SOURCE_TQM)) {
				pk[0].reported = 1; claimed = &pk[0];
			}
		}
		return;
	}
	if (p) {
		claimed = NULL;
		dp_tx_comp_free_buf(&soc_, p->d);
		dp_tx_desc_release(p->d, p->vdev);
	}
	if (inject_at) {
		if (injected || ++step != inject_at)
			return;
		injected = 1;
		operation(other);
	} else if (rnd && depth < 3 && !below(rnd)) {
		depth++;
		event();
		depth--;
	}
}

static int pages(void)
{
	int first, kind, state, points = 0;

	for (first = 0; first < 10; first++)
		for (other = 0; other < 10; other++)
			for (kind = 0; kind < KINDS; kind++)
				for (state = 0; state < 4; state++)
					for (inject_at = 1, injected = 1; injected; inject_at++, points++) {
						int at, target = inject_at;

						inject_at = 0;
						start(); up(0); send(0, kind); send(0, TQM);
						if (state == 1 || state == 2)
							now_ms += 61000;
						if (state == 3) {   /* one of them was completed before */
							report(&pk[0]); reap();
						}
						if (state == 2) {   /* one of them was given up before */
							down(0); suspend();
						}
						inject_at = target; step = injected = repeated = 0;
						operation(first);
						inject_at = 0; at = injected;
						finish();
						injected = at;
						inject_at = target;
					}
	inject_at = 0;
	return points;
}

/* one completion is missing, others are only late: the oldest one comes after n of them */
static int identity(void)
{
	int n, i, kind, orders = 0;

	for (kind = 0; kind < KINDS; kind++)
		for (n = 0; n <= 70; n++, orders++) {
			struct packet *old, *p = NULL;

			start(); up(0);
			old = send(0, kind);
			for (i = 0; i < n; i++) {
				down(0); now_ms += 61000; suspend();
				report(p); reap();
				up(0);
				p = send(0, i & 1 ? SIMPLE : TQM);
				if (!p)
					bad("no descriptor");
				check();
			}
			report(old); reap(); check();
			if (old->freed != 1 || (p && p->freed))
				bad("the late completion released another packet");
			finish();
		}
	return orders;
}

static int limits(void)
{
	int n, i;

	for (n = 1; n <= POOL; n++) {
		start(); up(0);
		for (i = 0; i < n; i++)
			send(0, i % KINDS);
		if (suspend() != QDF_STATUS_E_TIMEOUT)
			bad("suspend with packets on their way");
		down(0); now_ms += 61000; orphaned = 0;
		if (suspend() != QDF_STATUS_E_TIMEOUT || suspend() != QDF_STATUS_SUCCESS)
			bad("lost completions block suspend");
		check();
		if (orphaned != n)
			bad("the sockets wait for lost packets");
		if (recoveries != (n > POOL / 4))
			bad("the recovery comes too early, too late or twice");
		if (n & 1)
			reset();
		else
			finish();
		up(0);
		for (i = 0; i < POOL; i++)
			if (!send(0, TQM))
				bad("the pool is not complete afterwards");
		finish();
	}
	return n;
}

int main(int argc, char **argv)
{
	int i, n = 0;

	setbuf(stdout, NULL);
	start();
	if (!strcmp(argv[1], "pages"))
		n = pages();
	else if (!strcmp(argv[1], "identity"))
		n = identity();
	else if (!strcmp(argv[1], "suspend"))
		n = limits();
	else for (; n < 6000 && !wrong; n++) {
		seed = 1000003ULL * n + 7;
		start();
		for (i = 0; i < 2; i++)
			up(i);
		rnd = 6 + n % 60;
		for (i = 0; i < 80 && !wrong; i++) {
			event();
			check();
		}
		rnd = 0;
		if (n & 1)
			finish();
		else
			reset();
	}
	if (!strcmp(argv[1], "random") && !wrong &&
	    (!seen.late || !seen.mec || seen.freed_pools < 100 || !seen.resets || !callbacks))
		bad("the schedules do not reach everything");
	printf("%s: orders=%d checks=%d packets=%d late=%d mec=%d pools made=%d pages freed later=%d resets=%d wrong=%d\n", argv[1], n, checks,
	       seen.packets, seen.late, seen.mec, seen.made, callbacks, seen.resets, wrong);
	return wrong != 0;
}
'''
PREALLOC = r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
struct qdf_mem_multi_page_t { void **cacheable_pages; void *dma_pages; int num_pages, mark; };
struct dp_multi_page_prealloc { int desc_type; size_t element_size; uint16_t element_num; bool in_use, cacheable;
	struct qdf_mem_multi_page_t pages; } g_dp_multi_page_allocs[2];
#define QDF_ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define qdf_unlikely(x) (x)
#define dp_info(...) ((void)0)
#define dp_warn(...) ((void)0)
#define smp_store_release(p, v) (*(p) = (v))
#define cmpxchg(p, o, n) (other(), __sync_val_compare_and_swap(p, o, n))
static void other(void);
static char page[2][8];
static void *list[2][1] = { { page[0] }, { page[1] } };
#define qdf_mem_multi_pages_zero(p, c) (other(), memset((p)->cacheable_pages[0], 0, 8), other())
@FUNCTIONS@
static int armed, got;
static struct qdf_mem_multi_page_t theirs;
static void other(void)
{
	if (!armed || --armed)
		return;
	memset(&theirs, 0, sizeof(theirs));
	dp_prealloc_get_multi_pages(1, 8, 4, &theirs, true);
	if (theirs.num_pages) {
		got++; strcpy(theirs.cacheable_pages[0], "theirs");
	}
}
int main(void)
{
	int i, at, wrong = 0;

	for (at = 1; at < 4; at++) {
		struct qdf_mem_multi_page_t mine = { 0 }, again = { 0 };

		for (i = 0; i < 2; i++)
			g_dp_multi_page_allocs[i] = (struct dp_multi_page_prealloc){ 1, 8, 4, i, true, { list[i], NULL, 1 } };
		dp_prealloc_get_multi_pages(1, 8, 4, &mine, true);
		theirs.num_pages = 0; armed = at;
		dp_prealloc_put_multi_pages(1, &mine);
		wrong += theirs.num_pages && strcmp(theirs.cacheable_pages[0], "theirs");
		if (theirs.num_pages)
			dp_prealloc_put_multi_pages(1, &theirs);
		theirs.num_pages = 0; armed = at;
		dp_prealloc_get_multi_pages(1, 8, 4, &again, true);
		armed = 0;
		wrong += again.num_pages && theirs.num_pages && again.cacheable_pages == theirs.cacheable_pages;
		wrong += !again.num_pages && !theirs.num_pages;
	}
	printf("prealloc: wrong=%d\n", wrong);
	return wrong != 0;
}
'''


def build(harness, text, tmp):
    (Path(tmp) / "t.c").write_text(harness.replace("@FUNCTIONS@", text).replace("@TYPES@", TYPES))
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                    tmp + "/t.c", "-o", tmp + "/t"], check=True)


def run(text, modes=MODES, harness=HARNESS):
    """the modes which fail, and the output"""
    failed, out = [], ""
    with tempfile.TemporaryDirectory() as tmp:
        build(harness, text, tmp)
        for mode in modes:
            try:
                p = subprocess.run([tmp + "/t", mode], capture_output=True, text=True, timeout=60)
                rc, text = p.returncode, p.stdout + "".join(re.findall(r"^SUMMARY.*\n|^.*runtime error.*\n", p.stderr, re.M))
            except subprocess.TimeoutExpired:
                rc, text = 1, mode + ": does not end\n"
            out += text
            if rc:
                failed.append(mode)
    return failed, out


pre = "\n".join(fn("core/dp/txrx3.0/dp_txrx.c", n, base=SRC / "qcacld-3.0")
                for n in ("dp_prealloc_get_multi_pages", "dp_prealloc_put_multi_pages"))
failed, out = run(functions)
more, text = run(pre, ("prealloc",), PREALLOC)
print(out + text, end="")
if failed or more or "report" in sys.argv:
    print("red:", " ".join(failed + more) or "none")
    sys.exit(bool(failed or more))

mistakes = {
    "the scan is no reader": ("\t\trcu_read_lock();\n\t\tqdf_spin", "\t\tqdf_spin", "\t\trcu_read_unlock();\n\t}\n", "\t}\n"),
    "the completion is no reader": ("\trcu_read_lock();\n\n\t/* Find head", "\t/* Find head", "\n\trcu_read_unlock();\n\n\tDP_STATS", "\n\tDP_STATS"),
    "the reader ends after the lookup": (
        "\trcu_read_lock();\n\n\t/* Find head", "\t/* Find head", "\n\trcu_read_unlock();\n\n\tDP_STATS", "\n\tDP_STATS",
        "\t\tsoc->arch_ops.tx_comp_get_params", "\t\trcu_read_lock();\n\t\tsoc->arch_ops.tx_comp_get_params",
        "\t\tif (!tx_desc) {\n\t\t\tdp_err_rl(\"invalid tx comp", "\t\trcu_read_unlock();\n\t\tif (!tx_desc) {\n\t\t\tdp_err_rl(\"invalid tx comp"),
    "the pages are freed at once": ("call_rcu_hurry(&mem->rcu, dp_tx_desc_mem_free);", "dp_tx_desc_mem_free(&mem->rcu);"),
    "the soc does not wait for the pages": ("\trcu_barrier();\n", ""),
    "the lookup expects a pool": ("qdf_unlikely(!mem || page_id", "qdf_unlikely(page_id"),
    "the completion expects a descriptor": ("\tif (qdf_unlikely(!*r_tx_desc))\n\t\treturn;\n", ""),
    "the scan expects a descriptor": ("\t\t\tif (qdf_unlikely(!tx_desc))\n\t\t\t\tbreak;\n", ""),
    "the scan reads the size without the lock": (
        "\t\trcu_read_lock();\n\t\tqdf_spin_lock_bh(&tx_desc_pool->flow_pool_lock);\n\t\tnum_desc = tx_desc_pool->pool_size;\n",
        "\t\trcu_read_lock();\n\t\tnum_desc = READ_ONCE(tx_desc_pool->pool_size);\n",
        "num_element_per_page;\n\t\tqdf_spin_unlock_bh(&tx_desc_pool->flow_pool_lock);\n", "num_element_per_page;\n"),
    "the scan overlooks a completion": (
        "\tif (cmpxchg(&tx_desc->magic, DP_TX_MAGIC_PATTERN_INUSE,\n\t\t    DP_TX_MAGIC_PATTERN_LOST) != DP_TX_MAGIC_PATTERN_INUSE)\n"
        "\t\treturn false;\n", "\tREAD_ONCE(tx_desc->magic);\n\ttx_desc->magic = DP_TX_MAGIC_PATTERN_LOST;\n"),
    "a given up packet is released": ('\t\t\t\t\t\tdp_err_rl("Gave up tx_desc %u",', "\t\t\t\t\t\tdp_tx_desc_claim_release(tx_desc);\n"
                                      '\t\t\t\t\t\tdp_tx_comp_free_buf(soc, tx_desc);\n\t\t\t\t\t\tdp_tx_desc_release(tx_desc, i);\n'
                                      '\t\t\t\t\t\tdp_err_rl("Gave up tx_desc %u",'),
    "a given up packet is still pending": ("\tdp_tx_outstanding_dec(tx_desc->pdev);\n\tdp_tx_desc_rtpm_put", "\tdp_tx_desc_rtpm_put"),
    "a late completion is not counted": ("\t\tdp_tx_outstanding_inc(tx_desc->pdev);\n", ""),
    "a late completion stays lost": ("\t\tpool->num_lost--;\n", ""),
    "a late completion is dropped": ("magic == DP_TX_MAGIC_PATTERN_LOST &&\n\t\tdp_tx_desc_claim_lost(tx_desc)", "false"),
    "the socket keeps a lost packet": ("\t\tqdf_nbuf_orphan(tx_desc->nbuf);\n", "\t\t;\n"),
    "the reset does not count a lost packet": ("\t\t\t\t\tdp_tx_desc_claim_release(tx_desc);\n\t\t\t\t\ttx_desc->flags", "\t\t\t\t\ttx_desc->flags"),
    "the pool runs dry": ("\t\t\t\t\t\trecover = true;\n", "\t\t\t\t\t\t;\n"),
    "one lost packet needs a reset": ("tx_desc_pool->num_lost >\n", "tx_desc_pool->num_lost + 3 >\n"),
    "a lost packet is corruption": ("DP_TX_MAGIC_PATTERN_RELEASING &&\n\t\t\t\t   magic != DP_TX_MAGIC_PATTERN_LOST) {",
                                    "DP_TX_MAGIC_PATTERN_RELEASING) {"),
    "the scan compares a state which changes": (
        "(magic != DP_TX_MAGIC_PATTERN_RELEASING &&\n\t\t\t\t   magic != DP_TX_MAGIC_PATTERN_LOST) {",
        "(READ_ONCE(tx_desc->magic) != DP_TX_MAGIC_PATTERN_RELEASING &&\n"
        "\t\t\t\t   READ_ONCE(tx_desc->magic) != DP_TX_MAGIC_PATTERN_LOST) {"),
}
missed = 0
for name, change in mistakes.items():
    text = functions
    for old, new in zip(change[::2], change[1::2]):
        assert text.count(old) == 1, (name, text.count(old), old)
        text = text.replace(old, new)
    failed, out = run(text)
    print(f"{'found' if failed else 'MISSED'}: {name} ({' '.join(failed)})")
    missed += not failed
for name, old, new in (("a user gets pages which are not cleared", "!cmpxchg(&mp->in_use, false, true)", "(mp->in_use = true)"),):
    assert pre.count(old) == 1
    # the store before the zeroing, as before
    text = pre.replace("\t\t\t\tqdf_mem_multi_pages_zero(", "\t\t\t\tmp->in_use = false;\n\t\t\t\tqdf_mem_multi_pages_zero(")
    failed, out = run(text, ("prealloc",), PREALLOC)
    print(f"{'found' if failed else 'MISSED'}: {name}")
    missed += not failed
if missed:
    sys.exit(f"{missed} planted mistakes are not found")
print("ok")
