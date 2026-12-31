#!/usr/bin/env python3
"""SETROAMSCANCHANNELS and GETROAMSCANCHANNELS: same answer, stored list and roam scan control as the 5.4 driver, before and after
roaming starts, with every list access under the SME lock. Compiles the real command, SME and roam configuration code of both.
Then every failure on the way of a list to the firmware (no memory, nothing to send it with, a refused send) in every roam state: the
host and the firmware have the same list afterwards, or the command fails and both keep the old one.
Usage: test-roam-scan-channel-command.py SRC [OLD] (SRC: bsp612/round/wlan/source.sh; OLD: drivers/staging of the 5.4 kernel)"""
import os, re, subprocess, sys, tempfile
src = sys.argv[1] + "/qcacld-3.0/"
old = (sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/git/kernel_a52sxq_bone/drivers/staging")) + "/qcacld-3.0/"
r = lambda p: open(p, errors="replace").read()
def fn(text, name, need=True):
    m = re.search(r"^[a-zA-Z][\w \*]*(?:\n)?\b" + name + r"\([^;{]*\)\n\{.*?^\}\n", text, re.M | re.S)
    assert m or not need, name + " is missing"
    return m.group() if m else ""
def cut(text):      # wlan_cm_roam_cfg_set_value() with the two cases that are used here
    f = fn(text, "wlan_cm_roam_cfg_set_value"); head, body = f.split("\tswitch (roam_cfg_type) {\n")
    cases, tail = body.split("\n\t}\n", 1)
    case = "".join(re.search(r"^\tcase " + c + r":.*?(?=^\tcase |^\tdefault:|\Z)", cases, re.M | re.S).group() for c in ("ROAM_PREFERRED_CHAN", "ROAM_SPECIFIC_CHAN"))
    return head + "\tswitch (roam_cfg_type) {\n" + case + "\n\t}\n" + tail
def table(text):
    t = text[text.index("hdd_drv_cmds[] = {"):]; t = t[:t.index("\n};")]
    e = re.findall(r'^\t\{"[SG]ETROAMSCANCHANNELS",\s*\w+,\s*\w+\},$', t, re.M)
    return "static const struct hdd_drv_cmd hdd_drv_cmds[] = {\n\t{\"NONE\", drv_cmd_invalid, false},\n" + "\n".join(e) + "\n};\n"
def hdd(text):
    names = ["drv_cmd_validate", "hdd_parse_channellist", "hdd_apply_roam_scan_channels", "hdd_parse_set_roam_scan_channels_v1",
             "hdd_parse_set_roam_scan_channels_v2", "hdd_parse_set_roam_scan_channels", "hdd_get_roam_chan_from_fw", "hdd_get_roam_scan_freq",
             "drv_cmd_set_roam_scan_channels", "drv_cmd_get_roam_scan_channels"]
    return "".join(fn(text, n, n in ("drv_cmd_validate", "hdd_parse_channellist", "hdd_get_roam_scan_freq")) for n in names) + table(text) + fn(text, "hdd_drv_cmd_process")
def new_code():
    sme, api = r(src + "core/sme/src/common/sme_api.c"), r(src + "components/umac/mlme/connection_mgr/dispatcher/src/wlan_cm_roam_api.c")
    off = r(src + "components/umac/mlme/connection_mgr/core/src/wlan_cm_roam_offload.c")
    cm = src + "components/umac/mlme/connection_mgr/"; tif = r(src + "components/target_if/connection_mgr/src/target_if_cm_roam_offload.c")
    start = fn(off, "cm_roam_start_req")    # what cm_roam_send_rso_cmd() of this test stands for
    assert "cm_fill_rso_channel_list(psoc, vdev, rso_cfg, &start_req->rso_chan_info" in start and "target_if_cm_roam_offload_chan_list(wmi_handle,\n\t\t\t\t\t\t     &req->rso_chan_info)" in fn(tif, "target_if_cm_roam_send_start")
    return (fn(off, "cm_flush_roam_channel_list") + fn(r(src + "components/wmi/src/wmi_unified_roam_api.c"), "wmi_unified_roam_scan_offload_chan_list_cmd")
            + fn(tif, "target_if_cm_roam_offload_chan_list") + fn(tif, "target_if_cm_roam_update_freqs") + fn(r(cm + "dispatcher/src/wlan_cm_tgt_if_tx_api.c"), "wlan_cm_tgt_send_roam_freqs")
            + "".join(fn(off, n) for n in ("cm_populate_roam_chan_list", "cm_fetch_ch_lst_from_ini", "cm_add_ch_lst_from_roam_scan_list", "cm_fill_rso_channel_list"))
            + "static bool start_clears = " + str("is_roam_freqs_deferred = false;" in start).lower() + ";\n"
            + fn(off, "cm_roam_send_deferred_freqs", False) + fn(off, "cm_roam_switch_to_rso_enable") + "".join(fn(api, n) for n in ("cm_modify_chan_list_based_on_band", "cm_create_bg_scan_roam_channel_list",
            "cm_remove_disabled_channels", "cm_append_pref_chan_list", "cm_update_roam_scan_channel_list"))
            + fn(api, "cm_set_roam_scan_channel_list", False) + cut(api) + fn(api, "cm_roam_refine_channels") + fn(api, "wlan_cm_set_roam_band_update")
            + fn(api, "wlan_cm_clear_roam_scan_channels", False)
            + fn(sme, "sme_set_roam_scan_control") + fn(sme, "sme_change_roam_scan_channel_list", False) + fn(sme, "sme_get_roam_scan_channel_list")
            + fn(sme, "sme_validate_channel_list") + hdd(r(src + "core/hdd/src/wlan_hdd_ioctl.c")))
def old_code():
    sme, csr = r(old + "core/sme/src/common/sme_api.c"), r(old + "core/sme/src/csr/csr_api_roam.c")
    return (fn(csr, "csr_flush_cfg_bg_scan_roam_channel_list") + fn(csr, "csr_create_bg_scan_roam_channel_list")
            + "".join(fn(sme, n) for n in ("sme_set_roam_scan_control", "sme_change_roam_scan_channel_list", "sme_get_roam_scan_channel_list", "sme_validate_channel_list"))
            + hdd(r(old + "core/hdd/src/wlan_hdd_ioctl.c")))
PRE = r"""
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#ifndef ENOTSUPP
#define ENOTSUPP 524
#endif
typedef int QDF_STATUS; typedef void *mac_handle_t; typedef uint32_t qdf_freq_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM, QDF_STATUS_E_BUSY };
enum { CFG_VALID_CHANNEL_LIST_LEN = 100, WNI_CFG_VALID_CHANNEL_LIST_LEN = 100, WNI_CFG_CURRENT_CHANNEL_STAMAX = 173, SPACE_ASCII_VALUE = 32,
       WLAN_MAX_VDEVS = 6, WLAN_LEGACY_SME_ID = 1, WLAN_MLME_NB_ID, WLAN_WAIT_TIME_STATS, REASON_FLUSH_CHANNEL_LIST, REASON_CHANNEL_LIST_CHANGED,
       CHANNEL_LIST_DYNAMIC, REG_BAND_2G = 0, REG_BAND_5G, REG_BAND_6G, NUM_CHANNELS = 40 };
#define BIT(n) (1u << (n))
#define ARRAY_SIZE(a) (int)(sizeof(a) / sizeof(*(a)))
#define QDF_MIN(a, b) ((a) < (b) ? (a) : (b))
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define NOP(...) ((void)0)
#define hdd_err NOP
#define hdd_debug NOP
#define hdd_info NOP
#define sme_err NOP
#define sme_debug NOP
#define mlme_err NOP
#define mlme_debug NOP
#define QDF_TRACE NOP
#define MTRACE(x) ((void)0)
#define qdf_mtrace NOP
#define FL(x) x
#define WLAN_REG_IS_24GHZ_CH_FREQ(f) ((f) < 3000)
#define WLAN_REG_IS_5GHZ_CH_FREQ(f) ((f) > 5000 && (f) < 5950)
#define WLAN_REG_IS_6GHZ_CHAN_FREQ(f) ((f) >= 5950)
static void die(const char *w) { printf("FAULT %s\n", w); exit(3); }
static int sme_depth, cm_depth, refs; static bool rso, fwlist; static uint32_t sent[256]; static int nsent = -1;
/* the lists: only touched with the SME lock */
static int fail_at, live;       /* the allocation which fails, the ones in use */
static void *qdf_mem_malloc(size_t n) { if (fail_at && !--fail_at) return NULL; live++; return calloc(1, n ? n : 1); }
static void qdf_mem_free(void *p) { live -= p != NULL; free(p); }
#define qdf_mem_copy(d, s, n) ((n) ? memcpy(d, s, n) : (d))
#define qdf_mem_zero(p, n) memset(p, 0, n)
static int ref_get(void) { refs++; return 1; }
static int kstrtos32(const char *s, int base, int *out) { char *e; long v = strtol(s, &e, base); if (e == s || *e || isspace(*s)) return -EINVAL; if (v != (int)v) return -ERANGE; *out = v; return 0; }
static char *strnchr(const char *s, size_t n, int c) { return memchr(s, c, n); }
static int scnprintf(char *b, size_t n, const char *f, ...) { va_list a; va_start(a, f); int k = vsnprintf(b, n, f, a); va_end(a); return !n ? 0 : k >= (int)n ? (int)n - 1 : k; }
struct hdd_context { void *pdev; mac_handle_t mac_handle; } H;
struct hdd_adapter { int vdev_id; struct hdd_context *hdd_ctx; };
struct hdd_priv_data { char *buf; int used_len, total_len; };
typedef int (*hdd_drv_cmd_handler_t)(struct hdd_adapter *, struct hdd_context *, uint8_t *, uint8_t, struct hdd_priv_data *);
struct hdd_drv_cmd { const char *cmd; hdd_drv_cmd_handler_t handler; bool args; };
static int drv_cmd_invalid(struct hdd_adapter *a, struct hdd_context *h, uint8_t *c, uint8_t l, struct hdd_priv_data *p) { return -ENOTSUPP; }
#define WLAN_HDD_GET_CTX(a) ((a)->hdd_ctx)
static int copy_to_user(void *d, const void *s, int n) { memcpy(d, s, n); return 0; }
static int disabled = 144;      /* a channel the country does not allow now */
static uint32_t c2f(int c)
{
	if (c >= 1 && c <= 13) return 2407 + 5 * c;
	if (c == 14) return 2484;
	if ((c >= 36 && c <= 64 && !(c % 4)) || (c >= 100 && c <= 144 && !(c % 4)) || (c >= 149 && c <= 165 && c % 4 == 1)) return 5000 + 5 * c;
	return 0;
}
static int f2c(uint32_t f) { return f == 2484 ? 14 : f < 3000 ? (f - 2407) / 5 : (f - 5000) / 5; }
#define wlan_reg_legacy_chan_to_freq(p, c) c2f(c)
#define wlan_reg_chan_to_freq(p, c) c2f(c)
#define wlan_reg_freq_to_chan(p, f) f2c(f)
#define is_roam_ch_from_fw_supported(h) (fwlist)
/* the firmware's list, for hdd_get_roam_chan_from_fw() */
struct roam_scan_ch_resp { uint16_t vdev_id, num_channels; uint32_t command_resp; uint32_t *chan_list; };
struct roam_ch_priv { struct roam_scan_ch_resp roam_ch; };
struct osif_request_params { int priv_size, timeout_ms; };
struct osif_request { void *priv; } req_; static int fwcount;
static struct osif_request *osif_request_alloc(const struct osif_request_params *p) { req_.priv = calloc(1, p->priv_size); return &req_; }
#define osif_request_priv(r) ((r)->priv)
#define osif_request_cookie(r) ((void *)(r))
#define osif_request_put(r) free((r)->priv)
#define osif_request_wait_for_response(r) fw_answer()
#define sme_get_roam_scan_ch(m, v, c) QDF_STATUS_SUCCESS
#define qdf_status_to_os_return(s) ((s) ? -EINVAL : 0)
static int fw_answer(void) { struct roam_ch_priv *p = req_.priv; p->roam_ch.num_channels = fwcount; for (int i = 0; i < fwcount && i < 100; i++) p->roam_ch.chan_list[i] = 5180; return 0; }
struct sme_context { int x; };
static QDF_STATUS sme_acquire_global_lock(struct sme_context *s) { if (cm_depth && !sme_depth) die("SME lock taken inside the roam lock"); sme_depth++; return 0; }
static QDF_STATUS sme_release_global_lock(struct sme_context *s) { if (--sme_depth < 0) die("SME lock released twice"); return 0; }
#define ACC(x) (*({ if (!sme_depth) die("channel list used without the SME lock"); &(x); }))
struct csr_channel { uint8_t numChannels; uint32_t channel_freq_list[100]; };
#define MAC_CONTEXT(h) ((struct mac_context *)(h))
"""
OLD = r"""
typedef struct tagCsrChannelInfo { uint8_t numOfChannels; uint32_t *freq_list; } tCsrChannelInfo;
typedef struct { struct { tCsrChannelInfo specific_, pref_; } cfgParams; int neighborRoamState; } tCsrNeighborRoamControlInfo, *tpCsrNeighborRoamControlInfo;
#define specific_chan_info specific_
#define pref_chan_info pref_
struct mlme { struct { bool roam_scan_offload_enabled; } lfr; } mlme_ = { { true } };
struct mac_context { struct { tCsrNeighborRoamControlInfo neighborRoamInfo[6]; struct { bool nRoamScanControl; } configParam; } roam;
	struct { struct csr_channel base_channels, occupiedChannels[6]; } scan; struct mlme *mlme_cfg; struct sme_context sme; } M = { .mlme_cfg = &mlme_ };
#define LIST M.roam.neighborRoamInfo[0].cfgParams.specific_
#define COUNT LIST.numOfChannels
#define CONTROL M.roam.configParam.nRoamScanControl
static QDF_STATUS csr_roam_update_cfg(struct mac_context *m, int v, int why)
{
	if (!rso) return QDF_STATUS_E_INVAL;
	nsent = LIST.numOfChannels; for (int i = 0; i < nsent; i++) sent[i] = LIST.freq_list[i];
	return 0;
}
static void setup(void) {}
"""
NEW = r"""
struct rso_chan_info { uint8_t num_chan; qdf_freq_t *freq_list; };
struct rso_cfg_params { struct rso_chan_info specific_, pref_; };
#define specific_chan_info specific_
#define pref_chan_info pref_
struct rso_config { struct rso_cfg_params cfg_param; struct rso_chan_info occupied_chan_lst, roam_scan_freq_lst; bool is_blacklist_deferred, is_roam_freqs_deferred; } R;
enum { WLAN_MLME_CM_ID = 60, CHANNEL_LIST_STATIC, ROAM_SCAN_OFFLOAD_START, ROAM_SCAN_OFFLOAD_UPDATE_CFG, REASON_ROAM_ABORT, REASON_ROAM_PSK_PMK_CHANGED, REASON_SUPPLICANT_DISABLED_ROAMING };
enum roam_offload_state { WLAN_ROAM_DEINIT = 1, WLAN_ROAM_INIT, WLAN_ROAM_RSO_ENABLED, WLAN_ROAM_RSO_STOPPED, WLAN_ROAMING_IN_PROG, WLAN_ROAM_SYNCH_IN_PROG };
enum band_info { BAND_ALL }; static int rstate, held;   /* rstate 0: rso says it */
struct cm_roam_values_copy { uint32_t uint_value; int32_t int_value; bool bool_value; struct rso_chan_info chan_info; };
struct wlan_roam_scan_channel_list { uint32_t vdev_id; uint8_t chan_count; uint32_t chan_freq_list[100]; uint8_t chan_cache_type; };
struct wlan_objmgr_psoc { int x; }; struct wlan_objmgr_vdev { int x; } V; struct wlan_objmgr_pdev { int x; };
struct mlme { struct { uint32_t band_capability; } gen; struct { bool roam_scan_offload_enabled; struct { bool roam_scan_control; } rso_user_config; } lfr; };
struct wlan_mlme_psoc_ext_obj { struct mlme cfg; } X = { { { 7 }, { true } } };
struct mac_context { struct { struct csr_channel base_channels; } scan; struct mlme *mlme_cfg; struct wlan_objmgr_psoc *psoc; struct wlan_objmgr_pdev *pdev; struct sme_context sme; } M = { .mlme_cfg = &X.cfg };
#define LIST R.cfg_param.specific_
#define COUNT LIST.num_chan
#define CONTROL X.cfg.lfr.rso_user_config.roam_scan_control
enum roam_cfg_param { ROAM_SPECIFIC_CHAN, ROAM_PREFERRED_CHAN, ROAM_BAND };
enum channel_state { CHANNEL_STATE_DISABLE, CHANNEL_STATE_ENABLE, CHANNEL_STATE_INVALID };
struct regulatory_channel { uint32_t center_freq; };
#define mlme_get_psoc_ext_obj(p) (&X)
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, v, i) (ref_get(), &V)
#define wlan_objmgr_get_vdev_by_id_from_pdev(p, v, i) (ref_get(), &V)
#define wlan_objmgr_vdev_release_ref(v, i) ((void)refs--)
#define wlan_vdev_get_pdev(v) NULL
#define wlan_cm_get_rso_config(v) (&ACC(R))
static QDF_STATUS cm_roam_acquire_lock(struct wlan_objmgr_vdev *v) { cm_depth++; return 0; }
static void cm_roam_release_lock(struct wlan_objmgr_vdev *v) { cm_depth--; }
#define MLME_IS_ROAM_STATE_RSO_ENABLED(p, v) (rstate ? rstate == WLAN_ROAM_RSO_ENABLED : rso)
#define wlan_vdev_get_id(v) 0
#define wlan_vdev_get_psoc(v) NULL
#define wlan_pdev_get_psoc(v) NULL
#define mlme_info NOP
#define wmi_err NOP
#define target_if_err NOP
#define cm_dump_freq_list(c) ((void)0)
static QDF_STATUS wlan_cm_roam_cfg_get_value(struct wlan_objmgr_psoc *p, uint8_t v, enum roam_cfg_param t, struct cm_roam_values_copy *c) { c->uint_value = 7; return 0; }
#define ucfg_reg_get_band(p, b) (*(b) = 7)
static enum channel_state wlan_reg_get_channel_state_for_freq(void *p, uint32_t f) { return !f ? CHANNEL_STATE_INVALID : f == c2f(disabled) ? CHANNEL_STATE_DISABLE : CHANNEL_STATE_ENABLE; }
static QDF_STATUS wlan_reg_get_current_chan_list(void *p, struct regulatory_channel *l) { int n = 0; for (int c = 1; c < 170; c++) if (c2f(c)) l[n++].center_freq = c2f(c); return 0; }
#define cm_is_ese_assoc(r) false
#define wlan_reg_band_bitmap_to_band_info(b) BAND_ALL
#define cm_is_dfs_unsafe_extra_band_chan(v, m, f, b) false
#define cm_fetch_ch_lst_from_received_list(v, m, r, c) die("the list of an ESE AP is used")
#define cm_fetch_ch_lst_from_occupied_lst(v, m, r, c, w) ((void)0)
#define cm_fetch_valid_ch_lst(v, m, c) (printf("BAD no list of the user is left\n"), 0)
static bool wlan_is_channel_present_in_list(uint32_t *l, uint32_t n, uint32_t f) { while (n) if (l[--n] == f) return true; return false; }
/* the way to the firmware: real down to the WMI command, fw_send() is what WMI and the firmware do with it */
typedef struct wmi_unified { struct { QDF_STATUS (*send_roam_scan_offload_chan_list_cmd)(struct wmi_unified *, struct wlan_roam_scan_channel_list *); } *ops; } *wmi_unified_t;
static bool no_ops, no_wmi; static QDF_STATUS refuse;
static QDF_STATUS fw_send(wmi_unified_t w, struct wlan_roam_scan_channel_list *c)
{
	if (!cm_depth && !held) die("roam list sent without the roam lock");
	/* only an empty static list has a meaning: firmware forgets the specific channels */
	if (!c->chan_count && c->chan_cache_type != CHANNEL_LIST_STATIC) printf("BAD an empty list is sent\n");
	if (refuse) return refuse;
	nsent = c->chan_count; memcpy(sent, c->chan_freq_list, sizeof(c->chan_freq_list)); return 0;
}
static __typeof__(*((wmi_unified_t)0)->ops) wmi_ops = { fw_send }; static struct wmi_unified W = { &wmi_ops };
#define target_if_cm_roam_get_wmi_handle_from_vdev(v) (no_wmi ? NULL : &W)
static QDF_STATUS target_if_cm_roam_update_freqs(struct wlan_objmgr_vdev *vdev, struct wlan_roam_scan_channel_list *req);
struct wlan_cm_roam_tx_ops { QDF_STATUS (*send_roam_frequencies)(struct wlan_objmgr_vdev *, struct wlan_roam_scan_channel_list *); } TX = { target_if_cm_roam_update_freqs };
#define wlan_cm_roam_get_tx_ops_from_vdev(v) (no_ops ? NULL : &TX)
/* the roam state machine */
static int sup_off, op_bits;
#define wlan_mlme_get_roam_scan_offload_enabled(p, o) (*(o) = true)
#define mlme_get_supplicant_disabled_roaming(p, v) sup_off
#define mlme_get_operations_bitmap(p, v) op_bits
#define mlme_get_roam_state(p, v) rstate
#define mlme_set_roam_state(p, v, s) (rstate = (s))
#define cm_roam_switch_to_init(p, v, ...) (rstate = WLAN_ROAM_INIT, 0)
#define wlan_mlme_is_pmk_set_deferred(p, v) false
#define wlan_mlme_defer_pmk_set_in_roaming(p, v, d) ((void)0)
#define cm_roam_state_change(p, v, s, r, x, y) (rstate = (s), 0)
/* the blacklist which goes the same way has its own test, test-blacklist-replace.py */
#define cm_roam_undo_failed_start(p, v, o, ...) (rstate = WLAN_ROAM_RSO_STOPPED)
#define cm_roam_note_failed_init NOP
#define cm_roam_retry_blacklist(p, v) do { } while (0)
static QDF_STATUS cm_roam_send_rso_cmd(struct wlan_objmgr_psoc *p, uint8_t v, uint8_t c, uint8_t r);
#define wlan_roam_update_cfg(p, v, w) QDF_STATUS_SUCCESS
#define cm_is_vdev_connected(v) true
#define wlan_reg_set_chan_list_pending(p) ((void)0)
void cm_flush_roam_channel_list(struct rso_chan_info *channel_info);
#define wlan_cm_flush_roam_channel_list cm_flush_roam_channel_list
static void setup(void) {}
"""
FAILURES = r"""
static QDF_STATUS cm_roam_send_rso_cmd(struct wlan_objmgr_psoc *p, uint8_t v, uint8_t c, uint8_t r)
{
	struct wlan_roam_scan_channel_list l = {0}; QDF_STATUS s;
	cm_fill_rso_channel_list(p, &V, &R, &l, r); s = wlan_cm_tgt_send_roam_freqs(p, v, &l);
	if (!s && start_clears) R.is_roam_freqs_deferred = false;
	return s;
}
struct lists { int n[2]; uint32_t l[2][100]; };
static struct lists host(void) { struct lists h = {0}; struct rso_chan_info *c[2] = { &R.cfg_param.specific_, &R.cfg_param.pref_ };
	for (int i = 0; i < 2; i++) { h.n[i] = c[i]->num_chan; if (h.n[i] && !c[i]->freq_list) { printf("BAD a count without a list\n"); h.n[i] = 0; } for (int j = 0; j < h.n[i]; j++) h.l[i][j] = c[i]->freq_list[j]; } return h; }
static int same(const uint32_t *a, int n, const uint32_t *b, int m) { return n == m && !memcmp(a, b, n * sizeof(*a)); }
/* the firmware has the list which the host uses */
static bool agree(void) { struct lists h = host(); int i = !h.n[0]; return same(h.l[i], h.n[i], sent, nsent); }
static void old(struct rso_chan_info *c, int a, int b) { cm_flush_roam_channel_list(c); c->freq_list = qdf_mem_malloc(8); c->num_chan = 2; c->freq_list[0] = c2f(a); c->freq_list[1] = c2f(b); }
static void reset(int state)
{
	fail_at = no_ops = no_wmi = refuse = sup_off = op_bits = 0; rstate = state; R.is_roam_freqs_deferred = false; X.cfg.lfr.roam_scan_offload_enabled = true;
	old(&R.cfg_param.specific_, 36, 40); old(&R.cfg_param.pref_, 1, 6); nsent = 2; sent[0] = c2f(36); sent[1] = c2f(40);
}
static int set(int kind)
{
	struct hdd_adapter a = { 0, &H }; char out[600]; struct hdd_priv_data p = { out, 0, sizeof(out) }; int r; uint32_t f[100] = { c2f(11) }; struct cm_roam_values_copy c = {0};
	if (!kind) { uint8_t *s = (uint8_t *)strdup("SETROAMSCANCHANNELS 3 36 44 48"); r = hdd_drv_cmd_process(&a, s, &p); free(s); return r; }
	c.chan_info.freq_list = f; c.chan_info.num_chan = 1; sme_depth++; r = wlan_cm_roam_cfg_set_value(NULL, 0, ROAM_PREFERRED_CHAN, &c); sme_depth--; return r;
}
static bool is_new(int kind) { struct lists h = host(); uint32_t s[] = { c2f(36), c2f(44), c2f(48) }, p[] = { c2f(1), c2f(6), c2f(11) }; return kind ? !h.n[0] && same(h.l[1], h.n[1], p, 3) : same(h.l[0], h.n[0], s, 3); }
static int enable(void) { sme_depth++; held++; /* an abort is dropped in a roam synch, its end starts RSO */ int r = cm_roam_switch_to_rso_enable(NULL, 0, rstate == WLAN_ROAMING_IN_PROG ? REASON_ROAM_ABORT : 0); held--; sme_depth--; return r; }
static int cases;
#define CHECK(c, ...) do { cases++; if (!(c)) { printf("BAD %s, %s, %s: ", KIND[kind], STATE[state], at); printf(__VA_ARGS__); printf("\n"); } } while (0)
static bool arm(int k, char *at)
{
	static const struct { const char *n; int ops, wmi, refuse; } P[] = { { "no roam tx ops", 1 }, { "no WMI handle", 0, 1 }, { "send refused with E_INVAL", 0, 0, QDF_STATUS_E_INVAL },
		{ "send refused with E_BUSY", 0, 0, QDF_STATUS_E_BUSY }, { "send refused with E_NOMEM", 0, 0, QDF_STATUS_E_NOMEM }, { "send refused with E_FAILURE", 0, 0, QDF_STATUS_E_FAILURE } };
	if (k >= 6) { fail_at = k - 5; sprintf(at, "allocation %d fails", fail_at); return true; }
	no_ops = P[k].ops; no_wmi = P[k].wmi; refuse = P[k].refuse; strcpy(at, P[k].n); return false;
}
static int failures(void)
{
	static const char *KIND[] = { "specific list", "preferred list", "band change" }, *STATE[] = { "", "deinit", "init", "enabled", "stopped", "roaming", "roam synch" }; char at[60]; struct lists b, h; int r;
	for (int kind = 0; kind < 2; kind++) for (int state = 1; state <= 6; state++) {
		bool on = state == WLAN_ROAM_RSO_ENABLED;
		for (int k = -1; k < 40; k++) {
			bool mem = false; reset(state); b = host(); strcpy(at, "no failure"); if (k >= 0) mem = arm(k, at);
			r = set(kind); if (mem && fail_at) break;
			bool stored = !on && (kind ? r == QDF_STATUS_E_INVAL : !r); h = host();
			if (!on) CHECK(nsent == 2, "something was sent");
			if (!r && on) { CHECK(is_new(kind), "success, but the host has another list"); CHECK(agree(), "success, but the firmware has another list"); }
			else if (stored) CHECK(is_new(kind), "stored, but the host has another list");
			else { CHECK(!memcmp(&b, &h, sizeof(b)), "error %d, but the host lost its list", r); CHECK(agree(), "error %d, but the firmware has another list", r); }
			CHECK(kind == 0 || !on || r != QDF_STATUS_E_INVAL, "a failed send looks like a stored list");
			if (k < 0 || (!on && !mem)) CHECK(!r || stored, "refused with %d", r);
			CHECK(live == !!h.n[0] + !!h.n[1], "%d lists in memory", live);
			/* the same command once more, with everything in order; then roaming comes back */
			fail_at = no_ops = no_wmi = refuse = 0; r = set(kind); CHECK(is_new(kind) && (!on || agree()), "the next command does not help");
			if (on) continue;
			refuse = QDF_STATUS_E_BUSY; r = enable(); CHECK(r && !agree(), "a list which roaming cannot send is not reported");
			refuse = 0; if (state == WLAN_ROAMING_IN_PROG) rstate = WLAN_ROAM_RSO_STOPPED;
			r = enable(); CHECK(!r && rstate == WLAN_ROAM_RSO_ENABLED && agree(), "stored, but not sent when roaming comes back");
			CHECK(!R.is_roam_freqs_deferred, "still marked as not sent");
		}
		if (on) continue;
		strcpy(at, "no failure"); reset(state); set(kind); r = enable(); CHECK(!r && agree(), "stored, but not sent when roaming comes back");
		strcpy(at, "roaming stays off"); reset(state); set(kind); op_bits = 1; enable(); CHECK(nsent == 2, "sent while roaming is off"); op_bits = 0; r = enable(); CHECK(!r && agree(), "stored, but not sent at the next start");
		strcpy(at, "offload is off"); reset(state); X.cfg.lfr.roam_scan_offload_enabled = false; r = set(kind); CHECK(!r && is_new(kind), "result %d", r);
	}
	for (int kind = 2, state = WLAN_ROAM_RSO_ENABLED, k = -1; k < 40; k++) {
		bool mem = false; reset(state); nsent = 0; strcpy(at, "no failure"); if (k >= 0) mem = arm(k, at);
		sme_depth++; r = wlan_cm_set_roam_band_update(NULL, 0); sme_depth--; if (mem && fail_at) break;
		CHECK(!r ? agree() : !nsent, "result %d, but the firmware has %d channels", r, nsent); if (k < 0) CHECK(!r, "refused with %d", r); CHECK(live == 2, "%d lists in memory", live);
	}
	if (sme_depth || cm_depth || refs) die("a lock or a reference is left");
	printf("CASES %d\n", cases); return 0;
}
"""
MAIN = r"""
static void show(const char *w, const uint32_t *l, int n) { printf("%s", w); for (int i = 0; i < n; i++) printf(" %d", f2c(l[i])); printf("|"); }
static void one(int k, const char *cmd, int len)
{
	struct hdd_adapter a = { 0, &H }; char out[600]; struct hdd_priv_data p = { out, 0, sizeof(out) };
	uint8_t *c = calloc(1, len + 1); int r;
	memcpy(c, cmd, len); nsent = -1; r = hdd_drv_cmd_process(&a, c, &p); free(c);
	printf("%d|%d|%d|", k, r, CONTROL); show("list", LIST.freq_list, COUNT); show(nsent < 0 ? "none" : "sent", sent, nsent < 0 ? 0 : nsent);
	c = (uint8_t *)strdup("GETROAMSCANCHANNELS"); memset(out, 0, sizeof(out)); r = hdd_drv_cmd_process(&a, c, &p); free(c);
	printf("%d %s\n", r, r ? "" : out);
	if (sme_depth || cm_depth || refs) die("a lock or a reference is left");
}
int main(int argc, char **argv)
{
	int n = 0; setup(); H.mac_handle = &M; H.pdev = &H;
	for (int c = 1; c < 170; c++) if (c2f(c)) M.scan.base_channels.channel_freq_list[n++] = c2f(c);
	M.scan.base_channels.numChannels = n;
	if (argc > 1 && !strcmp(argv[1], "failures")) return failures();
	if (argc > 1) { fwlist = true; fwcount = atoi(argv[1]); one(0, "SETROAMSCANCHANNELS 1 36", 24); return 0; }
	for (int m = 0; m < 2; m++) {
		rso = m;
		for (unsigned i = 0; i < sizeof(T) / sizeof(*T); i++) one(m * 1000 + i, T[i].c, T[i].n);
	}
}
"""
S = "SETROAMSCANCHANNELS"
every = [*range(1, 15), *range(36, 65, 4), *range(100, 141, 4), *range(149, 166, 4)]
CASES = [f"{S} 4 36 40 44 48", f"{S} 1 6", f"{S} 3 36 40 44 48", f"{S} 5 36 40 44 48", f"{S} 0", f"{S} 0 36", S, S + " ", S + "  2  1   11", f"{S} 2 36 37",
         f"{S} 1 173", f"{S} 1 174", f"{S} 101 36", f"{S} 2 11 1", f"{S} 3 36 36 40", f"{S} 2 36 144", f"{S} 1 144", f"{S} -1 36", f"{S} 2 36 -40", f"{S} x",
         "setroamscanchannels 2 1 6", S + "X 1 36", f"{S} {len(every)} " + " ".join(map(str, every)), f"{S} 1 36\n",
         S + " \x04\x24\x28\x2c\x30", S + " \x02\x01\x06", S + " \x03\x24\x28", S + " \x01\x25", S + " \x01\xae", S + " \x65" + "\x24" * 101, S + " \x04\x24\x28\x2c\x95"]
DIFFERENT = {15: "only the allowed channel is kept", 16: "a list without an allowed channel is refused"}   # 144 is disabled by the country
arr = "static const struct { const char *c; int n; } T[] = {\n" + "".join("\t{ \"%s\", %d },\n" % ("".join("\\%03o" % ord(x) for x in c), len(c)) for c in CASES) + "};\n"
def run(kind, text, *arg):
    text = PRE + kind + text + arr + (FAILURES if kind is NEW else "static int failures(void) { return 0; }\n") + MAIN
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["clang", "-std=gnu11", "-w", "-Werror=implicit-function-declaration", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-x", "c", "-", "-o", d + "/t"], input=text, text=True, check=True)
        p = subprocess.run([d + "/t", *arg], capture_output=True, text=True, timeout=60, errors="replace", env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    bad = [] if p.returncode == 0 else [(re.search(r"FAULT .*|ERROR: .*|runtime error: .*", p.stdout + p.stderr) or [p.stderr[-200:]])[0]]
    if arg == ("failures",):
        n = re.search(r"^CASES (\d+)$", p.stdout, re.M); assert n or bad, p.stdout[-300:]
        return int(n.group(1)) if n else 0, bad + re.findall(r"^BAD (.*)$", p.stdout, re.M)
    rows = {}
    for l in p.stdout.splitlines():
        f = l.split("|")
        if len(f) == 6: rows[int(f[0])] = f[1:]
    return rows, bad
chans = lambda s: sorted(set(map(int, s.split()[1:])))
def answer(s): p = s.split(); return (p[0], p[1] if len(p) > 1 else "", tuple(sorted(set(map(int, p[3:])))), len(p) < 3 or int(p[2]) == len(p) - 3)
def judge(rows, bad, ref):
    bad = list(bad); kept = {}
    for k in ref:
        i = k % 1000; name = repr(CASES[i][:40]) + (" while roaming" if k >= 1000 else " before roaming")
        if k not in rows: bad.append(name + ": no result"); continue
        n, o = rows[k], ref[k]
        if i in DIFFERENT:
            ok = (n[0] == "0" and chans(n[2]) == [36]) if i == 15 else (n[0] == "-22" and n[2] == kept[k >= 1000])
        else:
            ok = n[0] == o[0] and n[1] == o[1] and chans(n[3]) == chans(o[3]) and n[3][:4] == o[3][:4]
            # after a refused list both keep what they had; that differs only behind the two cases above
            if o[0] == "0": ok = ok and chans(n[2]) == chans(o[2])
            else: ok = ok and n[2] == kept.get(k >= 1000, "list")
            a, b = answer(n[4]), answer(o[4])
            ok = ok and a[3] and a[:2] == b[:2] and (o[0] != "0" or a[2] == b[2] or not b[3])      # 5.4 cuts a long answer
        kept[k >= 1000] = n[2]
        if k == 999: kept[True] = n[2]
        if not ok: bad.append(f"{name}: {n}, 5.4: {o}")
    return bad
ref, obad = run(OLD, old_code()); assert not obad and len(ref) == 2 * len(CASES), obad
text = new_code()
checks = 0
def whole(text):
    global checks
    rows, bad = run(NEW, text)
    # the first case while roaming follows the last one before it
    bad = judge(rows, bad, ref)
    for count in ("3", "100", "101", "255", "300"):     # the firmware's own count
        r2, b2 = run(NEW, text, count); got = r2.get(0, ["", "", "", "", ""])[4].split()
        want = min(int(count), 100)
        if b2 or len(got) != want + 3 or got[2] != str(want): bad.append(f"firmware reports {count} channels: {b2 or ' '.join(got)[:60]}")
    checks, b3 = run(NEW, text, "failures")
    return rows, bad + b3
rows, bad = whole(text)
for k in (0, 1000, 22, 24, 15, 16):
    if k in rows: print(f"  {CASES[k % 1000][:40]!r} roaming={k // 1000}\n    5.4  {ref[k]}\n    here {rows[k]}")
print(f"{'FAIL' if bad else 'PASS'} {len(ref)} commands against 5.4, 5 firmware lists and {checks} checks of failures, {len(bad)} wrong"); print("".join("  " + b[:300] + "\n" for b in bad[:12]), end="")
if bad: sys.exit(1)
SET = fn(r(src + "components/umac/mlme/connection_mgr/dispatcher/src/wlan_cm_roam_api.c"), "cm_set_roam_scan_channel_list"); assert SET.count("is_roam_freqs_deferred = true;") == 1
PLANTS = {
    "a list set before roaming is an error": ("\tif (status == QDF_STATUS_E_INVAL)\n\t\tstatus = QDF_STATUS_SUCCESS;", ""),
    "no SME lock around the change": ("\tstatus = sme_acquire_global_lock(&mac->sme);\n\tif (QDF_IS_STATUS_ERROR(status))\n\t\treturn status;\n\n\tstatus = wlan_cm_roam_cfg_set_value",
                                      "\tsme_depth--;\n\tstatus = wlan_cm_roam_cfg_set_value"),
    "roam scan control stays off": ("sme_set_roam_scan_control(mac_handle, sessionId, true)", "sme_set_roam_scan_control(mac_handle, sessionId, false)"),
    "firmware count not limited": ("QDF_MIN(priv->roam_ch.num_channels,\n\t\t\t\tWNI_CFG_VALID_CHANNEL_LIST_LEN)", "priv->roam_ch.num_channels"),
    "a list with spaces is read as binary": (" && !isspace(*cursor)", ""),
    "channels not validated": ("if (!sme_validate_channel_list(", "if (0 && !sme_validate_channel_list("),
    "answer cut like in a short buffer": ("char extra[512]", "char extra[128]"),
    "no memory for the new list is not reported": ("\t\t\t\t\t\t     num_chan);\n\tif (QDF_IS_STATUS_ERROR(status))\n\t\treturn status;", "\t\t\t\t\t\t     num_chan);"),
    "a refused send is a success": ("\tif (QDF_IS_STATUS_ERROR(status)) {\n\t\t/* Firmware goes on", "\tstatus = 0;\n\tif (QDF_IS_STATUS_ERROR(status)) {\n\t\t/* Firmware goes on"),
    "a refused send with E_INVAL is a stored list": ("\t\tif (status == QDF_STATUS_E_INVAL)\n\t\t\tstatus = QDF_STATUS_E_FAILURE;\n", ""),
    "the host keeps a specific list which was not sent": ("\t\tcfg->specific_chan_info = old_specific;\n", ""),
    "the old preferred list does not come back": ("\t\tcfg->pref_chan_info = old_pref;\n", ""),
    "the replaced list stays in memory": ("\tcm_flush_roam_channel_list(preferred ? &old_pref : &old_specific);\n", ""),
    "an aborted roam does not send the list": ("\t\tif (new_roam_state == WLAN_ROAM_RSO_ENABLED)\n\t\t\treturn", "\t\tif (0)\n\t\t\treturn"),
    "a list set during a roam is not marked": (SET, SET.replace("\t\trso_cfg->is_roam_freqs_deferred = true;\n", "")),
    "no memory for a band change is a success": ("\tif (!freq_list)\n\t\treturn QDF_STATUS_E_NOMEM;\n\n\tfor (i = 0; i < cached", "\tif (!freq_list)\n\t\treturn QDF_STATUS_SUCCESS;\n\n\tfor (i = 0; i < cached"),
    "a refused band change is a success": ("\t\tstatus = wlan_cm_tgt_send_roam_freqs(psoc, vdev_id, &chan_info);\n\trso_cfg", "\t\twlan_cm_tgt_send_roam_freqs(psoc, vdev_id, &chan_info);\n\trso_cfg"),
}
for name, (a, b) in PLANTS.items():
    assert text.count(a) == 1, "cannot plant: " + name
    n = whole(text.replace(a, b))[1]; print(f"{'PASS' if n else 'FAIL'} planted '{name}': {len(n)} wrong, first: {(n or ['-'])[0][:110]}"); bad += [] if n else [name]
sys.exit(bool(bad))
