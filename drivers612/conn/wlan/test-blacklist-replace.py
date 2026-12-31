#!/usr/bin/env python3
"""Replacing the list of access points to avoid is all or nothing, in the driver and in the firmware.

Runs the vendor command handler, SME, the whole blacklist manager and the roam code through the WMI filter serializer of the source
against a stand-in firmware with a list for the radio and a roam filter for each of its two stations. The replacement
test injects failures at the driver's qdf_mem_malloc calls and pdev reject-list sends. Separate cases inject roam filter
send errors. Each time the lock is free the list has to be the old or the new one. A roam
filter with another list than the driver is only allowed after an error, and the next roam, connection, resume or request to
enable roaming has to end it. The mode, the filter and the commands around them fail once or for good in each RSO start: the
firmware must not go on roaming with the old filter.
Then the same with planted mistakes, each of them has to be found.
Usage: test-blacklist-replace.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

root = Path(sys.argv[1])
Q, B = root / "qcacld-3.0", root / "qcacld-3.0/components/blacklist_mgr"
CMD = "components/umac/mlme/connection_mgr/"
CM = CMD + "core/src/wlan_cm_roam_offload.c"
TIF = "components/target_if/connection_mgr/src/target_if_cm_roam_offload.c"


def fn(text, name, need=True):
    m = re.search(r"^\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{.*?^}\n", text, re.M | re.S)
    assert m or not need, name
    return m.group() if m else ""


read = lambda p: (root / p).read_text(errors="replace")

def definitions(source, *names):
    lines = source.splitlines(keepends=True)
    result = []
    for name in names:
        i = next(i for i, line in enumerate(lines) if re.match(r"^#define\s+" + name + r"\b", line))
        while lines[i].endswith("\\\n"):
            result.append(lines[i])
            i += 1
        result.append(lines[i])
    return "".join(result)


def struct_defs(source, *names):
    return "".join(re.search(r"^typedef struct\b[^{}]*\{[^{}]*\}\s+" + name + r";", source, re.M).group() + "\n"
                   for name in names)


roam = read("qcacld-3.0/" + CMD + "dispatcher/inc/wlan_cm_roam_public_struct.h")
hard_limit = definitions(roam, "MAX_BSSID_AVOID_LIST")
array_size = definitions(read("qca-wifi-host-cmn/qdf/inc/qdf_types.h"), "QDF_ARRAY_SIZE")
roam_filter = re.search(r"^struct roam_scan_filter_params \{.*?^};\n", roam, re.M | re.S).group()
wmi_defs = read("fw-api/fw/wmi_tlv_defs.h")
wmi_header = read("fw-api/fw/wmi_unified.h")
wire = "typedef uint32_t A_UINT32; typedef int32_t A_INT32;\n"
wire += struct_defs(read("fw-api/fw/wlan_defs.h"), "wmi_mac_addr")
wire += struct_defs(wmi_header, "wmi_ssid", "wmi_roam_rejection_list_config_param",
                    "wmi_roam_filter_fixed_param", "wmi_roam_lca_disallow_config_tlv_param")
wire += "typedef wmi_roam_rejection_list_config_param wmi_roam_rssi_rejection_oce_config_param;\n"
wire += re.search(r"^typedef enum\s*\{(?=\s*/\* 0 to 15 is reserved \*/).*?^} WMITLV_TAG_ID;",
                  wmi_defs, re.M | re.S).group() + "\n"
wire += definitions(wmi_header, "ATH_MAC_LEN", "WMI_MAC_ADDR_TO_CHAR_ARRAY", "WMI_CHAR_ARRAY_TO_MAC_ADDR",
                    "WMI_ROAM_LCA_DISALLOW_SOURCE_PER", "WMI_ROAM_LCA_DISALLOW_SOURCE_BACKGROUND")
wire += definitions(read("fw-api/fw/wmi_tlv_helper.h"), "WMI_TLV_HDR_SIZE", "WMITLV_SET_HDR", "WMITLV_GET_TLVTAG",
                    "WMITLV_GET_TLVLEN", "WMITLV_GET_STRUCT_TLVLEN")
wire += r"""
typedef uint8_t *wmi_buf_t;
#define wmi_buf_alloc(h, len) calloc(1, len)
#define wmi_buf_data(buf) (buf)
#define wmi_buf_free free
#define wmi_mtrace(...) ((void)0)
#define wmi_err mlme_debug
enum { WMI_ROAM_FILTER_CMDID = 1 };
static QDF_STATUS wmi_unified_cmd_send(wmi_unified_t, wmi_buf_t, uint32_t, uint32_t);
"""
hdd, ucfg, cm = read("qcacld-3.0/core/hdd/src/wlan_hdd_cfg80211.c"), (B / "dispatcher/src/wlan_blm_ucfg_api.c").read_text(), (Q / CM).read_text()
tif, tgt, api = (Q / TIF).read_text(), (Q / CMD / "dispatcher/src/wlan_cm_tgt_if_tx_api.c").read_text(), (Q / CMD / "dispatcher/src/wlan_cm_roam_api.c").read_text()
event, sme = (Q / CMD / "core/src/wlan_cm_roam_offload_event.c").read_text(), read("qcacld-3.0/core/sme/src/common/sme_api.c")
OLD = ("cm_fill_stop_reason", "cm_add_blacklist_ap_list", "cm_roam_scan_filter", "cm_roam_start_req", "cm_roam_stop_req", "cm_roam_update_config_req", "cm_roam_cmd_allowed", "cm_is_rso_allowed", "cm_roam_send_rso_cmd")
NEW = ("cm_roam_send_blacklist", "cm_roam_update_vdev_blacklist", "cm_roam_send_deferred_blacklist", "cm_roam_retry_blacklist", "cm_roam_resume_blacklist",
       "cm_roam_update_blacklist", "cm_roam_arm_start_retry", "cm_roam_retry_failed_start", "cm_roam_start_retry_done", "cm_roam_start_retry_msg",
       "cm_roam_start_retry_timeout", "cm_roam_start_retry_init", "cm_roam_start_retry_deinit", "cm_roam_runtime_resume", "cm_roam_note_failed_init", "cm_roam_undo_failed_start", "cm_roam_drop_failed_start", "cm_roam_send_deferred_freqs")
STATE = ("cm_roam_switch_to_rso_stop", "cm_roam_switch_to_deinit", "cm_roam_switch_to_rso_enable", "cm_roam_switch_to_roam_start", "cm_roam_switch_to_roam_sync", "cm_roam_state_change")
states = "".join(re.findall(r"^#define MLME_IS_ROAM\w+\(psoc, vdev_id\) \\\n.*\n", (Q / "components/mlme/core/inc/wlan_mlme_main.h").read_text(), re.M))
aborted = re.search(r"^resume_all_components:\n(.*?return -ETIME;\n)", read("qcacld-3.0/core/hdd/src/wlan_hdd_power.c"), re.M | re.S).group(1)
qlist = read("qca-wifi-host-cmn/qdf/linux/src/qdf_list.c")
core = (B / "core/src/wlan_blm_core.c").read_text()
handler = fn(hdd, "hdd_set_blacklist_bssid") + fn(hdd, "hdd_set_ext_roam_params")
params = re.search(r"^#define PARAM_NUM_NW .*?(?=^const struct nla_policy wlan_hdd_set_roam_param_policy)", hdd, re.M | re.S).group()
last = "QCA_WLAN_VENDOR_ATTR_ROAMING_PARAM_MAX"
ids = sorted(set(re.findall(r"\bQCA_\w+", handler + params)) - {last})
parts = {
    "core": core,
    "ucfg": "".join(fn(ucfg, n) for n in ("ucfg_blm_psoc_set_suspended", "ucfg_blm_psoc_get_suspended", "ucfg_blm_resume_handler",
                                          "ucfg_blm_add_bssid_to_reject_list", "ucfg_blm_add_userspace_black_list")) + fn(ucfg, "ucfg_blm_userspace_hints_failed", False),
    "tif": "".join(fn(tif, "target_if_cm_roam_" + n) for n in ("scan_filter", "send_start", "send_stop", "send_update_config")),
    "tgt": fn(tgt, "wlan_cm_tgt_send_roam_start_req") + fn(tgt, "wlan_cm_tgt_send_roam_update_req") + fn(tgt, "wlan_cm_tgt_send_roam_stop_req"),
    "lock": fn(api, "cm_roam_acquire_lock") + fn(api, "cm_roam_release_lock"),
    "cm": "".join(re.findall(r"^#define CM_RSO_START_\w+ .*\n", cm, re.M)) + fn(cm, "cm_roam_end_failed_start", False) + "".join(fn(cm, n, n in OLD) for n in OLD + NEW) + "".join(fn(cm, n) for n in STATE),
    "api": fn(api, "wlan_roam_update_cfg") + fn(api, "wlan_cm_roam_update_blacklist", False) + fn(api, "wlan_cm_roam_resume_blacklist", False),
    "abort": fn(event, "cm_fw_roam_abort_req"),
    "sync": fn(read("qcacld-3.0/" + CMD + "core/src/wlan_cm_roam_fw_sync.c"), "cm_fw_roam_complete"),
    "wma": fn(read("qcacld-3.0/core/wma/src/wma_scan_roam.c"), "wma_invalid_roam_reason_handler"),
    "wire": fn(read("qcacld-3.0/components/wmi/src/wmi_unified_roam_tlv.c"), "send_roam_scan_filter_cmd_tlv"),
    "sme": fn(sme, "sme_update_roam_params"),
    "hdd": handler,
    "suspend": "#undef errno\nstatic int aborted_suspend(struct hdd_context *hdd_ctx)\n{\n\tQDF_STATUS status = 0;\n\tint errno = 0;\n\n" + aborted + "}\n",
}
qdf = "".join(fn(qlist, "qdf_list_" + n) for n in ("insert_back", "remove_node", "peek_front", "peek_next", "join"))

STUB = r"""
#pragma once
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
#include <stddef.h>
#include <errno.h>
#define FEATURE_BLACKLIST_MGR 1
#define WLAN_FEATURE_ROAM_OFFLOAD 1
typedef enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_RESOURCES, QDF_STATUS_E_NOMEM, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAULT,
	QDF_STATUS_E_FAILURE, QDF_STATUS_E_EMPTY, QDF_STATUS_E_NOSPC, QDF_STATUS_E_IO, QDF_STATUS_E_NOSUPPORT, QDF_STATUS_E_NULL_VALUE } QDF_STATUS;
#define QDF_IS_STATUS_SUCCESS(s) ((s) == QDF_STATUS_SUCCESS)
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define QDF_MAX(a, b) ((a) > (b) ? (a) : (b))
#define CASE_RETURN_STRING(s) case s: return #s
#define QDF_MAC_ADDR_SIZE 6
#define QDF_MAC_ADDR_FMT "%d"
#define QDF_MAC_ADDR_REF(a) ((a)[5])
#define QDF_MODULE_ID_BLACKLIST_MGR 0
#define say(m, ...) do { if (0) printf(__VA_ARGS__); } while (0)
#define QDF_TRACE_FATAL say
#define QDF_TRACE_ERROR say
#define QDF_TRACE_WARN say
#define QDF_TRACE_INFO say
#define QDF_TRACE_DEBUG say
#define QDF_TRACE_DEBUG_NO_FL say
#define mlme_debug(...) say(0, __VA_ARGS__)
#define hdd_err mlme_debug
#define hdd_warn mlme_debug
#define hdd_debug mlme_debug
typedef unsigned long qdf_time_t;
struct qdf_mac_addr { uint8_t bytes[6]; };
struct list_head { struct list_head *next, *prev; };
typedef struct list_head qdf_list_node_t;
typedef struct { qdf_list_node_t anchor; uint32_t count, max_size; } qdf_list_t;
typedef struct { int depth; } qdf_mutex_t;
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define qdf_mem_zero(p, n) memset(p, 0, n)
#define qdf_mem_copy(d, s, n) memcpy(d, s, n)
#define qdf_mem_cmp memcmp
#define qdf_mem_free free
void *qdf_mem_malloc(size_t n);
qdf_time_t qdf_mc_timer_get_system_time(void);
QDF_STATUS qdf_mutex_acquire(qdf_mutex_t *l);
QDF_STATUS qdf_mutex_release(qdf_mutex_t *l);
static inline bool qdf_is_macaddr_equal(struct qdf_mac_addr *a, struct qdf_mac_addr *b) { return !memcmp(a, b, 6); }
static inline bool qdf_is_macaddr_zero(struct qdf_mac_addr *a) { return !memcmp(a, "\0\0\0\0\0", 6); }
static inline bool qdf_is_macaddr_group(struct qdf_mac_addr *a) { return a->bytes[0] & 1; }
static inline void qdf_copy_macaddr(struct qdf_mac_addr *d, struct qdf_mac_addr *s) { *d = *s; }
static inline bool list_empty(struct list_head *h) { return h->next == h; }
static inline void list_add_tail(struct list_head *n, struct list_head *h) { n->prev = h->prev; n->next = h; h->prev->next = n; h->prev = n; }
static inline void list_del_init(struct list_head *n) { n->prev->next = n->next; n->next->prev = n->prev; n->next = n->prev = n; }
static inline void list_splice_tail_init(struct list_head *l, struct list_head *h)
{ if (list_empty(l)) return; h->prev->next = l->next; l->next->prev = h->prev; l->prev->next = h; h->prev = l->prev; l->next = l->prev = l; }
static inline void qdf_list_create(qdf_list_t *l, uint32_t max) { l->anchor.next = l->anchor.prev = &l->anchor; l->count = 0; l->max_size = max; }
static inline void qdf_list_destroy(qdf_list_t *l) { if (l->count) { puts("FAIL: list is destroyed with entries"); exit(1); } }
static inline uint32_t qdf_list_size(qdf_list_t *l) { return l->count; }
QDF_STATUS qdf_list_insert_back(qdf_list_t *, qdf_list_node_t *);
QDF_STATUS qdf_list_remove_node(qdf_list_t *, qdf_list_node_t *);
QDF_STATUS qdf_list_peek_front(qdf_list_t *, qdf_list_node_t **);
QDF_STATUS qdf_list_peek_next(qdf_list_t *, qdf_list_node_t *, qdf_list_node_t **);
QDF_STATUS qdf_list_join(qdf_list_t *, qdf_list_t *);
struct wlan_objmgr_psoc { int x; };
bool qdf_is_recovering(void);
struct wlan_objmgr_pdev { struct { uint8_t wlan_pdev_id; } pdev_objmgr; struct wlan_objmgr_psoc *psoc; };
enum { WLAN_MLME_CM_ID, WLAN_MLME_SB_ID, WLAN_MLME_NB_ID };
#define wlan_pdev_get_psoc(p) ((p)->psoc)
#define wlan_objmgr_pdev_release_ref(p, i) do { } while (0)
struct wlan_objmgr_pdev *wlan_objmgr_get_pdev_by_id(struct wlan_objmgr_psoc *, int, int);
struct scan_cache_entry { struct qdf_mac_addr bssid; int rssi_raw; };
enum cm_blacklist_action { CM_BLM_NO_ACTION, CM_BLM_REMOVE, CM_BLM_FORCE_REMOVE, CM_BLM_AVOID };
"""
OTHERS = "".join(f"#define {n} other\n" for n in sorted(set(re.findall(r"\b(?:cm_roam_(?:scan_(?!filter\b|offload_enabled|offload_fill_rso)|set_|reason|triggers|fill|mawc|bss_load|disconnect|idle|offload|restart_req|abort_req)\w*|cm_fill_(?!stop_reason)\w+|"
    r"wlan_cm_(?:get_(?:roam|exclude)|roam_get_(?!tx))\w*|target_if_cm_(?!roam_(?:scan_filter|send_start|send_stop|send_update_config|get_wmi\w*|scan_offload_mode|scan_offload_rssi_thresh|scan_btm_offload)\b)\w+|cfg_nan_is\w+)(?=\()",
    "".join(parts[k] for k in ("cm", "tif"))))))
TOP = r"""
""" + "enum { ATTR_NONE, " + ", ".join(ids) + ", " + last + r""" };
enum { REASON_ROAM_ABORT = 40, REASON_CONNECT, REASON_ROAM_PSK_PMK_CHANGED, REASON_SUPPLICANT_DISABLED_ROAMING, REASON_ROAM_HANDOFF_DONE,
	REASON_ROAM_SYNCH_FAILED, REASON_DRIVER_DISABLED, REASON_DRIVER_ENABLED, REASON_ROAM_STOP_ALL, REASON_DISCONNECTED, REASON_OS_REQUESTED_ROAMING_NOW,
	REASON_ROAM_SET_PRIMARY, REASON_SME_ISSUED, REASON_SUPPLICANT_INIT_ROAMING };
enum { REASON_CTX_INIT = 1, REASON_ROAM_SET_BLACKLIST_BSSID, REASON_ROAM_SET_SSID_ALLOWED, REASON_ROAM_SET_FAVORED_BSSID,
	REASON_ROAM_EXT_SCAN_PARAMS_CHANGED, REASON_ROAM_GOOD_RSSI_CHANGED };
enum { ROAM_SCAN_OFFLOAD_START, ROAM_SCAN_OFFLOAD_STOP, ROAM_SCAN_OFFLOAD_UPDATE_CFG, ROAM_SCAN_OFFLOAD_RESTART, ROAM_SCAN_OFFLOAD_ABORT_SCAN };
enum { ROAM_FILTER_OP_BITMAP_BLACK_LIST = 1, ROAM_FILTER_OP_BITMAP_WHITE_LIST = 2, ROAM_FILTER_OP_BITMAP_PREFER_BSSID = 4,
	ROAM_FILTER_OP_BITMAP_LCA_DISALLOW = 8, ROAM_FILTER_OP_BITMAP_RSSI_REJECTION_OCE = 16 };
#define MAX_BSSID_FAVORED 16
#define MAX_SSID_ALLOWED_LIST 4
struct wlan_ssid { int length; char ssid[32]; };
#define LISTS struct wlan_ssid ssid_allowed_list[4]; struct qdf_mac_addr bssid_favored[16]; uint8_t bssid_favored_factor[16];
struct rso_config_params { LISTS int num_ssid_allowed_list, num_bssid_favored, raise_rssi_thresh_5g, drop_rssi_thresh_5g, raise_factor_5g,
	drop_factor_5g, max_raise_rssi_5g, rssi_diff, alert_rssi_threshold, good_rssi_roam; };
""" + roam_filter + r"""
struct wlan_roam_scan_filter_params { int reason; struct roam_scan_filter_params filter_params; };
struct wlan_mlme_psoc_ext_obj { struct { struct { struct rso_config_params rso_user_config; int lfr3_disallow_duration, lfr3_rssi_channel_penalization,
	lfr3_num_disallowed_aps; } lfr; } cfg; };
static struct wlan_mlme_psoc_ext_obj mlme;
#define WLAN_MAX_VDEVS 6
enum QDF_OPMODE { QDF_STA_MODE, QDF_P2P_CLIENT_MODE };
enum roam_offload_state { WLAN_ROAM_DEINIT, WLAN_ROAM_INIT, WLAN_ROAM_RSO_ENABLED, WLAN_ROAM_RSO_STOPPED, WLAN_ROAMING_IN_PROG, WLAN_ROAM_SYNCH_IN_PROG, WLAN_MLO_ROAM_SYNCH_IN_PROG };
enum { CM_CONNECTED, CM_ROAMING, CM_DISCONNECTING, CM_DISCONNECTED };
/* the timer and the message which repeat a failed RSO start, they run in test-roam-start-retry.py. Here only events count, no timer is prepared */
typedef struct { void (*fn)(void *); void *arg; unsigned long at; bool armed, live; } qdf_timer_t;
struct scheduler_msg { void *bodyptr; QDF_STATUS (*callback)(struct scheduler_msg *), (*flush_callback)(struct scheduler_msg *); };
static unsigned long ticks; static int dead_timers, armings, queued; static bool queue_full; static struct scheduler_msg queue[8];
enum { QDF_TIMER_TYPE_SW, QDF_MODULE_ID_MLME, QDF_MODULE_ID_TARGET_IF };
#define qdf_timer_init(h, t, f, a, type) (*(t) = (qdf_timer_t){ f, a, 0, false, true })
#define qdf_timer_stop(t) ((t)->armed = false)
#define qdf_timer_free(t) ((t)->armed = (t)->live = false)
static inline void qdf_timer_mod(qdf_timer_t *t, int ms) { if (!t->live) { dead_timers++; return; } armings++; t->at = ticks + ms; t->armed = true; }
static inline QDF_STATUS scheduler_post_message(int a, int b, int c, struct scheduler_msg *m)
{ if (queue_full || queued == 8) return QDF_STATUS_E_FAILURE; queue[queued++] = *m; return QDF_STATUS_SUCCESS; }
static inline bool qdf_atomic_test_and_set_bit(int n, unsigned long *a) { bool old = *a >> n & 1; *a |= 1UL << n; return old; }
static inline void qdf_atomic_clear_bit(int n, unsigned long *a) { *a &= ~(1UL << n); }
struct rso_config { uint8_t rso_start_retries, rso_start_post_failures; unsigned long rso_start_queued; qdf_timer_t rso_start_timer; qdf_mutex_t cm_rso_lock; struct { struct { int num_chan; } specific_chan_info; } cfg_param; bool is_blacklist_deferred, is_roam_freqs_deferred, is_rso_start_failed; uint8_t failed_start_reason; };
/* the channel list which goes the same way has its own test, test-roam-scan-channel-command.py */
struct wlan_roam_scan_channel_list { int vdev_id, chan_cache_type; }; enum { CHANNEL_LIST_STATIC = 1 };
#define wlan_reg_set_chan_list_pending(p) ((void)0)
#define wlan_cm_tgt_send_roam_freqs(p, v, c) ((void)(c), QDF_STATUS_SUCCESS)
struct wlan_objmgr_vdev { int id, cm, refs; enum QDF_OPMODE mode; enum roam_offload_state state; bool exists; struct rso_config rso;
	struct qdf_mac_addr bl[MAX_BSSID_AVOID_LIST]; int bl_n, filters;
	struct reject_ap_config_params rssi[MAX_RSSI_AVOID_BSSID_LIST]; int rssi_n; bool fw_on; };	/* the roam filter of the firmware, filters: commands for it, fw_on: it roams */
static struct wlan_objmgr_vdev vdevs[WLAN_MAX_VDEVS];
struct cm_roam_values_copy { int uint_value; };
#define COMMON int wlan_roam_rt_stats_config, wlan_roam_ho_delay_config, wlan_exclude_rm_partial_scan_freq, wlan_roam_full_scan_6ghz_on_disc, \
	wlan_roam_rssi_diff_6ghz, wlan_roam_rssi_delta_6ghz_to_non_6ghz; struct { uint32_t trigger_bitmap; } roam_triggers; struct { bool enable; } idle_params; \
	struct { int empty_scan_refresh_period; } scan_period_params; struct { int vdev_id; } rssi_change_params, rso_chan_info; struct mode_config rso_config; \
	struct wlan_roam_scan_filter_params scan_filter_params;
struct mode_config { int vdev_id; bool is_rso_stop; struct { int roam_scan_mode; } rso_mode_info; };
struct wlan_roam_start_config { COMMON };
struct wlan_roam_stop_config { struct { int vdev_id; } btm_config, disconnect_params, idle_params, rssi_params, roam_11k_params;
	struct { int vdev_id; uint32_t trigger_bitmap, roam_scan_scheme_bitmap; } roam_triggers; struct mode_config rso_config; int reason, middle_of_roaming;
	bool send_rso_stop_resp, start_rso_stop_timer; struct wlan_roam_scan_filter_params scan_filter_params; };
struct wlan_roam_update_config { COMMON };
#define mlme_get_psoc_ext_obj(p) (&mlme)

static struct wlan_objmgr_psoc psoc;
static struct wlan_objmgr_pdev pdev = { .psoc = &psoc };
static struct blm_pdev_priv_obj ctx;
static struct blm_psoc_priv_obj cfg;
static qdf_time_t now;
static bool recovering, fw_down, no_pdev, need_rso_lock; static int filter_sends, fail_filter, recoveries;
bool qdf_is_recovering(void) { return recovering; }
#define qdf_is_fw_down() fw_down
static int allocs, fail_alloc, sends, fail_send, locks, event_at;
struct blm_pdev_priv_obj *blm_get_pdev_obj(struct wlan_objmgr_pdev *p) { return &ctx; }
struct blm_psoc_priv_obj *blm_get_psoc_obj(struct wlan_objmgr_psoc *p) { return &cfg; }
struct wlan_objmgr_pdev *wlan_objmgr_get_pdev_by_id(struct wlan_objmgr_psoc *p, int i, int r) { return no_pdev ? NULL : &pdev; }
void *qdf_mem_malloc(size_t n) { return ++allocs == fail_alloc ? NULL : calloc(1, n); }
qdf_time_t qdf_mc_timer_get_system_time(void) { return now; }
""" + qdf + r"""
struct nlattr { uint16_t nla_len, nla_type; };
#define nla_data(a) ((void *)((char *)(a) + 4))
#define nla_len(a) ((a)->nla_len - 4)
#define nla_get_u32(a) (*(uint32_t *)nla_data(a))
#define nla_get_s32(a) (*(int32_t *)nla_data(a))
#define nla_memcpy(d, a, n) memcpy(d, nla_data(a), n)
#define nla_step(a) (((a)->nla_len + 3) & ~3)
#define nla_for_each_nested(p, n, r) for (p = nla_data(n), r = nla_len(n); r >= 4 && p->nla_len >= 4 && p->nla_len <= r; r -= nla_step(p), p = (void *)((char *)p + nla_step(p)))
struct nla_policy { int x; };
static const struct nla_policy wlan_hdd_set_roam_param_policy[1];
static int wlan_cfg80211_nla_parse(struct nlattr **tb, int max, const void *d, int len, const struct nla_policy *p)
{
	const struct nlattr *a;
	memset(tb, 0, sizeof(*tb) * (max + 1));
	for (a = d; len >= 4 && a->nla_len >= 4 && a->nla_len <= len; len -= nla_step(a), a = (void *)((char *)a + nla_step(a)))
		if (a->nla_type <= max) tb[a->nla_type] = (struct nlattr *)a;
	return 0;
}
typedef void *mac_handle_t;
struct hdd_context { struct wlan_objmgr_pdev *pdev; mac_handle_t mac_handle; struct wlan_objmgr_psoc *psoc; };
int qdf_status_to_os_return(QDF_STATUS s)
{ return s == QDF_STATUS_SUCCESS ? 0 : s == QDF_STATUS_E_NOMEM ? -ENOMEM : s == QDF_STATUS_E_NOSPC ? -ENOSPC : s == QDF_STATUS_E_INVAL ? -EINVAL : -EPERM; }
#define other(...) (0)
#define hdd_set_white_list other
#define hdd_set_bssid_prefs other
#define hdd_set_roam_with_control_config other
#define hdd_clear_roam_control_config other
#define hdd_get_roam_control_config other
struct mac_context { struct wlan_objmgr_psoc *psoc; struct wlan_objmgr_pdev *pdev; int sme; struct { struct { int rssi_boost_threshold_5g, rssi_penalize_threshold_5g,
	rssi_boost_factor_5g, rssi_penalize_factor_5g, max_rssi_boost_5g; bool enable_5g_band_pref; } lfr; } *mlme_cfg; };
#define MAC_CONTEXT(h) ((struct mac_context *)(h))
#define sme_acquire_global_lock(l) (++*(l) == 1 ? QDF_STATUS_SUCCESS : QDF_STATUS_E_FAILURE)
#define sme_release_global_lock(l) (--*(l))
#define mlme_err mlme_debug
#define mlme_info mlme_debug
#define target_if_err mlme_debug
#define target_if_debug mlme_debug
#define BIT(n) (1U << (n))
#define ROAM_TRIGGER_REASON_IDLE 3
typedef int *wmi_unified_t;
static int wmi, off; static void *none;
static struct wlan_objmgr_vdev *get_vdev(int id) { if (id >= WLAN_MAX_VDEVS || !vdevs[id].exists) return NULL; vdevs[id].refs++; return &vdevs[id]; }
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, id, r) get_vdev(id)
#define wlan_objmgr_get_vdev_by_id_from_pdev(p, id, r) get_vdev(id)
#define wlan_objmgr_vdev_release_ref(v, r) ((v)->refs--)
#define wlan_objmgr_vdev_try_get_ref(v, r) ((v)->exists ? ((v)->refs++, QDF_STATUS_SUCCESS) : QDF_STATUS_E_FAILURE)
#define wlan_vdev_get_id(v) ((v)->id)
static struct wlan_objmgr_pdev *the_pdev(void) { return &pdev; }
static struct wlan_objmgr_psoc *the_psoc(void) { return &psoc; }
#define wlan_vdev_get_pdev(v) the_pdev()
#define wlan_vdev_get_psoc(v) the_psoc()
#define wlan_vdev_mlme_get_opmode(v) ((v)->mode)
#define wlan_cm_get_rso_config(v) (&(v)->rso)
#define cm_is_vdev_connected(v) ((v)->cm == CM_CONNECTED)
#define cm_is_vdev_active(v) ((v)->cm == CM_CONNECTED || (v)->cm == CM_ROAMING)
#define cm_is_vdev_disconnecting(v) ((v)->cm == CM_DISCONNECTING)
#define cm_is_vdev_disconnected(v) ((v)->cm == CM_DISCONNECTED)
#define target_if_is_vdev_valid(id) ((id) < WLAN_MAX_VDEVS)
#define target_if_cm_roam_get_wmi_handle_from_vdev(v) (&wmi)
enum roam_offload_state mlme_get_roam_state(struct wlan_objmgr_psoc *p, uint8_t id);
#define mlme_set_roam_state(p, id, s) (vdevs[id].state = (s))
#define wlan_mlme_get_roam_scan_offload_enabled(p, b) (*(b) = true)
#define wlan_mlme_get_bss_load_enabled(p, b) (*(b) = false)
#define wlan_cm_roam_cfg_get_value(p, id, w, t) ((t)->uint_value = 0)
#define cm_is_adaptive_11r_roam_supported(...) true
#define cm_akm_roam_allowed(...) QDF_STATUS_SUCCESS
#define wlan_vdev_mlme_get_is_mlo_link(...) false
#define wlan_mlme_is_pmk_set_deferred(...) false
#define wmi_service_enabled(...) false
#define wlan_mlme_defer_pmk_set_in_roaming(...) do { } while (0)
enum { PM_P2P_CLIENT_MODE, PM_P2P_GO_MODE, PM_NDI_MODE, ROAM_RSSI_DIFF_6GHZ, ROAM_RSSI_DELTA_6GHZ_TO_NON_6GHZ, ROAM_RT_STATS_ENABLE };
""" + OTHERS + states + r"""
QDF_STATUS wmi_unified_roam_scan_filter_cmd(wmi_unified_t h, struct roam_scan_filter_params *f);
struct wlan_cm_roam_tx_ops { QDF_STATUS (*send_roam_start_req)(struct wlan_objmgr_vdev *, struct wlan_roam_start_config *);
	QDF_STATUS (*send_roam_update_config)(struct wlan_objmgr_vdev *, struct wlan_roam_update_config *);
	QDF_STATUS (*send_roam_stop_offload)(struct wlan_objmgr_vdev *, struct wlan_roam_stop_config *); };
static struct wlan_cm_roam_tx_ops tx_ops;
#define wlan_cm_roam_get_tx_ops_from_vdev(v) (&tx_ops)
QDF_STATUS cm_roam_state_change(struct wlan_objmgr_pdev *pdev, uint8_t vdev_id, enum roam_offload_state state, uint8_t reason, bool *resp, bool timer);
#define wlan_cm_roam_state_change(p, id, s, r) cm_roam_state_change(p, id, s, r, NULL, false)
#define cm_roam_switch_to_init(p, id, ...) (vdevs[id].state = WLAN_ROAM_INIT, QDF_STATUS_SUCCESS)
QDF_STATUS cm_roam_acquire_lock(struct wlan_objmgr_vdev *vdev);
QDF_STATUS cm_roam_release_lock(struct wlan_objmgr_vdev *vdev);
typedef int wlan_cm_id; enum { CM_ID_INVALID };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; }; struct cm_roam_req { wlan_cm_id cm_id; };
static struct cnx_mgr cnx[WLAN_MAX_VDEVS];
#define cm_get_cm_ctx(v) (cnx[(v)->id].vdev = (v), &cnx[(v)->id])
#define cm_get_first_roam_command(v) ((struct cm_roam_req *)none)
#define cm_abort_fw_roam(c, id) ((c)->vdev->cm = CM_CONNECTED)
#define ucfg_pmo_resume_all_components(p, t) ucfg_blm_resume_handler(p, NULL)
#define wlan_hdd_validate_context(c) (recovering ? -EAGAIN : 0)
#define cds_trigger_recovery(r) (recoveries++)
void wlan_cm_roam_resume_blacklist(struct wlan_objmgr_psoc *psoc);
void cm_roam_resume_blacklist(struct wlan_objmgr_psoc *psoc);
QDF_STATUS cm_roam_stop_req(struct wlan_objmgr_psoc *psoc, uint8_t vdev_id, uint8_t reason, bool *send_resp, bool start_timer);
/* every command to the firmware is counted, those from fail_from to fail_to fail */
static int cmds, fail_from, fail_to; static bool p2p, sup_off, bitmap;
static QDF_STATUS fw_command(void) { cmds++; return cmds >= fail_from && cmds <= fail_to ? QDF_STATUS_E_IO : QDF_STATUS_SUCCESS; }
static QDF_STATUS fw_mode(int id, bool stop) { QDF_STATUS s = fw_command(); if (!s) vdevs[id].fw_on = !stop; return s; }
#define target_if_cm_roam_scan_offload_mode(h, c) fw_mode((c)->vdev_id, (c)->is_rso_stop)
#define target_if_cm_roam_scan_offload_rssi_thresh(...) fw_command()
#define target_if_cm_roam_scan_btm_offload(...) fw_command()
#define cm_roam_scan_offload_fill_rso_configs(p, v, r, c, ch, command, reason) ((c)->vdev_id = (v)->id, (c)->is_rso_stop = (command) == ROAM_SCAN_OFFLOAD_STOP)
#define target_if_start_rso_stop_timer(v) QDF_STATUS_E_NOSUPPORT
#define WMI_ROAM_SCAN_MODE_NONE 0
#define fallthrough __attribute__((__fallthrough__))
#define cfg_p2p_is_roam_config_disabled(p) p2p
#define policy_mgr_mode_specific_connection_count(...) 1
#define mlme_get_supplicant_disabled_roaming(p, id) sup_off
#define mlme_get_operations_bitmap(p, id) bitmap
#define wlan_cm_host_roam_in_progress(p, id) false
#define wlan_cm_roaming_in_progress(p, id) (vdevs[id].cm == CM_ROAMING)
#define cm_is_vdevid_active(p, id) cm_is_vdev_active(&vdevs[id])
#define wlan_vdev_is_up(v) (cm_is_vdev_active(v) ? QDF_STATUS_SUCCESS : QDF_STATUS_E_FAILURE)
#define cm_handle_mlo_rso_state_change(...) QDF_STATUS_SUCCESS
#define cm_roam_init_req(...) QDF_STATUS_SUCCESS
#define mlme_clear_operations_bitmap(...) do { } while (0)
#define wlan_cm_roam_activate_pcl_per_vdev(...) do { } while (0)
#define wlan_cm_enable_roaming_on_connected_sta(...) do { } while (0)
/* the end of a roam */
enum { ROAM_AUTH_STATUS_CONNECTED, ROAM_AUTH_STATUS_AUTHENTICATED };
enum { CM_ROAM_DISCONNECT, REASON_OPER_CHANNEL_BAND_CHANGE };
struct roam_offload_synch_ind { int chan_freq, rssi, auth_status, pmk_len, roamed_vdev_id; uint8_t pmk[1]; bool hw_mode_trans_present;
	struct { int old_hw_mode_index, new_hw_mode_index, num_vdev_mac_entries, vdev_mac_map; } hw_mode_trans_ind; };
#define wlan_reg_is_disable_for_freq(...) false
#define mlo_disconnect other
#define policy_mgr_update_connection_info other
#define policy_mgr_hw_mode_transition_cb other
#define cm_check_and_set_sae_single_pmk_cap other
#define cm_csr_send_set_ie other
#define ucfg_pkt_capture_get_pktcap_mode other
#define ucfg_pkt_capture_record_channel other
#define WLAN_REG_IS_24GHZ_CH_FREQ(f) ((f) < 5000)
#define wlan_cm_set_disable_hi_rssi other
#define policy_mgr_check_n_start_opportunistic_timer other
#define wlan_cm_handle_sta_sta_roaming_enablement other
#define wlan_vdev_mlme_is_mlo_link_vdev(...) false
#define policy_mgr_check_concurrent_intf_and_restart_sap other
/* the abort event of the firmware */
enum cm_roam_notif { CM_ROAM_NOTIF_ROAM_START = 1, CM_ROAM_NOTIF_ROAM_ABORT };
enum sir_roam_op_code { SIR_ROAMING_START, SIR_ROAMING_ABORT };
struct wma_handle { struct wlan_objmgr_psoc *psoc; void *mac_context; int (*pe_roam_synch_cb)(void *, int, struct roam_offload_synch_ind *, int, enum sir_roam_op_code); };
typedef struct wma_handle *tp_wma_handle;
#define lim_sae_auth_cleanup_retry other
#define wma_debug mlme_debug
#define cm_fw_roam_start_req(p, id) cm_roam_state_change(&pdev, id, WLAN_ROAMING_IN_PROG, 0, NULL, false)
QDF_STATUS cm_roam_send_deferred_blacklist(struct wlan_objmgr_psoc *psoc, struct wlan_objmgr_vdev *vdev);
"""
END = r"""
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL " __VA_ARGS__); puts(""); exit(1); } } while (0)
struct db { int n; struct blm_reject_ap e[64]; };
static struct reject_ap_config_params fw[64]; static int fw_n;	/* the list which the firmware uses */
#define filter (vdevs[3].bl)	/* its roam filter for the station of the command */
#define filter_n (vdevs[3].bl_n)
static struct db was; static struct reject_ap_config_params fw_was[64]; static int fw_was_n;
static int want[64], want_n; static bool watching, bad; static const char *step = "";

static struct qdf_mac_addr mac(int i) { return (struct qdf_mac_addr) { { 2, 0x31, 0x62, 0x93, 0xc4, i } }; }
static struct db snap(void)
{
	struct db d = { 0 };
	for (qdf_list_node_t *p = ctx.reject_ap_list.anchor.next; p != &ctx.reject_ap_list.anchor; p = p->next) {
		d.e[d.n] = *qdf_container_of(p, struct blm_reject_ap, node); memset(&d.e[d.n].node, 0, sizeof(d.e[0].node)); d.n++;
	}
	CHECK(d.n == (int)ctx.reject_ap_list.count && d.n <= MAX_BAD_AP_LIST_SIZE, "the list counts %d entries and has %d", (int)ctx.reject_ap_list.count, d.n);
	return d;
}
static struct blm_reject_ap *find(struct db *d, int i)
{ struct qdf_mac_addr m = mac(i); for (int k = 0; k < d->n; k++) if (!memcmp(&d->e[k].bssid, &m, 6)) return &d->e[k]; return NULL; }
static int fw_type(int i, int type)
{ struct qdf_mac_addr m = mac(i); int n = 0; for (int k = 0; k < fw_n; k++) n += !memcmp(&fw[k].bssid, &m, 6) && (int)fw[k].reject_ap_type == type; return n; }
static bool is_new(void)	/* the userspace blacklist is the requested one */
{
	struct db d = snap(); int n = 0;
	for (int k = 0; k < d.n; k++) n += d.e[k].userspace_blacklist;
	for (int k = 0; k < want_n; k++) { struct blm_reject_ap *e = find(&d, want[k]); if (!e || !e->userspace_blacklist) return false; }
	return n == want_n;
}
static bool fw_is_new(void)
{
	int n = 0;
	for (int k = 0; k < fw_n; k++) n += fw[k].reject_ap_type == USERSPACE_BLACKLIST_TYPE;
	for (int k = 0; k < want_n; k++) if (fw_type(want[k], USERSPACE_BLACKLIST_TYPE) != 1) return false;
	return n == want_n;
}
static bool is_old(void)
{ struct db d = snap(); if (event_at) return !is_new(); return d.n == was.n && !memcmp(d.e, was.e, sizeof(d.e[0]) * d.n); }
static bool fw_is_old(void) { return event_at ? !fw_is_new() : fw_n == fw_was_n && !memcmp(fw, fw_was, sizeof(fw[0]) * fw_n); }
static void driver_event(int i, enum blm_reject_ap_type t, enum blm_reject_ap_reason r)
{
	struct reject_ap_info a = { .bssid = mac(i), .reject_ap_type = t, .reject_reason = r, .source = ADDED_BY_DRIVER };
	if (t == DRIVER_RSSI_REJECT_TYPE) { a.rssi_reject_params.retry_delay = 60000; a.rssi_reject_params.expected_rssi = -60; }
	int f = fail_alloc; fail_alloc = 0; CHECK(!blm_add_bssid_to_reject_list(&pdev, &a), "an event of the driver is not added"); fail_alloc = f;
}
QDF_STATUS qdf_mutex_acquire(qdf_mutex_t *l)
{
	if (l != &ctx.reject_ap_list_lock) { l->depth++; return QDF_STATUS_SUCCESS; }	/* an RSO lock is recursive */
	if (!l->depth && watching && ++locks == event_at) { watching = false; driver_event(77, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE); watching = true; }
	l->depth++; return QDF_STATUS_SUCCESS;
}
QDF_STATUS qdf_mutex_release(qdf_mutex_t *l)
{
	CHECK(l->depth > 0, "lock is released twice");
	if (l != &ctx.reject_ap_list_lock) { l->depth--; return QDF_STATUS_SUCCESS; }
	if (!--l->depth && watching && !is_old() && !is_new()) { bad = true; step = "a reader can see a list which is neither the old nor the new one"; }
	return QDF_STATUS_SUCCESS;
}
QDF_STATUS tgt_blm_send_reject_list_to_fw(struct wlan_objmgr_pdev *p, struct reject_ap_params *r)
{
	int order[] = { [USERSPACE_BLACKLIST_TYPE] = 0, [DRIVER_BLACKLIST_TYPE] = 1, [DRIVER_RSSI_REJECT_TYPE] = 2, [USERSPACE_AVOID_TYPE] = 3, [DRIVER_AVOID_TYPE] = 4 };
	CHECK(ctx.reject_ap_list_lock.depth, "the list is sent without the lock");
	CHECK(!cfg.is_suspended, "a command is sent while suspended");
	CHECK(r->num_of_reject_bssid <= PDEV_MAX_NUM_BSSID_DISALLOW_LIST, "%d entries for the firmware", r->num_of_reject_bssid);
	for (int i = 1; i < r->num_of_reject_bssid; i++)
		CHECK(order[r->bssid_list[i - 1].reject_ap_type] <= order[r->bssid_list[i].reject_ap_type], "the order of the firmware list");
	if (++sends == fail_send) return QDF_STATUS_E_IO;
	fw_n = r->num_of_reject_bssid; memcpy(fw, r->bssid_list, sizeof(fw[0]) * fw_n);
	if (watching && !fw_is_old() && !fw_is_new()) { bad = true; step = "the firmware gets a list which is neither the old nor the new one"; }
	return QDF_STATUS_SUCCESS;
}
enum roam_offload_state mlme_get_roam_state(struct wlan_objmgr_psoc *p, uint8_t id)
{ CHECK(!need_rso_lock || vdevs[id].rso.cm_rso_lock.depth, "vdev %d: the roam state is read without the lock which keeps it", id); return vdevs[id].state; }
QDF_STATUS wmi_unified_roam_scan_filter_cmd(wmi_unified_t h, struct roam_scan_filter_params *f)
{
	return send_roam_scan_filter_cmd_tlv(h, f);
}
static const void *take_tlv(const uint8_t **cursor, const uint8_t *end, uint32_t tag, size_t size)
{
	uint32_t header;
	CHECK(end - *cursor >= sizeof(header), "truncated WMI TLV header");
	memcpy(&header, *cursor, sizeof(header));
	*cursor += sizeof(header);
	CHECK(WMITLV_GET_TLVTAG(header) == tag && WMITLV_GET_TLVLEN(header) == size &&
	      size <= (size_t)(end - *cursor), "invalid WMI TLV tag %u, length %u, expected tag %u, length %zu",
	      WMITLV_GET_TLVTAG(header), WMITLV_GET_TLVLEN(header), tag, size);
	const void *payload = *cursor;
	*cursor += size;
	return payload;
}
static QDF_STATUS wmi_unified_cmd_send(wmi_unified_t h, wmi_buf_t buf, uint32_t len, uint32_t cmd)
{
	const uint8_t *cursor = buf, *end = buf + len;
	const wmi_roam_filter_fixed_param *f = (const void *)buf;
	CHECK(cmd == WMI_ROAM_FILTER_CMDID, "unexpected WMI command %u", cmd);
	take_tlv(&cursor, end, WMITLV_TAG_STRUC_wmi_roam_filter_fixed_param, WMITLV_GET_STRUCT_TLVLEN(wmi_roam_filter_fixed_param));
	CHECK(f->vdev_id < WLAN_MAX_VDEVS, "invalid WMI vdev %u", f->vdev_id);
	struct wlan_objmgr_vdev *v = &vdevs[f->vdev_id];
	CHECK(v->exists && v->mode == QDF_STA_MODE, "a roam filter for vdev %u", f->vdev_id);
	CHECK(!ctx.reject_ap_list_lock.depth, "the roam filter is sent with the lock of the list");
	CHECK(f->num_bssid_black_list <= MAX_BSSID_AVOID_LIST && f->num_rssi_rejection_ap <= MAX_RSSI_AVOID_BSSID_LIST,
	      "WMI vdev %u exceeds filter capacities, hard %u, RSSI %u",
	      f->vdev_id, f->num_bssid_black_list, f->num_rssi_rejection_ap);
	const wmi_mac_addr *hard = take_tlv(&cursor, end, WMITLV_TAG_ARRAY_FIXED_STRUC, f->num_bssid_black_list * sizeof(*hard));
	take_tlv(&cursor, end, WMITLV_TAG_ARRAY_FIXED_STRUC, f->num_ssid_white_list * sizeof(wmi_ssid));
	take_tlv(&cursor, end, WMITLV_TAG_ARRAY_FIXED_STRUC, f->num_bssid_preferred_list * sizeof(wmi_mac_addr));
	take_tlv(&cursor, end, WMITLV_TAG_ARRAY_UINT32, f->num_bssid_preferred_list * sizeof(uint32_t));
	take_tlv(&cursor, end, WMITLV_TAG_ARRAY_STRUC, (f->op_bitmap & ROAM_FILTER_OP_BITMAP_LCA_DISALLOW) ?
		 sizeof(wmi_roam_lca_disallow_config_tlv_param) : 0);
	const wmi_roam_rssi_rejection_oce_config_param *rssi =
		take_tlv(&cursor, end, WMITLV_TAG_ARRAY_STRUC, f->num_rssi_rejection_ap * sizeof(*rssi));
	CHECK(cursor == end, "unexpected trailing data in WMI roam filter");
	v->filters++;
	QDF_STATUS sent = fw_command();
	if (++filter_sends == fail_filter || sent)
		return QDF_STATUS_E_IO;
	if (f->op_bitmap & ROAM_FILTER_OP_BITMAP_BLACK_LIST) {
		v->bl_n = f->num_bssid_black_list;
		memset(v->bl, 0, sizeof(v->bl));
		for (int i = 0; i < v->bl_n; i++)
			WMI_MAC_ADDR_TO_CHAR_ARRAY(&hard[i], v->bl[i].bytes);
	}
	if (f->op_bitmap & ROAM_FILTER_OP_BITMAP_RSSI_REJECTION_OCE) {
		v->rssi_n = f->num_rssi_rejection_ap;
		for (int i = 0; i < v->rssi_n; i++) {
			CHECK(WMITLV_GET_TLVTAG(rssi[i].tlv_header) == WMITLV_TAG_STRUC_wmi_roam_rssi_rejection_oce_config_param &&
			      WMITLV_GET_TLVLEN(rssi[i].tlv_header) == WMITLV_GET_STRUCT_TLVLEN(wmi_roam_rssi_rejection_oce_config_param),
			      "invalid WMI RSSI rejection element");
			WMI_MAC_ADDR_TO_CHAR_ARRAY(&rssi[i].bssid, v->rssi[i].bssid.bytes);
			v->rssi[i].expected_rssi = rssi[i].requested_rssi;
			v->rssi[i].reject_duration = rssi[i].remaining_disallow_duration;
		}
	}
	free(buf);
	return QDF_STATUS_SUCCESS;
}
static int compared;	/* roam filters which were compared with the list */
static bool filter_is_new(int id)
{
	const struct wlan_objmgr_vdev *v = &vdevs[id];
	compared++;
	if (v->bl_n != want_n)
		return false;
	for (int i = 0; i < want_n; i++) {
		struct qdf_mac_addr expected = mac(want[i]);
		int matches = 0;
		for (int k = 0; k < v->bl_n; k++)
			matches += !memcmp(&v->bl[k], &expected, sizeof(expected));
		if (matches != 1)
			return false;
	}
	return true;
}
static void connect(int id, int reason)
{ vdevs[id].cm = CM_CONNECTED; CHECK(!cm_roam_state_change(&pdev, id, WLAN_ROAM_RSO_ENABLED, reason, NULL, false) && vdevs[id].state == WLAN_ROAM_RSO_ENABLED, "RSO start of vdev %d", id); }

/* the vendor command: count, black BSSIDs, BSSIDs with the hint; a negative BSSID is one without an address, 0 the zero address */
static int command(int count, const int *black, int nb, const int *avoid, int na)
{
	char b[4096] __attribute__((aligned(8))) = { 0 }; struct nlattr *a = (void *)b, *list, *one; struct rso_config_params rso = { 0 };
	static typeof(*((struct mac_context *)0)->mlme_cfg) mlme_cfg; struct mac_context mac_ctx = { &psoc, &pdev, 0, &mlme_cfg }; struct hdd_context hdd = { &pdev, &mac_ctx, &psoc };
#define PUT(t, p, n) do { a->nla_type = t; a->nla_len = 4 + (n); if (n) memcpy(nla_data(a), p, n); a = (void *)((char *)a + nla_step(a)); } while (0)
	uint32_t v = QCA_WLAN_VENDOR_ROAMING_SUBCMD_SET_BLACKLIST_BSSID;
	PUT(QCA_WLAN_VENDOR_ATTR_ROAMING_SUBCMD, &v, 4); v = 1; PUT(QCA_WLAN_VENDOR_ATTR_ROAMING_REQ_ID, &v, 4);
	v = count; PUT(PARAMS_NUM_BSSID, &v, 4);
	list = a; a->nla_type = PARAM_BSSID_PARAMS; a = nla_data(a);
	for (int i = 0; i < nb + na; i++) {
		int m = i < na ? avoid[i] : black[i - na]; struct qdf_mac_addr h = mac(m); if (!m) memset(&h, 0, 6);
		one = a; a->nla_type = 1; a = nla_data(a);
		if (m >= 0) PUT(PARAM_SET_BSSID, &h, 6);
		if (i < na) PUT(PARAM_SET_BSSID_HINT, "", 0);
		one->nla_len = (char *)a - (char *)one;
	}
	list->nla_len = (char *)a - (char *)list;
	int rc = hdd_set_ext_roam_params(&hdd, b, (char *)a - b, 3, &rso);
	CHECK(!mac_ctx.sme, "the lock of SME is kept"); for (int i = 0; i < WLAN_MAX_VDEVS; i++) CHECK(!vdevs[i].refs && !vdevs[i].rso.cm_rso_lock.depth, "vdev %d: a reference or a lock is kept", i);
	return rc;
}
static void reset(void)
{
	watching = recovering = no_pdev = need_rso_lock = false; fail_alloc = fail_send = event_at = fail_filter = recoveries = cmds = fail_from = fail_to = 0; p2p = sup_off = bitmap = false; memset(vdevs, 0, sizeof(vdevs));
	tx_ops = (struct wlan_cm_roam_tx_ops) { target_if_cm_roam_send_start, target_if_cm_roam_send_update_config, target_if_cm_roam_send_stop };
	for (int i = 3; i < 6; i++) vdevs[i] = (struct wlan_objmgr_vdev) { .id = i, .exists = true, .mode = i == 5 ? QDF_P2P_CLIENT_MODE : QDF_STA_MODE, .state = i == 5 ? WLAN_ROAM_DEINIT : WLAN_ROAM_RSO_ENABLED, .fw_on = i != 5 };
	if (ctx.reject_ap_list.anchor.next) blm_flush_reject_ap_list(&ctx); else qdf_list_create(&ctx.reject_ap_list, MAX_BAD_AP_LIST_SIZE);
	memset(&cfg, 0, sizeof(cfg)); cfg.blm_cfg = (struct blm_config) { 5, 10, 30, 3, 5 };
	now = 1000000; fw_n = filter_n = 0; bad = false; want_n = 0;
}
/* 1: poor signal, 2: driver avoid and in the old blacklist, 3: monitor, 4: earlier hint, 5: driver blacklist, 40..: old blacklist */
static void prepare(int old)
{
	int black[16]; reset();
	driver_event(3, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE); now += 5 * 60000 + 1;
	driver_event(1, DRIVER_RSSI_REJECT_TYPE, REASON_ASSOC_REJECT_OCE); driver_event(2, DRIVER_AVOID_TYPE, REASON_STA_KICKOUT);
	for (int i = 0; i < 3; i++) driver_event(5, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE);
	int hint = 4;
	for (int i = 0; i < old; i++) black[i] = i ? 40 + i : 2;
	CHECK(!command(old + 1, black, old, &hint, 1), "the first list is refused");
}
static void start(const int *n, int c)
{ now += 5; was = snap(); fw_was_n = fw_n; memcpy(fw_was, fw, sizeof(fw)); want_n = c; memcpy(want, n, sizeof(int) * c); allocs = sends = locks = filter_sends = 0; watching = true; }
static bool kept(void)
{
	struct db d = snap(); struct blm_reject_ap *e;
	return (e = find(&d, 1)) && e->rssi_reject_list && e->rssi_reject_params.retry_delay == 60000 && (e = find(&d, 2)) && e->driver_avoidlist &&
	       (e = find(&d, 3)) && e->driver_monitorlist && e->bad_bssid_counter == 1 && (e = find(&d, 4)) && e->userspace_avoidlist &&
	       (e = find(&d, 5)) && e->driver_blacklist;
}
static void unchanged(int rc, const char *what, int n, int at)
{
	struct qdf_mac_addr f[16]; (void)f;
	CHECK(rc, "%s, %d BSSIDs, failure %d: success is reported", what, n, at);
	CHECK(is_old(), "%s, %d BSSIDs, failure %d: the old list of the driver is gone", what, n, at);
	CHECK(fw_is_old(), "%s, %d BSSIDs, failure %d: the old list of the firmware is gone", what, n, at);
}
static void replaced(int rc, const char *what, int n)
{
	CHECK(!rc, "%s, %d BSSIDs: error %d", what, n, rc);
	CHECK(is_new(), "%s, %d BSSIDs: the list of the driver is not the requested one", what, n);
	CHECK(cfg.is_suspended || fw_is_new(), "%s, %d BSSIDs: the list of the firmware is not the requested one", what, n);
}
static void list(void)
{
	int n[64], sizes[] = { 0, 1, 2, 16, 17 }, rc, at, behind = 0; setbuf(stdout, NULL);
	for (int i = 0; i < 64; i++) n[i] = 10 + i;

	for (int s = 0; s < 5; s++) for (int old = 1; old < 16; old += 14) for (int kind = 0; kind < 2; kind++) {
		int c = sizes[s]; const char *what = kind ? "firmware command fails" : "allocation fails";
		for (at = 1; ; at++) {
			struct qdf_mac_addr f[16]; int fn;
			prepare(old); start(n, c); memcpy(f, filter, sizeof(f)); fn = filter_n;
			if (kind) fail_send = at; else fail_alloc = at;
			rc = command(c, n, c, NULL, 0); watching = false;
			CHECK(!bad, "%s, %d BSSIDs, failure %d: %s", what, c, at, step);
			if ((kind ? sends : allocs) < at) break;	/* nothing failed any more */
			if (rc && is_new() && fw_is_new() && !is_old()) {	/* the list is new, a roam filter is old: the next connection ends it */
				CHECK(!kind && (!filter_is_new(3) || !filter_is_new(4)), "%s, %d BSSIDs, failure %d: an error, but nothing is missing", what, c, at); behind++;
				for (int i = 3; i < 5; i++) { cm_roam_state_change(&pdev, i, WLAN_ROAM_RSO_STOPPED, 0, NULL, false); connect(i, REASON_CONNECT); CHECK(filter_is_new(i), "vdev %d: the RSO start does not send the list", i); }
				continue;
			}
			if (rc) { unchanged(rc, what, c, at); CHECK(fn == filter_n && !memcmp(f, filter, sizeof(f)), "%s: the roam filter changed", what); continue; }
			replaced(rc, what, c);
			CHECK(0, "%s, %d BSSIDs, failure %d: success is reported", what, c, at);
		}
		if (c > 16) { unchanged(rc, "too many", c, 0); CHECK(rc == -EINVAL, "error %d", rc); continue; }
		replaced(rc, "no failure", c); CHECK(kept(), "%d BSSIDs: what the driver knows is lost", c);
		CHECK(filter_is_new(3) && filter_is_new(4), "%d BSSIDs: a roam filter is not the new one", c);
		CHECK(at > (kind ? 1 : c + 5), "%d BSSIDs: only %d failures tried", c, at - 1);
	}
	CHECK(behind == 2 * 2 * 4, "%d failures behind the swap", behind);	/* two stations, two old lists, four sizes */
	for (at = 1; at < 4; at++) { prepare(1); start(n, 1); fail_alloc = at; rc = command(1, n, 1, NULL, 0); watching = false; CHECK(rc == -ENOMEM, "no memory, failure %d: error %d", at, rc); }
	puts("ok   replacement allocation and pdev send failures: 0, 1, 2, 16 and 17 BSSIDs");

	/* refused input: a good BSSID or a hint before the bad one must not be left behind */
	for (int c = 0; c < 4; c++) {
		int black[] = { 10, c == 0 ? -1 : c == 1 ? 0 : 11 }, avoid[] = { 12, c == 2 ? -1 : c == 3 ? 0 : 13 };
		prepare(3); start(black, 2); rc = command(4, black, 2, avoid, 2); watching = false;
		unchanged(rc, "bad BSSID", 4, c); CHECK(!bad, "bad BSSID: %s", step);
	}
	/* a BSSID twice, also one which the driver knows; a hint twice is one report; hint and blacklist */
	{ int black[] = { 10, 1, 10, 1, 14 }, avoid[] = { 13, 13, 13, 14 }, w[] = { 10, 1, 14 }; struct db d; struct blm_reject_ap *e;
	  prepare(3); start(w, 3); rc = command(9, black, 5, avoid, 4); watching = false; replaced(rc, "duplicates", 9); CHECK(!bad, "duplicates: %s", step);
	  d = snap(); e = find(&d, 13); CHECK(e && e->userspace_avoidlist && e->bad_bssid_counter == 1, "a hint which is repeated counts more than once");
	  e = find(&d, 1); CHECK(e->rssi_reject_list && e->userspace_blacklist, "the poor signal entry is replaced"); CHECK(kept(), "duplicates: an entry is lost");
	  CHECK(fw_type(1, DRIVER_RSSI_REJECT_TYPE) == 1 && fw_type(13, USERSPACE_AVOID_TYPE) == 1, "duplicates: firmware list"); }
	puts("ok   refused input changes nothing, duplicates count once");

	/* a full list: the least important entries make room, never those of the request */
	for (int c = 0; c < 3; c++) {
		int m = c == 1 ? 13 : 16, hint = 9; struct db d; int rssi = 0, sig = 0;
		reset(); for (int i = 0; i < 28; i++) { now++; driver_event(100 + i, i < 14 ? DRIVER_AVOID_TYPE : DRIVER_RSSI_REJECT_TYPE, i < 14 ? REASON_NUD_FAILURE : REASON_ASSOC_REJECT_OCE); }
		if (c == 2) for (int i = 0; i < 28; i++) driver_event(100 + i, i < 14 ? DRIVER_RSSI_REJECT_TYPE : DRIVER_AVOID_TYPE, i < 14 ? REASON_ASSOC_REJECT_OCE : REASON_NUD_FAILURE);
		m = c == 0 ? 15 : m; start(n, m); rc = command(m + (c != 2), n, m, &hint, c != 2); watching = false; CHECK(!bad, "full list: %s", step);
		if (c == 2) { unchanged(rc, "no entry can make room", m, 0); CHECK(rc == -ENOSPC, "error %d", rc); continue; }
		replaced(rc, "full list", m); d = snap(); CHECK(find(&d, 9), "the hint of the request made room");
		for (int k = 0; k < d.n; k++) { rssi += d.e[k].rssi_reject_list; sig += d.e[k].driver_avoidlist; }
		CHECK(d.n == 28 && rssi == (c ? 14 : 12) && !sig, "full list: %d entries, %d poor signal, %d avoid", d.n, rssi, sig);
	}
	/* the manager itself with its own maximum, and one more */
	for (int c = 28; c < 30; c++) {
		struct qdf_mac_addr m[29]; for (int i = 0; i < c; i++) { n[i] = 10 + i; m[i] = mac(n[i]); }
		reset(); driver_event(2, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE); start(n, c); rc = REPLACE(m, c); watching = false;
		if (c == 28) replaced(rc, "manager", c); else unchanged(rc, "manager", c, 0); CHECK(!bad, "manager, %d: %s", c, step);
	}
	puts("ok   full list, the manager with 28 and 29 BSSIDs");

	/* an event of the driver before each time the lock is taken */
	for (at = 1; ; at++) {
		struct db d; prepare(3); start(n, 5); event_at = at; rc = command(5, n, 5, NULL, 0); watching = false;
		if (locks < at) break;
		replaced(rc, "driver event", 5); d = snap(); CHECK(find(&d, 77) && find(&d, 77)->driver_avoidlist && fw_type(77, DRIVER_AVOID_TYPE) == 1, "driver event %d is lost", at);
	}
	/* suspended: nothing is sent, resume sends the new list; an expired entry is gone */
	prepare(3); ucfg_blm_psoc_set_suspended(&psoc, true); start(n, 5); rc = command(5, n, 5, NULL, 0); watching = false;
	replaced(rc, "suspended", 5); CHECK(!sends, "sent while suspended"); ucfg_blm_resume_handler(&psoc, NULL); CHECK(fw_is_new(), "resume does not send the new list");
	now += 61000; want_n = 5; CHECK(!command(5, n, 5, NULL, 0) && fw_is_new(), "expired"); { struct db d = snap(); CHECK(!find(&d, 1) && find(&d, 5), "an expired entry is kept"); }
	{ struct scan_cache_entry s = { mac(10), -40 }, o = { mac(41), -40 };
	  CHECK(wlan_blacklist_action_on_bssid(&pdev, &s) == CM_BLM_FORCE_REMOVE && wlan_blacklist_action_on_bssid(&pdev, &o) == CM_BLM_NO_ACTION, "choice of the access point"); }
	puts("ok   driver events, suspend, expiry");
}

static int two[] = { 10, 11 }, one[] = { 12 };
static void roam_filter_fails(void)
{
	for (int v = 3; v < 5; v++) {
		prepare(3); start(two, 2); fail_filter = v - 2; int rc = command(2, two, 2, NULL, 0); watching = false; fail_filter = 0;
		CHECK(rc == -EPERM, "the filter of vdev %d is not updated, error %d", v, rc); CHECK(is_new() && fw_is_new(), "the list is not the new one");
		CHECK(!filter_is_new(v) && filter_is_new(7 - v), "vdev %d: the other filter is not updated", 7 - v);
		CHECK(vdevs[v].rso.is_blacklist_deferred, "vdev %d: it is not known that the filter is old", v);
		vdevs[v].state = WLAN_ROAM_SYNCH_IN_PROG; connect(v, REASON_CONNECT); CHECK(filter_is_new(v) && !vdevs[v].rso.is_blacklist_deferred, "vdev %d: the end of a roam does not send the list", v);
	}
}
static void other_station(void)
{
	prepare(3); start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "error"); watching = false;
	CHECK(filter_is_new(3), "vdev 3 has the old list"); CHECK(filter_is_new(4), "vdev 4 has the old list and nobody knows");
	/* the station of the command does not roam, the other one does */
	prepare(3); vdevs[3].state = WLAN_ROAM_RSO_STOPPED; start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "roaming is off: error"); watching = false;
	CHECK(!filter_is_new(3) && filter_is_new(4), "vdev 4 has the old list and nobody knows"); connect(3, REASON_CONNECT); CHECK(filter_is_new(3), "vdev 3: RSO start");
}
static void roaming_off(void)
{
	int off[] = { WLAN_ROAM_DEINIT, WLAN_ROAM_INIT, WLAN_ROAM_RSO_STOPPED }, why[] = { REASON_CTX_INIT, REASON_CONNECT };
	for (int k = 0; k < 6; k++) for (int c = 2; c >= 0; c -= 2) {
		prepare(3); vdevs[3].state = vdevs[4].state = off[k % 3]; start(two, c); CHECK(!command(c, two, c, NULL, 0), "error"); watching = false; CHECK(!filter_sends, "sent without RSO");
		for (int v = 3; v < 5; v++) { connect(v, why[k / 3]); CHECK(filter_is_new(v), "vdev %d: the firmware keeps %d old BSSIDs after the RSO start with a list of %d", v, vdevs[v].bl_n, c); }
	}
	/* a connection which ends has no use for a filter */
	prepare(3); vdevs[3].cm = CM_DISCONNECTING; start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "an error while the station disconnects"); watching = false; CHECK(filter_is_new(4), "vdev 4");
	vdevs[3].state = WLAN_ROAM_DEINIT; connect(3, REASON_CTX_INIT); CHECK(filter_is_new(3), "vdev 3: next connection");
}
static void while_roaming(void)
{
	for (int fail = 0; fail < 2; fail++) {
		prepare(3); vdevs[3].state = vdevs[4].state = WLAN_ROAMING_IN_PROG; vdevs[3].cm = vdevs[4].cm = CM_ROAMING; start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "error"); watching = false;
		fail_filter = fail; CHECK(!cm_fw_roam_abort_req(&psoc, 3) == !fail, "the failure behind the abort is not reported"); fail_filter = 0; CHECK(filter_is_new(3) == !fail, "a list which came during an aborted roam is lost");
		if (fail) { vdevs[3].state = WLAN_ROAMING_IN_PROG; CHECK(!cm_fw_roam_abort_req(&psoc, 3) && filter_is_new(3), "the next abort does not send it"); }
		vdevs[4].state = WLAN_ROAM_SYNCH_IN_PROG; connect(4, REASON_CONNECT); CHECK(filter_is_new(4), "a list which came during a roam is lost");
		for (int v = 3; v < 5; v++) { filter_sends = 0; vdevs[v].state = WLAN_ROAMING_IN_PROG; CHECK(!cm_fw_roam_abort_req(&psoc, v) && !filter_sends, "vdev %d: an abort sends the list without a change", v); }
	}
	/* the state must not change between the look at it and the command */
	prepare(3); need_rso_lock = true; start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "error"); watching = need_rso_lock = false;
}
static void resume(void)
{
	struct hdd_context hdd = { &pdev, NULL, &psoc };
	for (int k = 0; k < 2; k++) {
		prepare(3); ucfg_blm_psoc_set_suspended(&psoc, true); start(two, 2); CHECK(!command(2, two, 2, NULL, 0), "suspended"); watching = false; CHECK(!sends, "sent while suspended");
		allocs = 0; if (k) fail_send = 1; else fail_alloc = 1;
		CHECK(ucfg_blm_resume_handler(&psoc, NULL), "resume cannot send the list and reports success"); fail_send = fail_alloc = 0;
		CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && fw_is_new() && is_new(), "resume");
		ucfg_blm_psoc_set_suspended(&psoc, true); sends = 0; fail_send = 1; CHECK(aborted_suspend(&hdd) == -ETIME && recoveries == 1, "a suspend is aborted, the list is not sent: %d recoveries", recoveries);
		ucfg_blm_psoc_set_suspended(&psoc, true); CHECK(aborted_suspend(&hdd) == -ETIME && recoveries == 1, "a recovery without a reason");
		recovering = true; ucfg_blm_psoc_set_suspended(&psoc, true); sends = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !sends, "a command to a dead firmware"); recovering = false;
		no_pdev = true; CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "an error without a pdev"); no_pdev = false;
	}
}
static void capacity(void)
{
	/* the least important entry is a BSSID which comes later in the same request */
	int n[16]; struct db d;
	for (int hint = 0; hint < 2; hint++) {
		reset(); for (int i = 0; i < 28; i++) { now++; driver_event(100 + i, i ? DRIVER_RSSI_REJECT_TYPE : DRIVER_AVOID_TYPE, i ? REASON_ASSOC_REJECT_OCE : REASON_NUD_FAILURE); }
		n[0] = 10; n[1] = 100; n[2] = 101; start(n, 3 - hint); int rc = hint ? command(3, n, 2, n + 2, 1) : command(3, n, 3, NULL, 0); watching = false; CHECK(!bad, "%s", step); replaced(rc, "full", 3);
		d = snap(); CHECK(find(&d, 100) && find(&d, 100)->driver_avoidlist, "what is known about a requested BSSID made room for the request"); CHECK(find(&d, 101) && find(&d, 101)->rssi_reject_list, "poor signal of a requested BSSID");
		CHECK(d.n == 28 && !find(&d, 102), "%d entries, or the wrong one made room", d.n);
	}
	/* more types than places for the firmware */
	reset(); for (int i = 0; i < 26; i++) { for (int k = 0; k < 3; k++) driver_event(100 + i, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE); driver_event(100 + i, DRIVER_RSSI_REJECT_TYPE, REASON_ASSOC_REJECT_OCE); }
	n[0] = 9; n[1] = 100; n[2] = 8; start(n + 1, 1); CHECK(!command(3, n + 1, 1, (int[]) { 9, 8 }, 2), "types"); watching = false;
	CHECK(fw_is_new() && fw_type(9, USERSPACE_AVOID_TYPE) == 1 && fw_type(8, USERSPACE_AVOID_TYPE) == 1, "a requested BSSID did not fit into the command to the firmware"); CHECK(fw_n == 28, "%d entries", fw_n);
}
/* everything is as it should be: the firmware roams with the list of the driver and nothing is noted */
static void settled(int id, const char *what)
{
	struct wlan_objmgr_vdev *v = &vdevs[id];
	CHECK(v->state == WLAN_ROAM_RSO_ENABLED && v->fw_on, "%s: vdev %d does not roam, state %d, firmware %d", what, id, v->state, v->fw_on);
	CHECK(filter_is_new(id), "%s: vdev %d roams with the old list", what, id);
	CHECK(!v->rso.is_blacklist_deferred && !v->rso.is_rso_start_failed, "%s: vdev %d: something is still noted", what, id);
}
static void roam_done(int id, bool authenticated)
{
	struct roam_offload_synch_ind sync = { .chan_freq = 5180, .auth_status = authenticated ? ROAM_AUTH_STATUS_AUTHENTICATED : ROAM_AUTH_STATUS_CONNECTED };
	struct cnx_mgr m = { &vdevs[id] }; vdevs[id].cm = CM_CONNECTED; CHECK(!cm_fw_roam_complete(&m, &sync), "the end of the roam");
}
static int sync_cb(void *m, int id, struct roam_offload_synch_ind *i, int l, enum sir_roam_op_code c) { return 0; }
static void roam_abort(int id)
{ struct wma_handle w = { &psoc, NULL, sync_cb }; wma_invalid_roam_reason_handler(&w, id, CM_ROAM_NOTIF_ROAM_ABORT); }
static int new_command(const int *n, int c)
{ start(n, c); int rc = command(c, n, c, NULL, 0); watching = false; return rc; }
static int enable(int id) { return cm_roam_state_change(&pdev, id, WLAN_ROAM_RSO_ENABLED, REASON_DRIVER_ENABLED, NULL, false); }
static int disable(int id) { return cm_roam_state_change(&pdev, id, WLAN_ROAM_RSO_STOPPED, REASON_DRIVER_DISABLED, NULL, false); }
enum { BY_COMMAND, BY_RESUME, BY_ENABLE, BY_STOP, BY_DISCONNECT, EVENTS };
static void next_event(int e, const char *what)
{
	if (e == BY_COMMAND) CHECK(!new_command(one, 1), "%s: the next command", what);
	if (e == BY_RESUME) CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "%s: resume", what);
	if (e == BY_ENABLE) CHECK(!enable(3), "%s: enable", what);
	if (e == BY_STOP) {
		disable(3); CHECK(!vdevs[3].fw_on, "%s: firmware roams after the RSO stop", what);
		cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds && vdevs[3].state == WLAN_ROAM_RSO_STOPPED, "%s: resume starts RSO after a stop", what);
		CHECK(!enable(3), "%s: enable after the stop", what);
	}
	if (e == BY_DISCONNECT) {
		vdevs[3].cm = CM_DISCONNECTING; cm_roam_state_change(&pdev, 3, WLAN_ROAM_DEINIT, REASON_DISCONNECTED, NULL, false);
		CHECK(!vdevs[3].fw_on && vdevs[3].state == WLAN_ROAM_DEINIT, "%s: firmware roams after the end of the connection", what);
		cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds, "%s: resume starts RSO without a connection", what);
		connect(3, REASON_CTX_INIT);
	}
}
static void rso_start_fails(void)
{
	enum { ROAM_END, STOPPED, INIT, ORIGINS }; const char *from[] = { "end of a roam", "start from RSO stopped", "start from RSO init" };
	int tried = 0;
	for (int o = 0; o < ORIGINS; o++) for (int forever = 0; forever < 2; forever++) for (int e = 0; e < EVENTS; e++) for (int at = 1; ; at++) {
		struct wlan_objmgr_vdev *v = &vdevs[3]; char what[120]; snprintf(what, sizeof(what), "%s, command %d fails %s, event %d", from[o], at, forever ? "for good" : "once", e);
		prepare(3);
		if (o == ROAM_END) v->state = WLAN_ROAM_SYNCH_IN_PROG;
		if (o == STOPPED) CHECK(!disable(3) && !v->fw_on, "stop");
		if (o == INIT) { v->state = WLAN_ROAM_INIT; v->fw_on = false; }
		CHECK(!new_command(two, 2), "%s: the command is refused", what); CHECK(!filter_is_new(3), "%s: the filter is new too early", what);
		cmds = 0; fail_from = at; fail_to = forever ? 1 << 30 : at;
		if (o == ROAM_END) roam_done(3, true); else enable(3);
		if (cmds < at) { fail_from = fail_to = 0; settled(3, what); CHECK(at == 5, "%d commands in a start", at - 1); break; }
		tried++;
		CHECK(v->state == WLAN_ROAM_RSO_STOPPED && v->rso.is_blacklist_deferred, "%s: state %d, the failure is not known", what, v->state);
		CHECK(forever || !v->fw_on, "%s: firmware goes on roaming, its filter is %s", what, filter_is_new(3) ? "new" : "old");
		CHECK(cm_roam_state_change(&pdev, 3, WLAN_ROAM_SYNCH_IN_PROG, REASON_ROAM_HANDOFF_DONE, NULL, false) && v->state == WLAN_ROAM_RSO_STOPPED, "%s: a roam is accepted", what);
		if (forever) {	/* events in between fail too, the resume must not lead to a recovery */
			int again = 0; fail_from = fail_to = 0; ctx.reject_ap_list_lock.depth = 0;
			CHECK(!ucfg_blm_psoc_set_suspended(&psoc, false), "resume"); fail_from = 1; fail_to = 1 << 30;
			CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "%s: resume reports the roam filter", what); again = v->rso.is_rso_start_failed;
			CHECK(again && v->rso.is_blacklist_deferred && v->state == WLAN_ROAM_RSO_STOPPED, "%s: a retry which fails is forgotten", what);
			vdevs[4].exists = false; CHECK(e != BY_COMMAND || !new_command(two, 2), "%s: a list for a station without RSO is an error", what); vdevs[4].exists = true;
		}
		fail_from = fail_to = 0; next_event(e, what); settled(3, what);
		cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds, "%s: a resume sends without a reason", what);
	}
	CHECK(tried == ORIGINS * 2 * EVENTS * 4, "only %d failures tried", tried);

	/* not even sent: firmware roamed, so it is on */
	for (int why = 0; why < 2; why++) {
		prepare(3); vdevs[4].exists = false; vdevs[3].state = WLAN_ROAM_SYNCH_IN_PROG; CHECK(!new_command(two, 2), "command"); allocs = 0; if (why) p2p = true; else fail_alloc = 1;
		roam_done(3, true); fail_alloc = 0; CHECK(vdevs[3].state == WLAN_ROAM_RSO_STOPPED && !vdevs[3].fw_on, "a start which is not sent after a roam: state %d", vdevs[3].state);
		if (why) { CHECK(!new_command(one, 1) && !vdevs[3].fw_on, "P2P and a new list"); CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !vdevs[3].fw_on, "P2P and resume"); }
		p2p = false; CHECK(!ucfg_blm_resume_handler(&psoc, NULL), "resume"); settled(3, "a start which was not sent");
	}
	/* not allowed before RSO was on: as before, nothing is sent and nothing is due */
	prepare(3); vdevs[4].exists = false; vdevs[3].state = WLAN_ROAM_INIT; vdevs[3].fw_on = false; p2p = true; CHECK(!new_command(two, 2), "command"); cmds = 0;
	CHECK(enable(3) && !cmds && vdevs[3].state == WLAN_ROAM_INIT, "a start which is not allowed"); p2p = false; ucfg_blm_resume_handler(&psoc, NULL); CHECK(!cmds, "a resume starts RSO by itself");
	/* roaming is switched off in between */
	for (int who = 0; who < 2; who++) {
		prepare(3); vdevs[3].state = WLAN_ROAM_INIT; vdevs[3].fw_on = false; sup_off = who; CHECK(!new_command(two, 2), "command"); cmds = 0; fail_from = fail_to = 3; enable(3); fail_from = fail_to = 0;
		bitmap = !who; cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && vdevs[3].state == WLAN_ROAM_RSO_STOPPED && !vdevs[3].fw_on, "roaming is switched off, a resume switches it on");
		if (who) CHECK(cmds && filter_is_new(3) && !vdevs[3].rso.is_rso_start_failed, "the first start for a roam by the supplicant is not repeated"); else CHECK(!cmds, "sent while RSO is disabled");
		bitmap = sup_off = false; CHECK(!enable(3), "enable"); settled(3, "roaming is on again");
	}
	printf("ok   %d failed RSO starts, %d filters compared\n", tried, compared);
}
static void abort_fails(void)
{
	int tried = 0;
	for (int e = 0; e < EVENTS + 2; e++) for (int again = 0; again < 2; again++) {
		prepare(3); vdevs[3].state = WLAN_ROAMING_IN_PROG; vdevs[3].cm = CM_ROAMING; CHECK(!new_command(two, 2), "command");
		cmds = 0; fail_from = fail_to = 1; roam_abort(3); fail_from = fail_to = 0;
		CHECK(vdevs[3].state == WLAN_ROAM_RSO_ENABLED && vdevs[3].rso.is_blacklist_deferred && !filter_is_new(3), "an abort which cannot send the list: state %d", vdevs[3].state); tried++;
		if (again) { fail_from = 1; fail_to = 1 << 30; int r = recoveries; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && recoveries == r && vdevs[3].rso.is_blacklist_deferred, "a resume which cannot send it"); enable(3); CHECK(vdevs[3].rso.is_blacklist_deferred, "it is forgotten"); fail_from = fail_to = 0; }
		if (e < EVENTS) next_event(e, "after an abort");
		if (e == EVENTS) { vdevs[3].state = WLAN_ROAMING_IN_PROG; vdevs[3].cm = CM_ROAMING; roam_abort(3); }
		if (e == EVENTS + 1) { vdevs[3].state = WLAN_ROAM_SYNCH_IN_PROG; roam_done(3, true); }
		settled(3, "after an abort"); CHECK(filter_is_new(4) || e == BY_COMMAND, "vdev 4");
		cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds, "a resume sends without a reason");
	}
	/* the abort after the sync is dropped, the end of the roam sends the list */
	prepare(3); vdevs[3].state = WLAN_ROAM_SYNCH_IN_PROG; vdevs[3].cm = CM_ROAMING; CHECK(!new_command(two, 2), "command"); roam_abort(3);
	CHECK(vdevs[3].state == WLAN_ROAM_SYNCH_IN_PROG && vdevs[3].rso.is_blacklist_deferred, "abort during the sync"); roam_done(3, true); settled(3, "abort during the sync");
	/* a roam which the supplicant has to finish: RSO is off until the keys are set, whatever happens */
	prepare(3); vdevs[3].state = WLAN_ROAM_SYNCH_IN_PROG; CHECK(!new_command(two, 2), "command"); roam_done(3, false); CHECK(vdevs[3].state == WLAN_ROAM_RSO_STOPPED && !vdevs[3].fw_on, "open roam");
	cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds, "a resume starts RSO before the keys are set"); CHECK(!new_command(one, 1) && !vdevs[3].fw_on, "a list starts RSO before the keys are set");
	CHECK(!enable(3), "keys"); settled(3, "keys are set");
	/* P2P has no roam filter of this kind */
	vdevs[5].state = WLAN_ROAM_RSO_ENABLED; vdevs[5].rso.is_blacklist_deferred = true; cmds = 0; CHECK(!ucfg_blm_resume_handler(&psoc, NULL) && !cmds, "a filter for P2P");
	printf("ok   %d failed aborts, %d filters compared\n", tried, compared);
}
static struct blm_reject_ap entry(int i) { struct db d = snap(); struct blm_reject_ap *e = find(&d, i); CHECK(e, "BSSID %d is lost", i); return *e; }
static int hint_command(int hint, bool fail)
{ now += 5; want_n = 0; filter_sends = 0; fail_filter = fail; int rc = command(1, NULL, 0, &hint, 1); fail_filter = 0; return rc; }
static void hints(void)
{
	int n = 0;
	/* prepare() has no hint for 20; threshold is 3 */
	for (int fails = 1; fails < 6; fails++) {
		prepare(3); for (int i = 0; i < fails; i++) CHECK(hint_command(20, true) == -EPERM, "the failure is not reported");
		CHECK(!hint_command(20, false), "the repeated command");
		CHECK(entry(20).userspace_avoidlist && !entry(20).driver_blacklist && entry(20).bad_bssid_counter == 1, "a command failed %d times, then it is done: the hint counts %d, blacklisted %d", fails, entry(20).bad_bssid_counter, entry(20).driver_blacklist);
		CHECK(entry(20).ap_timestamp.userspace_avoid_timestamp == now, "a repeated hint is not renewed"); CHECK(fw_type(20, USERSPACE_AVOID_TYPE) == 1, "the firmware does not avoid it");
		CHECK(!hint_command(20, false) && entry(20).bad_bssid_counter == 2, "a second report does not count"); CHECK(!hint_command(20, false) && entry(20).driver_blacklist, "the third report does not count"); n += 3;
	}
	/* another command in between, so the hint is a new report */
	prepare(3); hint_command(20, true); CHECK(!hint_command(21, false) && !hint_command(20, false) && entry(20).bad_bssid_counter == 2, "a later report is taken for a repetition"); n++;
	/* the command which failed was the third report: blacklisted once, and it stays so */
	prepare(3); hint_command(20, false); hint_command(20, false); CHECK(hint_command(20, true) && entry(20).driver_blacklist, "third"); { qdf_time_t t = entry(20).ap_timestamp.driver_blacklist_timestamp;
	  CHECK(!hint_command(20, false) && entry(20).driver_blacklist && entry(20).bad_bssid_counter == 3 && entry(20).ap_timestamp.driver_blacklist_timestamp == t, "the repetition changes the blacklist"); n++; }
	/* what the driver reports in between counts */
	prepare(3); hint_command(20, true); driver_event(20, DRIVER_AVOID_TYPE, REASON_NUD_FAILURE); CHECK(!hint_command(20, false) && entry(20).bad_bssid_counter == 2 && entry(20).userspace_avoidlist && entry(20).driver_avoidlist, "a report of the driver in between"); n++;
	/* a repetition which changes nothing keeps the mark */
	prepare(3); hint_command(20, true); { int h = 20; allocs = 0; fail_alloc = 2; CHECK(command(1, NULL, 0, &h, 1) == -ENOMEM, "no memory"); fail_alloc = 0; } CHECK(!hint_command(20, false) && entry(20).bad_bssid_counter == 1, "a refused repetition"); n++;
	/* the hint has run out before the repetition */
	prepare(3); hint_command(20, true); now += 5 * 60000 + 1; CHECK(!hint_command(20, false) && entry(20).userspace_avoidlist && entry(20).bad_bssid_counter == 1, "a hint which ran out, %d", entry(20).bad_bssid_counter); n++;
	printf("ok   %d hint reports compared\n", n);
}
static void partial(void)
{
	int n[16], tried = 0; for (int i = 0; i < 16; i++) n[i] = 10 + i;
	for (int count = 1; count <= 16; count++) for (int there = 0; there < count; there++) for (int hint = 0; hint < 2; hint++) {
		prepare(3); start(n, there); int rc = hint ? command(count, NULL, 0, n, there) : command(count, n, there, NULL, 0); watching = false; tried++;
		unchanged(rc, "short list", there, count); CHECK(rc == -EINVAL && !sends && !filter_sends, "short list: error %d, %d sends", rc, sends);
	}
	/* a full list and no memory for the new entry: nothing makes room */
	for (int none = 1; none < 3; none++) {
		reset(); for (int i = 0; i < MAX_BAD_AP_LIST_SIZE; i++) { now++; driver_event(100 + i, i % 2 ? DRIVER_AVOID_TYPE : DRIVER_RSSI_REJECT_TYPE, i % 2 ? REASON_NUD_FAILURE : REASON_ASSOC_REJECT_OCE); }
		start(n, 0); now -= 5; watching = false; struct reject_ap_info a = { .bssid = mac(9), .reject_ap_type = DRIVER_AVOID_TYPE, .reject_reason = REASON_NUD_FAILURE, .source = ADDED_BY_DRIVER };
		fail_alloc = none; int rc = blm_add_bssid_to_reject_list(&pdev, &a); fail_alloc = 0; struct db d = snap(); tried++;
		if (none == 1) CHECK(rc && is_old() && fw_is_old(), "no memory: an entry is removed for nothing, %d of %d left", d.n, was.n);
		else CHECK(!rc && find(&d, 9) && d.n == MAX_BAD_AP_LIST_SIZE && !find(&d, 101), "a full list: %d entries", d.n);
	}
	printf("ok   %d partial changes tried\n", tried);
}
static void hard_filter_capacity(void)
{
	enum { REPLACE_FILTER, START_FILTER, INIT_FILTER, ABORT_ROAM };
	const char *paths[] = { "replacement", "RSO start", "RSO initial start", "roam abort" };
	bool complete = true;
	int hard[MAX_BSSID_AVOID_LIST];
	for (int i = 0; i < MAX_BSSID_AVOID_LIST; i++)
		hard[i] = 60 + i;
	for (int n = 11; n <= 16; n += 5) {
		for (int path = REPLACE_FILTER; path <= ABORT_ROAM; path++) {
			prepare(3);
			for (int id = 3; id <= 4; id++) {
				vdevs[id].filters = 0;
				if (path == START_FILTER)
					vdevs[id].state = WLAN_ROAM_RSO_STOPPED;
				if (path == INIT_FILTER)
					vdevs[id].state = WLAN_ROAM_INIT;
				if (path == ABORT_ROAM) {
					vdevs[id].state = WLAN_ROAMING_IN_PROG;
					vdevs[id].cm = CM_ROAMING;
				}
			}
			start(hard, n);
			int rc = command(n, hard, n, NULL, 0);
			watching = false;
			replaced(rc, paths[path], n);
			CHECK(filter_sends == (path == REPLACE_FILTER ? 2 : 0), "%s: unexpected immediate sends %d", paths[path], filter_sends);
			for (int id = 3; id <= 4; id++) {
				if (path == START_FILTER)
					connect(id, REASON_CONNECT);
				if (path == INIT_FILTER)
					connect(id, REASON_CTX_INIT);
				if (path == ABORT_ROAM) {
					CHECK(vdevs[id].rso.is_blacklist_deferred, "vdev %d: missing deferred filter", id);
					CHECK(!cm_fw_roam_abort_req(&psoc, id) && !vdevs[id].rso.is_blacklist_deferred,
					      "vdev %d: abort did not settle the filter", id);
				}
				CHECK(vdevs[id].filters == 1, "%s: vdev %d got %d filter commands", paths[path], id, vdevs[id].filters);
				bool equal = filter_is_new(id);
				printf("%s %s, vdev %d: expected exact hard set of %d, got %d entries\n",
				       equal ? "ok  " : "FAIL", paths[path], id, n, vdevs[id].bl_n);
				complete = complete && equal;
			}
		}
	}
	CHECK(complete, "hard filter set differs from request");
}
static void rssi_control(void)
{
	int hard[] = { 60, 61 }, hint = 62;
	reset();
	for (int i = 0; i <= MAX_RSSI_AVOID_BSSID_LIST; i++)
		driver_event(100 + i, DRIVER_RSSI_REJECT_TYPE, REASON_ASSOC_REJECT_OCE);
	for (int id = 3; id <= 4; id++)
		vdevs[id].state = WLAN_ROAM_INIT;
	start(hard, 2);
	int rc = command(3, hard, 2, &hint, 1);
	watching = false;
	replaced(rc, "RSSI control", 2);
	CHECK(!filter_sends && fw_type(hint, USERSPACE_AVOID_TYPE) == 1, "hint missing from pdev avoid list");
	struct scan_cache_entry excluded = { .bssid = mac(hard[0]) }, avoided = { .bssid = mac(hint) };
	CHECK(wlan_blacklist_action_on_bssid(&pdev, &excluded) == CM_BLM_FORCE_REMOVE &&
	      wlan_blacklist_action_on_bssid(&pdev, &avoided) == CM_BLM_AVOID, "hard and avoid policy differ from the request");
	for (int id = 3; id <= 4; id++) {
		connect(id, REASON_CTX_INIT);
		struct wlan_objmgr_vdev *v = &vdevs[id];
		CHECK(filter_is_new(id) && v->rssi_n == 10, "vdev %d: expected two hard BSSIDs and 10 RSSI rejects, got %d and %d",
		      id, v->bl_n, v->rssi_n);
		for (int i = 0; i < 10; i++) {
			struct qdf_mac_addr expected = mac(100 + i);
			int matches = 0;
			for (int k = 0; k < v->rssi_n; k++)
				matches += !memcmp(&v->rssi[k].bssid, &expected, sizeof(expected)) &&
					   v->rssi[k].expected_rssi == -60 && v->rssi[k].reject_duration == 59995;
			CHECK(matches == 1, "vdev %d: invalid RSSI entry %d", id, 100 + i);
		}
		printf("ok   RSSI control, vdev %d: 10 of 11 RSSI rejects, two hard BSSIDs, one pdev avoid hint\n", id);
	}
}
int main(int c, char **v)
{
	void (*part[])(void) = { list, roam_filter_fails, other_station, roaming_off, while_roaming, resume, capacity, hard_filter_capacity, rssi_control, rso_start_fails, abort_fails, hints, partial };
	int k = atoi(v[1]); setbuf(stdout, NULL); part[k](); reset();
	if (k) printf("ok   %s\n", v[2]);
	return 0;
}
"""
FLAGS = ["-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-value", "-Wno-unused-but-set-variable", "-Wno-pointer-sign",
         "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g", "-O1"]
STUBS = """qdf_types qdf_time qdf_mc_timer wlan_objmgr_cmn wlan_objmgr_global_obj wlan_objmgr_pdev_obj wlan_objmgr_psoc_obj
wlan_scan_public_structs wlan_scan_utils_api wlan_cm_bss_score_param""".split()


PARTS = ("list", "a roam filter which is not updated is an error, the next roam or connection sends the list", "both stations get the list",
         "RSO start sends the list, an empty one too", "a list which comes during a roam", "resume and aborted suspend report a list which is not sent", "nothing of the request makes room",
         "both stations get the full hard filter", "RSSI rejection stays bounded and avoid hints stay separate",
         "no roaming with an old filter after an RSO start which fails", "a list which an abort could not send comes with the next event",
         "the hints of a repeated command count once", "a short list or a full list without memory changes nothing")


def run(p):
    more = "bssid_avoid_list" in fn(p["core"], "blm_add_userspace_black_list")
    call = f"#define REPLACE(m, n) blm_add_userspace_black_list(&pdev, m, n{', NULL, 0' if more else ''})\n"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for s in STUBS:
            (d / (s + ".h")).write_text('#include "stub.h"\n')
        (d / "stub.h").write_text(STUB + hard_limit + array_size)
        (d / "t.c").write_text('#include "stub.h"\n#include "wlan_blm_core.h"\n#include "wlan_blm_api.h"\n' + p["core"] + TOP + params
                               + wire + p["wire"] + p["ucfg"] + "".join(p[k] for k in ("tif", "tgt", "lock", "cm", "api", "abort", "sync", "wma", "sme", "hdd", "suspend")) + call + END)
        inc = [f"-I{x}" for x in (d, B / "core/inc", B / "dispatcher/inc")]
        subprocess.run(["clang", *FLAGS, *inc, str(d / "t.c"), "-o", str(d / "t")], check=True)
        rc, out = 0, ""
        for k, name in enumerate(PARTS):
            r = subprocess.run([d / "t", str(k), name], timeout=120, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            rc, out = rc or r.returncode, out + r.stdout
        return rc, out


rc, out = run(parts)
print(out, end="")
if rc:
    print("FAIL"); sys.exit(1)
print("PASS")
send = "status = blm_send_reject_ap_list_to_fw(pdev, &new_list, cfg);"
MUTANTS = [
    ("hard filter sends repeated MACs", "cm", "&reject_list[i].bssid", "&reject_list[0].bssid"),
    ("the vendor command ignores the error", "hdd", "not replaced, status %d\", status);\n\t\treturn qdf_status_to_os_return(status);\n", "not replaced, status %d\", status);\n\t\treturn 0;\n"),
    ("the result of the firmware command is ignored", "core", send, send.replace("status = ", "")),
    ("no memory for the firmware command is a success", "core", "\tif (!reject_params.bssid_list)\n\t\treturn QDF_STATUS_E_NOMEM;", "\tif (!reject_params.bssid_list)\n\t\treturn QDF_STATUS_SUCCESS;"),
    ("a copy which fails is ignored", "core", "\t\tif (!copy)\n\t\t\treturn QDF_STATUS_E_NOMEM;", "\t\tif (!copy)\n\t\t\treturn QDF_STATUS_SUCCESS;"),
    ("an insertion which fails is ignored", "core", "\t\t\tif (!blm_entry)\n\t\t\t\treturn QDF_STATUS_E_NOMEM;", "\t\t\tif (!blm_entry)\n\t\t\t\treturn QDF_STATUS_SUCCESS;"),
    ("the entries of the driver are not kept", "core", "\t\tif (copy->reject_ap_type)\n", "\t\tif (copy->reject_ap_type == 99)\n"),
    ("the old blacklist is kept too", "core", "\t\tcopy->userspace_blacklist = false;\n", ""),
    ("the old entries are not freed", "core", "\tblm_free_reject_ap_entries(&kept_list);\n", ""),
    ("the lock is given up between copy and swap", "core", "\tif (QDF_IS_STATUS_SUCCESS(status)) {\n\t\t/* The request comes first, so that it always fits */", "\tqdf_mutex_release(&blm_ctx->reject_ap_list_lock);\n\tqdf_mutex_acquire(&blm_ctx->reject_ap_list_lock);\n\tif (QDF_IS_STATUS_SUCCESS(status)) {\n\t\t/* The request comes first, so that it always fits */"),
    ("no entry makes room", "core", "qdf_list_size(added) >= MAX_BAD", "qdf_list_size(added) > 99 + MAX_BAD"),
    ("a repeated hint counts again", "core", "\tif (blm_entry && reject_ap_type == USERSPACE_AVOID_TYPE)\n\t\treturn QDF_STATUS_SUCCESS;\n", ""),
    ("the vendor command ignores the roam filter", "hdd", "not updated, status %d\",\n\t\t\tstatus);\n\t\treturn qdf_status_to_os_return(status);", "not updated, status %d\",\n\t\t\tstatus);\n\t\treturn 0;"),
    ("SME drops the result", "sme", "\t\treturn wlan_cm_roam_update_blacklist(mac_ctx->pdev);", "\t\treturn wlan_cm_roam_update_blacklist(mac_ctx->pdev), 0;"),
    ("only the last station decides about the result", "cm", "\t\t\tif (QDF_IS_STATUS_SUCCESS(status))\n\t\t\t\tstatus = vdev_status;", "\t\t\tstatus = vdev_status;"),
    ("the first failure ends the loop", "cm", "\t\twlan_objmgr_vdev_release_ref(vdev, WLAN_MLME_CM_ID);\n\t}\n\n\treturn status;", "\t\twlan_objmgr_vdev_release_ref(vdev, WLAN_MLME_CM_ID);\n\t\tif (status)\n\t\t\tbreak;\n\t}\n\n\treturn status;"),
    ("only one station gets the list", "cm", "vdev_id < WLAN_MAX_VDEVS; vdev_id++) {\n\t\tvdev = wlan_objmgr_get_vdev_by_id_from_pdev(", "vdev_id < 4; vdev_id++) {\n\t\tvdev = wlan_objmgr_get_vdev_by_id_from_pdev("),
    ("an RSO start does not send an empty list", "cm", "\t\t\t\t/* Also an empty one, see REASON_CTX_INIT */\n\t\t\t\tcm_add_blacklist_ap_list(pdev, params);\n", "\t\t\t\tcm_add_blacklist_ap_list(pdev, params);\n\t\t\t\tif (params->num_bssid_black_list)\n"),
    ("the first RSO start does not send an empty list", "cm", "\t\t\t\top_bitmap |= ROAM_FILTER_OP_BITMAP_BLACK_LIST;\n\n\t\t\t\tparams->lca", "\t\t\t\tif (params->num_bssid_black_list)\n\t\t\t\top_bitmap |= ROAM_FILTER_OP_BITMAP_BLACK_LIST;\n\n\t\t\t\tparams->lca"),
    ("a list during a roam is not remembered", "cm", "\trso_cfg->is_blacklist_deferred = true;\n\n\tswitch", "\tswitch"),
    ("the abort does not send it", "abort", "\tblacklist_status = cm_roam_send_deferred_blacklist(psoc, vdev);", "\tblacklist_status = 0;"),
    ("the RSO start does not settle it", "cm", "\t\trso_cfg->is_blacklist_deferred = false;\n\t\trso_cfg->is_rso_start_failed = false;", "\t\trso_cfg->is_rso_start_failed = false;"),
    ("the state is read without the lock", "cm", "\tstatus = cm_roam_acquire_lock(vdev);\n\tif (QDF_IS_STATUS_ERROR(status))\n\t\treturn status;\n\n\trso_cfg->is_blacklist_deferred = true;\n\n\tswitch (mlme_get_roam_state(psoc, wlan_vdev_get_id(vdev))) {", "\tint state = mlme_get_roam_state(psoc, wlan_vdev_get_id(vdev));\n\tstatus = cm_roam_acquire_lock(vdev);\n\trso_cfg->is_blacklist_deferred = true;\n\tswitch (state) {"),
    ("resume drops the result", "ucfg", "\tif (QDF_IS_STATUS_ERROR(status))\n\t\treturn status;\n\n\t/* Commands", "\t/* Commands"),
    ("a resume in a recovery sends", "ucfg", "\tif (qdf_is_recovering())", "\tif (0)"),
    ("an aborted suspend drops the result", "suspend", "(errno || QDF_IS_STATUS_ERROR(status))", "(errno)"),
    ("the BSSIDs of the request are not set aside", "core", "\t\tif (!blm_entry)\n\t\t\tcontinue;\n\t\tqdf_list_remove_node(kept, &blm_entry->node);\n\t\tqdf_list_insert_back(requested, &blm_entry->node);\n", "\t\tif (!i) { qdf_list_node_t *n = NULL; while (!qdf_list_peek_front(requested, &n) && n) { qdf_list_remove_node(requested, n); qdf_list_insert_back(kept, n); n = NULL; } }\n\t\tif (!blm_entry)\n\t\t\tcontinue;\n\t\tif (i != num_of_bssid - 1)\n\t\t\tcontinue;\n\t\tqdf_list_remove_node(kept, &blm_entry->node);\n\t\tqdf_list_insert_back(requested, &blm_entry->node);\n"),
    ("the entries of the driver fill the command", "core", "\tmax_driver_bssid = QDF_MAX(max_driver_bssid,", "\tmax_driver_bssid = QDF_MAX(PDEV_MAX_NUM_BSSID_DISALLOW_LIST,"),
    ("a failed start is not undone", "cm", "\t\tif (rso_command == ROAM_SCAN_OFFLOAD_START)\n\t\t\tcm_roam_undo", "\t\tif (0)\n\t\t\tcm_roam_undo"),
    ("a failed start only changes the state", "cm", "\t\tcm_roam_stop_req(psoc, vdev_id, REASON_DRIVER_DISABLED,\n\t\t\t\t NULL, false);\n", ""),
    ("the undo comes during the sync and is dropped", "cm", "\t\tmlme_set_roam_state(psoc, vdev_id, WLAN_ROAM_RSO_STOPPED);\n\t\tcm_roam_stop_req(psoc, vdev_id, REASON_DRIVER_DISABLED,\n\t\t\t\t NULL, false);\n", "\t\tcm_roam_stop_req(psoc, vdev_id, REASON_DRIVER_DISABLED,\n\t\t\t\t NULL, false);\n\t\tmlme_set_roam_state(psoc, vdev_id, WLAN_ROAM_RSO_STOPPED);\n"),
    ("a start which is not sent after a roam is ignored", "cm", "\tif (old_state == WLAN_ROAM_SYNCH_IN_PROG)", "\tif (0)"),
    ("the failed start is not repeated", "cm", "state == WLAN_ROAM_RSO_STOPPED && rso_cfg->is_rso_start_failed", "state == WLAN_ROAM_RSO_STOPPED && 0"),
    ("each stopped station with a missing list is started", "cm", "state == WLAN_ROAM_RSO_STOPPED && rso_cfg->is_rso_start_failed", "state == WLAN_ROAM_RSO_STOPPED && rso_cfg->is_blacklist_deferred"),
    ("a new list does not repeat the start", "cm", "\t\t/* No error, without RSO no filter is in use */\n\t\tcm_roam_send_deferred_blacklist(psoc, vdev);\n", ""),
    ("a failed start does not note the filter", "cm", "\t\trso_cfg->is_blacklist_deferred = true;\n\t\trso_cfg->is_rso_start_failed = true;\n", "\t\trso_cfg->is_blacklist_deferred = false;\n\t\trso_cfg->is_rso_start_failed = true;\n"),
    ("a stop does not end the failed start", "cm", "\t\tif (cm_roam_drop_failed_start(psoc, vdev_id))\n\t\t\tcm_roam_stop_req(psoc, vdev_id, reason, NULL, false);\n", ""),
    ("the end of the connection does not end it", "cm", "\t\tif (cm_roam_drop_failed_start(psoc, vdev_id) ||\n\t\t    sup_disabled_roam) {", "\t\tif (sup_disabled_roam) {"),
    ("an update which fails settles it", "cm", "\telse if (reason == REASON_ROAM_SET_BLACKLIST_BSSID)\n", "\tif (reason == REASON_ROAM_SET_BLACKLIST_BSSID)\n"),
    ("each update settles it", "cm", "\telse if (reason == REASON_ROAM_SET_BLACKLIST_BSSID)\n", "\telse\n"),
    ("a request to enable RSO does not look for it", "cm", "\tif (rso_command == ROAM_SCAN_OFFLOAD_UPDATE_CFG)\n\t\tcm_roam_retry", "\tif (0)\n\t\tcm_roam_retry"),
    ("the resume does not look for it", "ucfg", "\twlan_cm_roam_resume_blacklist(psoc);\n", ""),
    ("the resume sends it to P2P too", "cm", "\tif (wlan_vdev_mlme_get_opmode(vdev) == QDF_STA_MODE)\n", "\tif (1)\n"),
    ("the hints of a failed command are not marked", "hdd", "\t\tucfg_blm_userspace_hints_failed(hdd_ctx->pdev,\n\t\t\t\t\t\tavoid_list_bssid, num_avoid);\n", ""),
    ("a hint is never counted twice", "core", "\t    blm_entry->is_hint_failed) {", "\t    blm_entry->userspace_avoidlist) {"),
    ("a mark outlives the next command", "core", "\t\tblm_forget_failed_hints(&blm_ctx->reject_ap_list);\n", ""),
    ("a repetition does not renew the hint", "core", "\t\tif (blm_entry->driver_blacklist)\n\t\t\treturn QDF_STATUS_SUCCESS;\n", "\t\treturn QDF_STATUS_SUCCESS;\n"),
    ("a repetition blacklists again", "core", "\t\tif (blm_entry->driver_blacklist)\n\t\t\treturn QDF_STATUS_SUCCESS;\n", ""),
    ("a short list is accepted", "hdd", "\t\t\ti, count);\n\t\tqdf_mem_free(black_list_bssid);\n\t\tgoto fail;\n", "\t\t\ti, count);\n"),
    ("an entry makes room before the allocation", "core", "\tblm_entry = qdf_mem_malloc(sizeof(*blm_entry));\n\tif (!blm_entry) {\n\t\tqdf_mutex", "\tif (qdf_list_size(&blm_ctx->reject_ap_list) == MAX_BAD_AP_LIST_SIZE)\n\t\tblm_remove_lowest_delta_entry(&blm_ctx->reject_ap_list, cfg);\n\tblm_entry = qdf_mem_malloc(sizeof(*blm_entry));\n\tif (!blm_entry) {\n\t\tqdf_mutex"),
]
missed = 0
for name, part, a, b in MUTANTS:
    assert parts[part].count(a) == 1, (name, parts[part].count(a))
    rc, out = run({**parts, part: parts[part].replace(a, b)})
    why = next((l for l in out.splitlines() if "FAIL" in l or "ERROR:" in l or "runtime error" in l), "")
    print(f"{'found ' if rc else 'MISSED'} {name}: {why[:150]}")
    missed += not rc
print("FAIL" if missed else f"PASS, {len(MUTANTS)} planted mistakes found")
sys.exit(bool(missed))
