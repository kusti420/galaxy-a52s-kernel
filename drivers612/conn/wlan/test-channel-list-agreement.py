#!/usr/bin/env python3
"""After a band, FCC, country or roam scan change everybody has the same channels: the regulatory list, HDD (wiphy, band, country), the policy
manager, SME, the scan list of the firmware and its roam lists. Compiles the real functions from the HDD command down to the callbacks, the
country work, SME, WMA and the roam code, and the arrival of a list from the firmware. Then: each failure on the way (memory, queue, references,
every firmware command), the first list after load, and a second change at every point of the first one (a real second thread which waits for locks).
Rule: a success without a later failure means that everybody agrees; after any failure the same command once more brings everybody together.
Usage: test-channel-list-agreement.py SRC (SRC: bsp612/round/wlan/source.sh)"""
import os, re, subprocess, sys, tempfile
src = sys.argv[1]
r = lambda p: open(os.path.join(src, p), errors="replace").read()
def fn(text, name, need=True):
    m = re.search(r"^[a-zA-Z][\w \*]*(?:\n)?\b" + name + r"\([^;{]*\)\n\{.*?^\}\n", text, re.M | re.S)
    assert m or not need, name + " is missing"
    return re.sub(r"^static inline\b", "static", m.group()) if m else ""
REG, CM, Q = "qca-wifi-host-cmn/umac/regulatory/", "qcacld-3.0/components/umac/mlme/connection_mgr/", "qcacld-3.0/core/"
def code():
    cb, ut, bl = r(REG + "core/src/reg_callbacks.c"), r(REG + "core/src/reg_utils.c"), r(REG + "core/src/reg_build_chan_list.c")
    uc, sv = r(REG + "dispatcher/src/wlan_reg_ucfg_api.c"), r(REG + "dispatcher/src/wlan_reg_services_api.c")
    api, off, sme = r(CM + "dispatcher/src/wlan_cm_roam_api.c"), r(CM + "core/src/wlan_cm_roam_offload.c"), r(Q + "sme/src/common/sme_api.c")
    hdd, csr, wma = r(Q + "hdd/src/wlan_hdd_regulatory.c"), r(Q + "sme/src/csr/csr_api_roam.c"), r(Q + "wma/src/wma_scan_roam.c")
    load = re.search(r"^struct reg_sched_payload \{.*?^\};\n", r(REG + "dispatcher/inc/reg_services_public_struct.h"), re.M | re.S).group()
    part = [load]
    for n, need in (("reg_call_chan_change_cbks", 1), ("reg_alloc_and_fill_payload", 1), ("reg_drop_payload", 0), ("reg_chan_change_flush_cbk_sb", 1),
                    ("reg_sched_chan_change_cbks_sb", 1), ("reg_send_scheduler_msg_sb", 1), ("reg_chan_change_flush_cbk_nb", 1), ("reg_sched_chan_change_cbks_nb", 1),
                    ("reg_send_scheduler_msg_nb", 1), ("reg_announce_chan_list", 0), ("reg_send_changed_chan_list", 0), ("reg_set_chan_list_pending", 0), ("reg_send_pending_chan_list", 0)):
        part.append(fn(cb, n, need))
    part += [fn(ut, n, n != "reg_resend_country_chan_list") for n in ("reg_resend_country_chan_list", "reg_set_country", "reg_set_band", "reg_get_band", "reg_set_fcc_constraint", "reg_change_pdev_for_config")]
    part += [fn(bl, "reg_propagate_mas_chan_list_to_pdev"), fn(uc, "ucfg_reg_send_pending_chan_list", False), fn(sv, "wlan_reg_set_chan_list_pending", False), fn(sv, "wlan_reg_recompute_current_chan_list")]
    part += [fn(off, "cm_flush_roam_channel_list"), fn(off, "cm_roam_send_deferred_freqs")]
    part += [fn(api, n) for n in ("wlan_roam_update_cfg", "cm_modify_chan_list_based_on_band", "cm_create_bg_scan_roam_channel_list", "cm_remove_disabled_channels", "cm_append_pref_chan_list",
                                  "cm_update_roam_scan_channel_list", "cm_roam_refine_channels", "wlan_cm_set_roam_band_update")]
    part += [fn(api, n, False) for n in ("wlan_cm_send_deferred_roam_freqs", "wlan_cm_clear_roam_scan_channels")]
    part += [fn(csr, "csr_update_channel_list"), fn(wma, "wma_update_channel_list")]
    part += [fn(sme, n) for n in ("sme_generic_change_country_code", "sme_handle_generic_change_country_code", "sme_set_roam_scan_control")]
    part += [fn(hdd, n) for n in ("hdd_reg_set_country", "hdd_reg_set_band", "hdd_country_change_update_sta", "__hdd_country_change_work_handle", "hdd_regulatory_dyn_cbk")]
    part += [fn(r(Q + "hdd/src/wlan_hdd_ioctl.c"), "drv_cmd_set_roam_scan_control")]
    return "".join(part)
PRE = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int QDF_STATUS; typedef void *mac_handle_t; typedef uint32_t qdf_freq_t; typedef void *qdf_device_t_;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM, QDF_STATUS_E_BUSY, QDF_STATUS_E_FAULT, QDF_STATUS_E_NOSUPPORT };
enum { REG_BAND_2G, REG_BAND_5G, REG_BAND_6G, NUM_CHANNELS = 5, REG_ALPHA2_LEN = 2, WMI_HOST_PDEV_ID_SOC = 255, WLAN_UMAC_COMP_REGULATORY = 1, WLAN_UMAC_VDEV_ID_MAX = 255,
       WLAN_REGULATORY_SB_ID, WLAN_REGULATORY_NB_ID, WLAN_MLME_NB_ID, WLAN_MLME_CM_ID, WLAN_LEGACY_SME_ID, QDF_MODULE_ID_REGULATORY, QDF_MODULE_ID_TARGET_IF, QDF_MODULE_ID_OS_IF,
       QDF_MODULE_ID_SME, QDF_MODULE_ID_WMA, QDF_MODULE_ID_QDF_DEVICE, QDF_MODULE_ID_SCAN, REG_MAX_CHAN_CHANGE_CBKS = 3, WLAN_MAX_VDEVS = 6, CFG_VALID_CHANNEL_LIST_LEN = 100,
       REASON_FLUSH_CHANNEL_LIST, REASON_CHANNEL_LIST_CHANGED, ROAM_SCAN_OFFLOAD_UPDATE_CFG, CHANNEL_LIST_STATIC, CHANNEL_LIST_DYNAMIC,
       eWNI_SME_GENERIC_CHANGE_COUNTRY_CODE, WMA_UPDATE_CHAN_LIST_REQ, BAND_2G, BAND_5G, STA_ROAM_POLICY_DFS_DISABLED, MODE_11G, MODE_11A, WMA_2_4_GHZ_MAX_FREQ = 3000,
       MAX_PWR_FCC_CHAN_12 = 2, MAX_PWR_FCC_CHAN_13 = 2, eCSR_CFG_DOT11_MODE_AUTO, eCSR_CFG_DOT11_MODE_11AC, eCSR_CFG_DOT11_MODE_11AC_ONLY, eCSR_CFG_DOT11_MODE_11N,
       eCSR_CFG_DOT11_MODE_11N_ONLY, eCSR_CFG_DOT11_MODE_11AX, eCSR_CFG_DOT11_MODE_11AX_ONLY, NL80211_BAND_2GHZ, NL80211_BAND_5GHZ, NL80211_BAND_6GHZ };
enum direction { NORTHBOUND, SOUTHBOUND };
enum country_src { SOURCE_UNKNOWN, SOURCE_QUERY, SOURCE_CORE, SOURCE_DRIVER, SOURCE_USERSPACE, SOURCE_11D };
enum channel_state { CHANNEL_STATE_DISABLE, CHANNEL_STATE_ENABLE, CHANNEL_STATE_DFS, CHANNEL_STATE_INVALID };
enum scm_scan_status { SCAN_NOT_IN_PROGRESS, SCAN_IS_ACTIVE, SCAN_IS_ACTIVE_AND_PENDING };
enum roam_cfg_param { ROAM_BAND };
#define BIT(n) (1u << (n))
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define NOP(...) ((void)0)
#define hdd_err NOP
#define hdd_debug NOP
#define reg_err NOP
#define reg_info NOP
#define reg_debug NOP
#define reg_alert NOP
#define sme_err NOP
#define sme_debug NOP
#define sme_nofl_debug NOP
#define mlme_err NOP
#define mlme_debug NOP
#define wma_err NOP
#define wma_debug NOP
#define QDF_TRACE NOP
#define MTRACE(x) ((void)0)
#define FL(x) x
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
static void die(const char *w) { printf("FAULT %s\n", w); fflush(stdout); _Exit(3); }
/* two threads, one runs at a time. The second one starts at the given point of the first one and waits only for locks. */
static pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int turn, count, start_at, second; static bool running, blocked; static __thread int me;
static unsigned long switches;
static void give(int t) { switches++; pthread_mutex_lock(&mx); turn = t; pthread_cond_broadcast(&cv); while (turn != me) pthread_cond_wait(&cv, &mx); pthread_mutex_unlock(&mx); }
static void do_second(void);
static void *thread(void *a) { me = 1; pthread_mutex_lock(&mx); while (turn != 1) pthread_cond_wait(&cv, &mx); pthread_mutex_unlock(&mx); do_second(); pthread_mutex_lock(&mx); running = false; turn = 0; pthread_cond_broadcast(&cv); pthread_mutex_unlock(&mx); return NULL; }
static void point(void) { if (me || !start_at || ++count != start_at) return; pthread_t t; running = true; if (pthread_create(&t, NULL, thread, NULL)) die("no thread"); pthread_detach(t); give(1); }
typedef struct { int owner, depth; bool there; } qdf_mutex_t;
static QDF_STATUS qdf_mutex_acquire(qdf_mutex_t *l)
{
	if (!l->there) die("a lock is used which does not exist");
	while (l->depth && l->owner != me) { if (me) { blocked = true; give(0); } else if (!running || blocked) die("deadlock"); else give(1); }
	if (me) blocked = false;
	l->owner = me; l->depth++; return 0;
}
static void qdf_mutex_release(qdf_mutex_t *l) { if (l->depth < 1 || l->owner != me) die("a lock is released which is not held"); l->depth--; if (!l->depth && !me) { if (running && blocked) give(1); point(); } }
/* the n-th use of one of these fails */
enum { MEM, POST, PSOCREF, PDEVREF, ROAM, RSO, SCANLIST, COUNTRY, WAYS };
static int fail[WAYS], live, refs; static bool failed;
static bool hit(int w) { return fail[w] && !--fail[w] && (failed = true); }
static void *qdf_mem_malloc(size_t n) { if (hit(MEM)) return NULL; __atomic_add_fetch(&live, 1, 0); return calloc(1, n ? n : 1); }
static void qdf_mem_free(void *p) { live -= p != NULL; free(p); }
struct wlan_objmgr_psoc { int x; } psoc_; struct wlan_objmgr_pdev { int x; } pdev_; struct wlan_objmgr_vdev { int x; } vdev_;
#define wlan_objmgr_psoc_try_get_ref(p, i) (hit(PSOCREF) ? QDF_STATUS_E_FAILURE : (refs++, 0))
#define wlan_objmgr_pdev_try_get_ref(p, i) (hit(PDEVREF) ? QDF_STATUS_E_FAILURE : (refs++, 0))
#define wlan_objmgr_psoc_release_ref(p, i) ((void)refs--)
#define wlan_objmgr_pdev_release_ref(p, i) ((void)refs--)
#define wlan_objmgr_vdev_release_ref(p, i) ((void)refs--)
static bool no_vdev, no_rso; static struct wlan_objmgr_vdev *vdev_get(void) { if (no_vdev) return NULL; refs++; return &vdev_; }
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, v, i) vdev_get()
#define wlan_objmgr_get_vdev_by_id_from_pdev(p, v, i) vdev_get()
#define wlan_vdev_get_id(v) 0
#define wlan_vdev_get_psoc(v) (&psoc_)
#define wlan_vdev_get_pdev(v) (&pdev_)
#define wlan_pdev_get_psoc(p) (&psoc_)
#define wlan_objmgr_pdev_get_pdev_id(p) 0
struct scheduler_msg { int type, reserved; void *bodyptr; QDF_STATUS (*callback)(struct scheduler_msg *), (*flush_callback)(struct scheduler_msg *); } queue[32]; static int queued, taken;
static QDF_STATUS scheduler_post_message(int a, int b, int c, struct scheduler_msg *m) { if (hit(POST)) return QDF_STATUS_E_FAILURE; if (queued == 32) die("queue"); queue[queued++] = *m; point(); return 0; }
/* the regulatory component */
struct regulatory_channel { uint32_t center_freq; enum channel_state state; int tx_power; };
static const uint32_t FREQ[NUM_CHANNELS] = { 2412, 2467, 5180, 5500, 5955 };
struct reg_rule_info { int x; };
struct mas_chan_params { struct regulatory_channel mas_chan_list[NUM_CHANNELS]; struct reg_rule_info reg_rules; };
struct wlan_regulatory_pdev_priv_obj { bool set_fcc_channel, chan_list_recvd, dfs_enabled, indoor_chan_enabled, force_ssc_disable_indoor_channel, sta_sap_scc_on_indoor_channel, chan_list_pending;
	uint32_t band_capability; struct regulatory_channel cur_chan_list[NUM_CHANNELS], mas_chan_list[NUM_CHANNELS]; qdf_mutex_t chan_list_lock; } S;
struct avoid_freq_ind_data { int freq_list, chan_list; };
typedef void (*reg_chan_change_callback)(struct wlan_objmgr_psoc *, struct wlan_objmgr_pdev *, struct regulatory_channel *, struct avoid_freq_ind_data *, void *);
struct chan_change_cbk_entry { reg_chan_change_callback cbk; void *arg; };
struct wlan_regulatory_psoc_priv_obj { bool offload_enabled, new_user_ctry_pending[2], world_country_pending[2], chan_list_recvd[2], ch_avoid_ind, ch_avoid_ext_ind; uint8_t cur_country[4]; enum country_src cc_src;
	struct mas_chan_params mas_chan_params[2]; int cbk_list_lock, avoid_freq_list, unsafe_chan_list; struct chan_change_cbk_entry cbk_list[REG_MAX_CHAN_CHANGE_CBKS];
	bool dfs_enabled, indoor_chan_enabled, force_ssc_disable_indoor_channel, sta_sap_scc_on_indoor_channel; uint32_t band_capability; } PS;
struct set_country { uint8_t country[4]; uint8_t pdev_id; };
struct wlan_lmac_if_reg_tx_ops { QDF_STATUS (*set_country_code)(struct wlan_objmgr_psoc *, void *); void (*get_phy_id_from_pdev_id)(struct wlan_objmgr_psoc *, uint8_t, uint8_t *); void (*fill_umac_legacy_chanlist)(struct wlan_objmgr_pdev *, struct regulatory_channel *); };
static uint8_t answer_[4]; static bool answer;      /* the list which the firmware is about to send */
static QDF_STATUS fw_country(struct wlan_objmgr_psoc *p, void *cc) { if (hit(COUNTRY)) return QDF_STATUS_E_FAILURE; memcpy(answer_, ((struct set_country *)cc)->country, 3); answer = true; return 0; }
static struct wlan_lmac_if_reg_tx_ops TX = { fw_country };
#define reg_get_psoc_tx_ops(p) (&TX)
#define reg_get_pdev_obj(p) (&S)
#define reg_get_psoc_obj(p) (&PS)
#define wlan_objmgr_psoc_get_comp_private_obj(p, c) (&PS)
#define IS_VALID_PDEV_REG_OBJ(p) ((p) != NULL)
#define IS_VALID_PSOC_REG_OBJ(p) ((p) != NULL)
#define REG_WORLD_ALPHA2 "00"
#define reg_is_world_alpha2(c) ((c)[0] == '0')
#define reg_is_country_code_valid(c) 0
#define reg_set_non_offload_country(p, c) 0
#define qdf_spin_lock_bh(l) ((void)0)
#define qdf_spin_unlock_bh(l) ((void)0)
static bool prefer_ext;
#define reg_check_coex_unsafe_nb_user_prefer(p) prefer_ext
static void reg_fill_freq_ext_payload(struct reg_sched_payload **p, struct wlan_regulatory_psoc_priv_obj *o);
#define reg_restore_freq_ext_ind(o) ((o)->ch_avoid_ext_ind = true)
#define reg_init_pdev_mas_chan_list(o, m) memcpy((o)->mas_chan_list, (m)->mas_chan_list, sizeof((o)->mas_chan_list))
#define reg_save_reg_rules_to_pdev(r, o) ((void)(r))
#define reg_modify_chan_list_for_japan(p) ((void)0)
#define reg_update_max_phymode_chwidth_for_pdev(p) ((void)0)
static int band_of(uint32_t f) { return f < 3000 ? REG_BAND_2G : f < 5950 ? REG_BAND_5G : REG_BAND_6G; }
static void want_list(struct regulatory_channel *l) { for (int i = 0; i < NUM_CHANNELS; i++) { l[i] = S.mas_chan_list[i]; l[i].center_freq = FREQ[i]; if (!(S.band_capability & BIT(band_of(FREQ[i])))) l[i].state = CHANNEL_STATE_DISABLE; if (FREQ[i] == 2467 && S.set_fcc_channel) l[i].tx_power = 1; } }
/* in place and in several passes, like the real one */
static void reg_compute_pdev_current_chan_list(struct wlan_regulatory_pdev_priv_obj *p)
{
	uint32_t band; point();
	for (int i = 0; i < NUM_CHANNELS; i++) { p->cur_chan_list[i] = p->mas_chan_list[i]; p->cur_chan_list[i].center_freq = FREQ[i]; }
	point(); band = p->band_capability;
	for (int i = 0; i < NUM_CHANNELS; i++) if (!(band & BIT(band_of(FREQ[i])))) p->cur_chan_list[i].state = CHANNEL_STATE_DISABLE;
	point(); if (p->set_fcc_channel) p->cur_chan_list[1].tx_power = 1;
	point();
}
static enum channel_state wlan_reg_get_channel_state_for_freq(void *p, uint32_t f) { for (int i = 0; i < NUM_CHANNELS; i++) if (FREQ[i] == f) return S.cur_chan_list[i].state; return CHANNEL_STATE_INVALID; }
static QDF_STATUS wlan_reg_get_current_chan_list(void *p, struct regulatory_channel *l) { memcpy(l, S.cur_chan_list, sizeof(S.cur_chan_list)); return 0; }
#define ucfg_reg_get_band reg_get_band
#define ucfg_reg_set_band reg_set_band
#define ucfg_reg_set_country(p, c) reg_set_country(p, (uint8_t *)(c))
static enum country_src ucfg_reg_get_cc_and_src(void *p, uint8_t *a) { memcpy(a, PS.cur_country, 3); return PS.cc_src; }
#define wlan_reg_band_bitmap_to_band_info(b) ((int)(b))
#define WLAN_REG_IS_24GHZ_CH_FREQ(f) (band_of(f) == REG_BAND_2G)
#define WLAN_REG_IS_5GHZ_CH_FREQ(f) (band_of(f) == REG_BAND_5G)
#define WLAN_REG_IS_6GHZ_CHAN_FREQ(f) (band_of(f) == REG_BAND_6G)
#define wlan_reg_is_dsrc_freq(f) false
#define wlan_reg_is_6ghz_psc_chan_freq(f) false
QDF_STATUS reg_get_band(struct wlan_objmgr_pdev *pdev, uint32_t *band_bitmap); void wlan_reg_set_chan_list_pending(struct wlan_objmgr_pdev *pdev);
/* the roam code */
struct rso_chan_info { uint8_t num_chan; qdf_freq_t *freq_list; };
struct rso_cfg_params { struct rso_chan_info specific_chan_info, pref_chan_info; };
struct rso_config { struct rso_cfg_params cfg_param; bool is_roam_freqs_deferred; } R;
struct cm_roam_values_copy { uint32_t uint_value; };
struct wlan_roam_scan_channel_list { uint32_t vdev_id; uint8_t chan_count; uint32_t chan_freq_list[100]; uint8_t chan_cache_type; };
struct rso_roam_policy_params { int dfs_mode, skip_unsafe_channels, sap_operating_band; };
struct mlme { struct { bool roam_scan_offload_enabled, early_stop_scan_enable; struct { bool roam_scan_control; struct rso_roam_policy_params policy_params; } rso_user_config; } lfr;
	struct { bool enable_pending_chan_list_req; } reg; struct { struct { bool b24ghz_band; } vht_cap_info; } vht_caps; };
struct wlan_mlme_psoc_ext_obj { struct mlme cfg; } X;
static qdf_mutex_t rso_lock, sme_lock; static uint32_t roam_mask; enum { RUNS = 1, STOPPED, ROAMING }; static int rstate; static bool connected;
struct freqs { int n; uint32_t f[NUM_CHANNELS]; }; static struct freqs fw_static, fw_dynamic, fw_scan; static int fw_power;
#define mlme_get_psoc_ext_obj(p) (&X)
#define wlan_cm_get_rso_config(v) (no_rso ? NULL : &R)
#define cm_roam_acquire_lock(v) qdf_mutex_acquire(&rso_lock)
#define cm_roam_release_lock(v) qdf_mutex_release(&rso_lock)
#define MLME_IS_ROAM_STATE_RSO_ENABLED(p, v) (rstate == RUNS)
#define cm_is_vdev_connected(v) connected
#define cm_dump_freq_list(c) ((void)0)
#define wlan_cm_roam_cfg_get_value(p, v, t, c) ((c)->uint_value = roam_mask)
#define ucfg_cm_set_roam_band_mask(p, v, b) (roam_mask = (b))
#define ucfg_cm_set_roam_band_update wlan_cm_set_roam_band_update
#define ucfg_cm_send_deferred_roam_freqs wlan_cm_send_deferred_roam_freqs
void cm_flush_roam_channel_list(struct rso_chan_info *channel_info);
#define wlan_cm_flush_roam_channel_list cm_flush_roam_channel_list
static bool good(uint32_t f) { return wlan_reg_get_channel_state_for_freq(NULL, f) == CHANNEL_STATE_ENABLE && roam_mask & BIT(band_of(f)); }
static struct freqs usable(const struct rso_chan_info *c) { struct freqs l = {0}; for (int i = 0; i < c->num_chan; i++) if (good(c->freq_list[i])) l.f[l.n++] = c->freq_list[i]; return l; }
static void cm_fill_rso_channel_list(struct wlan_objmgr_psoc *p, struct wlan_objmgr_vdev *v, struct rso_config *c, struct wlan_roam_scan_channel_list *l, uint8_t why)
{
	struct freqs f = {0}; l->chan_cache_type = CHANNEL_LIST_STATIC;
	if (c->cfg_param.specific_chan_info.num_chan) f = usable(&c->cfg_param.specific_chan_info);
	else if (why != REASON_FLUSH_CHANNEL_LIST) { l->chan_cache_type = CHANNEL_LIST_DYNAMIC; f = usable(&c->cfg_param.pref_chan_info); }
	l->chan_count = f.n; memcpy(l->chan_freq_list, f.f, sizeof(f.f));
}
static QDF_STATUS fw_roam(struct wlan_roam_scan_channel_list *l) { struct freqs *f = l->chan_cache_type == CHANNEL_LIST_STATIC ? &fw_static : &fw_dynamic; if (!rso_lock.depth) die("roam list sent without the roam lock"); memset(f, 0, sizeof(*f)); f->n = l->chan_count; memcpy(f->f, l->chan_freq_list, sizeof(f->f)); point(); return 0; }
static QDF_STATUS wlan_cm_tgt_send_roam_freqs(struct wlan_objmgr_psoc *p, uint8_t v, struct wlan_roam_scan_channel_list *l) { return hit(ROAM) ? QDF_STATUS_E_FAILURE : fw_roam(l); }
static QDF_STATUS cm_roam_send_rso_cmd(struct wlan_objmgr_psoc *p, uint8_t v, uint8_t c, uint8_t why) { struct wlan_roam_scan_channel_list l = {0}; QDF_STATUS s = QDF_STATUS_E_FAILURE; if (!connected || hit(RSO)) return s; cm_roam_acquire_lock(0); cm_fill_rso_channel_list(p, 0, &R, &l, why); s = fw_roam(&l); cm_roam_release_lock(0); return s; }
/* SME and WMA */
struct csr_channel { uint8_t numChannels; uint32_t channel_freq_list[100]; };
struct csr_scanstruct { struct csr_channel base_channels; int defaultPowerTable[NUM_CHANNELS]; bool fcc_constraint, fEnableDFSChnlScan, pending_channel_list_req; };
struct mac_context { struct csr_scanstruct scan; struct mlme *mlme_cfg; struct wlan_objmgr_psoc *psoc; struct wlan_objmgr_pdev *pdev; int sme; struct { struct { int uCfgDot11Mode; } configParam; } roam; } M = { .mlme_cfg = &X.cfg, .psoc = &psoc_, .pdev = &pdev_ };
#define MAC_CONTEXT(h) ((struct mac_context *)(h))
#define sme_acquire_global_lock(l) qdf_mutex_acquire(&sme_lock)
#define sme_release_global_lock(l) qdf_mutex_release(&sme_lock)
typedef struct { uint16_t msgType, msgLen; uint8_t countryCode[4]; } tAniGenericChangeCountryCodeReq;
typedef struct { uint32_t freq; int pwr; bool nan_disabled, dfsSet, quarter_rate, half_rate; } tSirUpdateChanParam;
typedef struct { uint8_t numChan, ht_en, vht_en, vht_24_en, he_en, eht_en; tSirUpdateChanParam chanParam[]; } tSirUpdateChanList;
static QDF_STATUS csr_get_channel_and_power_list(struct mac_context *m) { int n = 0; for (int i = 0; i < NUM_CHANNELS; i++) if (S.cur_chan_list[i].state != CHANNEL_STATE_DISABLE) { m->scan.base_channels.channel_freq_list[n++] = FREQ[i]; m->scan.defaultPowerTable[i] = S.cur_chan_list[i].tx_power; } m->scan.base_channels.numChannels = n; return 0; }
QDF_STATUS csr_update_channel_list(struct mac_context *mac);
#define csr_apply_channel_power_info_wrapper(m) ((void)csr_update_channel_list(m))
#define csr_update_beacon(m) ((void)0)
#define csr_scan_filter_results(m) ((void)0)
typedef struct { void *dev; } *qdf_device_t; static struct { void *dev; } qdev;
#define cds_get_context(i) ((qdf_device_t)&qdev)
#define wlan_get_pdev_status(p) SCAN_NOT_IN_PROGRESS
#define pld_get_wlan_unsafe_channel(d, u, c, s) ((void)0)
#define csr_add_len_of_social_channels(m, n) ((void)0)
#define csr_init_operating_classes(m) ((void)0)
#define cds_is_5_mhz_enabled() false
#define cds_is_10_mhz_enabled() false
#define csr_emu_chan_req(f) QDF_STATUS_SUCCESS
static int csr_find_channel_pwr(int *t, uint32_t f) { for (int i = 0; i < NUM_CHANNELS; i++) if (FREQ[i] == f) return t[i]; return 0; }
#define ucfg_is_nan_allowed_on_freq(p, f) true
#define csr_add_social_channels(m, l, s, n) ((void)0)
#define csr_roam_sort_channel_for_early_stop(m, l, n) ((void)0)
#define mlme_store_fw_scan_channels(p, l) ((void)0)
typedef void *WMA_HANDLE; struct channel_param { uint32_t mhz, cfreq1, cfreq2, is_chan_passive, dfs_set, nan_disabled, phy_mode, allow_vht, allow_ht, allow_he, half_rate, quarter_rate, psc_channel; int maxregpower, max_bw_supported; };
struct scan_chan_list_params { uint32_t nallchans; bool max_bw_support_present; struct channel_param ch_param[1]; }; struct ch_params { int ch_width; };
typedef struct { void *wmi_handle; struct wlan_objmgr_pdev *pdev; struct { uint32_t num_channels, ch_freq_list[100]; } saved_chan; } *tp_wma_handle; static __typeof__(*(tp_wma_handle)0) WMA = { .pdev = &pdev_ };
#define wma_update_ch_list_11be_params(c) ((c)->ch_width = 0)
#define wlan_reg_set_channel_params_for_freq(p, f, s, c) ((void)0)
#define wma_map_phy_ch_bw_to_wmi_channel_width(w) (w)
static QDF_STATUS wmi_unified_scan_chan_list_cmd_send(void *w, struct scan_chan_list_params *l) { if (hit(SCANLIST)) return QDF_STATUS_E_FAILURE; memset(&fw_scan, 0, sizeof(fw_scan)); fw_power = 0; for (unsigned i = 0; i < l->nallchans; i++) { fw_scan.f[fw_scan.n++] = l->ch_param[i].mhz; if (l->ch_param[i].mhz == 2467) fw_power = l->ch_param[i].maxregpower; } return 0; }
/* HDD */
struct wiphy { bool registered; struct regulatory_channel l[NUM_CHANNELS]; } wiphy_; struct pdev_osif_priv { struct wiphy *wiphy; } ospriv = { &wiphy_ };
struct hdd_context { struct wlan_objmgr_pdev *pdev; struct wlan_objmgr_psoc *psoc; mac_handle_t mac_handle; struct wiphy *wiphy; int curr_band; struct { uint8_t alpha2[4]; } reg; int regulatory_update_event, country_change_work; bool is_regulatory_update_in_progress; qdf_mutex_t regulatory_status_lock; } H = { &pdev_, &psoc_, &M, &wiphy_ };
struct hdd_adapter { int vdev_id, device_mode; } A; struct net_device { struct hdd_adapter *a; } ndev = { &A }; struct hdd_priv_data { int x; };
#define WLAN_HDD_GET_PRIV_PTR(d) ((d)->a)
#define WLAN_HDD_GET_CTX(a) ((void)(a), &H)
#define wlan_pdev_get_ospriv(p) (&ospriv)
#define wiphy_priv(w) (&H)
#define qdf_status_to_os_return(s) ((s) ? -EINVAL : 0)
#define qdf_event_reset(e) ((void)0)
#define qdf_event_set(e) ((void)0)
static int work, avoided; static bool kept_lock; static struct regulatory_channel pm[NUM_CHANNELS];
#define qdf_sched_work(a, w) (work = 1)
#define hdd_ch_avoid_ind(h, c, f) ((void)avoided++)
#define hdd_regulatory_chanlist_dump(l) ((void)0)
#define fill_wiphy_band_channels(w, c, b) memcpy((w)->l, c, sizeof((w)->l))
#define fill_wiphy_6ghz_band_channels(w, c) ((void)0)
#define hdd_send_wiphy_regd_sync_event(h) ((void)0)
#define hdd_config_tdls_with_band_switch(h) ((void)0)
/* a STA, its connection stays */
enum { NET_DEV_HOLD_COUNTRY_CHANGE_UPDATE_STA, QDF_STA_MODE, QDF_P2P_CLIENT_MODE, REG_PHYMODE_MAX, REASON_UNSPEC_FAILURE }; typedef int wlan_net_dev_ref_dbgid, eCsrPhyMode; struct hdd_station_ctx { eCsrPhyMode reg_phymode; } sta_;
#define hdd_for_each_adapter_dev_held_safe(h, a, n, d) for (a = &A; a; a = NULL)
#define hdd_adapter_dev_put_debug(a, d) ((void)0)
#define hdd_get_adapter_home_channel(a) 5180
#define wlan_reg_is_disable_for_freq(p, f) false
#define WLAN_HDD_GET_STATION_CTX_PTR(a) (&sta_)
#define wlan_reg_get_max_phymode(p, m, f) 0
#define csr_convert_from_reg_phy_mode(m) 0
#define hdd_country_change_bw_check(h, a, f) false
#define hdd_is_vdev_in_conn_state(a) true
#define wlan_hdd_cm_issue_disconnect(a, r, s) ((void)0)
#define hdd_country_change_update_sap(h) ((void)0)
#define CFG80211_USER_HINT_CELL_BASE_SELF_MANAGED
#define KERNEL_VERSION(a, b, c) 0
#define LINUX_VERSION_CODE 0
static int kstrtou8(const uint8_t *s, int b, uint8_t *o) { *o = atoi((const char *)s); return 0; }
"""
MAIN = r"""
static void reg_fill_freq_ext_payload(struct reg_sched_payload **p, struct wlan_regulatory_psoc_priv_obj *o) { (*p)->ch_avoid_ind = o->ch_avoid_ext_ind; o->ch_avoid_ext_ind = false; }
static void policy_manager(struct wlan_objmgr_psoc *a, struct wlan_objmgr_pdev *b, struct regulatory_channel *l, struct avoid_freq_ind_data *d, void *e) { if (S.chan_list_lock.depth && S.chan_list_lock.owner == me) kept_lock = true; memcpy(pm, l, sizeof(pm)); }
static void take(void)
{
	struct scheduler_msg m = queue[taken++];
	if (m.callback) m.callback(&m);
	else if (m.type == eWNI_SME_GENERIC_CHANGE_COUNTRY_CODE) { sme_acquire_global_lock(0); sme_handle_generic_change_country_code(&M, m.bodyptr); qdf_mem_free(m.bodyptr); sme_release_global_lock(0); }
	else { wma_update_channel_list(&WMA, m.bodyptr); qdf_mem_free(m.bodyptr); }
}
static void deliver(void) { do { while (taken < queued) take(); if (work) { work = 0; __hdd_country_change_work_handle(&H); } } while (taken < queued); if (!me) queued = taken = 0; }
static void master(const char *cc, struct regulatory_channel *l) { for (int i = 0; i < NUM_CHANNELS; i++) l[i] = (struct regulatory_channel){ FREQ[i], CHANNEL_STATE_ENABLE, 20 + cc[0] % 4 }; if (cc[0] == 'B') l[3].state = l[4].state = CHANNEL_STATE_DISABLE; if (cc[0] == 'C') l[1].state = CHANNEL_STATE_DISABLE; }
/* the list event of the firmware, runs in the thread of the WMI events */
static void event(const char *cc) { enum direction d = SOUTHBOUND; master(cc, PS.mas_chan_params[0].mas_chan_list); memcpy(PS.cur_country, cc, 3); PS.cc_src = SOURCE_USERSPACE; PS.chan_list_recvd[0] = true; PS.new_user_ctry_pending[0] = false; reg_propagate_mas_chan_list_to_pdev(&psoc_, &pdev_, &d); }
static void settle(void) { do { if (answer) { char c[4]; memcpy(c, answer_, 4); answer = false; event(c); } deliver(); } while (answer); if (rstate == ROAMING) { rstate = RUNS; cm_roam_acquire_lock(0); cm_roam_send_deferred_freqs(&psoc_, 0); cm_roam_release_lock(0); } }
enum { BAND2, BAND5, BAND25, ALL, FCC1, FCC0, CCB, CCC, CLEAR, CONFIG, INDOOR, KINDS };
static const char *KIND[] = { "band 2.4 GHz", "band 5 GHz", "bands 2.4 and 5 GHz", "all bands", "FCC limit on", "FCC limit off", "country B", "country C", "SETROAMSCANCONTROL 0", "regulatory configuration", "indoor list" };
static const char *WAY[] = { "memory", "message", "psoc reference", "pdev reference", "roam list", "roam update", "scan list", "country command" };
static int run(int k)
{
	static const uint32_t B[] = { 1, 2, 3, 7 };
	switch (k) {
	case BAND2: case BAND5: case BAND25: case ALL: return hdd_reg_set_band(&ndev, B[k]);
	case FCC1: case FCC0: return reg_set_fcc_constraint(&pdev_, k == FCC1);
	case CCB: case CCC: return hdd_reg_set_country(&H, k == CCB ? "BB" : "CC");
	case CLEAR: { uint8_t c[] = "SETROAMSCANCONTROL 0"; struct hdd_priv_data p; return drv_cmd_set_roam_scan_control(&A, &H, c, 18, &p); }
	case CONFIG: PS.band_capability = S.band_capability; reg_change_pdev_for_config(&psoc_, &pdev_, NULL); return 0;
	default: return wlan_reg_recompute_current_chan_list(&psoc_, &pdev_);
	}
}
static bool set(int k) { static const uint32_t B[] = { 1, 2, 3, 7 }; return k <= ALL ? S.band_capability == B[k] : k <= FCC0 ? S.set_fcc_channel == (k == FCC1) : k <= CCC ? PS.cur_country[0] == (k == CCB ? 'B' : 'C') : k == CLEAR ? !R.cfg_param.specific_chan_info.num_chan : true; }
static void lock(qdf_mutex_t *l) { memset(l, 0, sizeof(*l)); l->there = true; }
static void list(struct rso_chan_info *c, int a, int b) { cm_flush_roam_channel_list(c); if (!a) return; c->freq_list = qdf_mem_malloc(8); c->num_chan = 2; c->freq_list[0] = a; c->freq_list[1] = b; }
static struct { int band, fcc, lists, rso; bool first; } B;
static void before(void)
{
	memset(fail, 0, sizeof(fail)); start_at = count = 0; queued = taken = work = avoided = 0; answer = false; memset(&S, 0, sizeof(S)); memset(&PS, 0, sizeof(PS)); memset(&M.scan, 0, sizeof(M.scan));
	lock(&S.chan_list_lock); lock(&H.regulatory_status_lock); lock(&rso_lock); lock(&sme_lock); prefer_ext = no_vdev = no_rso = false; A.vdev_id = 0; A.device_mode = QDF_STA_MODE; connected = true; X.cfg.lfr.roam_scan_offload_enabled = true;
	PS.offload_enabled = true; PS.cbk_list[0].cbk = policy_manager; PS.cbk_list[2].cbk = hdd_regulatory_dyn_cbk; S.band_capability = roam_mask = H.curr_band = B.band; S.set_fcc_channel = B.fcc; R.is_roam_freqs_deferred = false; H.is_regulatory_update_in_progress = false;
	list(&R.cfg_param.specific_chan_info, B.lists & 1 ? 2412 : 0, 5180); list(&R.cfg_param.pref_chan_info, B.lists & 2 ? 2467 : 0, 5500); rstate = RUNS;
	memset(&wiphy_, 0, sizeof(wiphy_)); memset(H.reg.alpha2, 0, 4); wiphy_.registered = true; memset(pm, 0, sizeof(pm)); memset(&fw_scan, 0, sizeof(fw_scan));
	if (!B.first) { event("AA"); deliver(); }
	fw_static = usable(&R.cfg_param.specific_chan_info); fw_dynamic = usable(&R.cfg_param.pref_chan_info); rstate = B.rso; avoided = 0; failed = false;
}
static bool same(struct freqs a, struct freqs b) { return a.n == b.n && !memcmp(a.f, b.f, a.n * sizeof(*a.f)); }
/* the lists for roaming, "no difference" also if there is nothing to roam with */
static const char *roam_differs(void)
{
	struct freqs f;
	if (rstate != RUNS || !X.cfg.lfr.roam_scan_offload_enabled) return NULL;
	if (R.cfg_param.specific_chan_info.num_chan) { f = usable(&R.cfg_param.specific_chan_info); if (f.n && !same(f, fw_static)) return "the firmware roams on other channels"; }
	else { if (fw_static.n) return "the firmware keeps the specific roam channels"; f = usable(&R.cfg_param.pref_chan_info); if (f.n && !same(f, fw_dynamic)) return "the firmware roams on other preferred channels"; }
	return NULL;
}
/* what is not the same, NULL if everybody has the channels. roam: with the roam lists of the firmware */
static const char *differs(bool roam)
{
	struct regulatory_channel l[NUM_CHANNELS]; struct freqs f = {0}, h = {0}; int p = 0;
	if (H.curr_band != (int)S.band_capability) return "HDD has another band";
	if (H.is_regulatory_update_in_progress) return "HDD waits for a country";
	if (kept_lock) return "a consumer runs with the lock of the list";
	if (S.chan_list_recvd) {
		want_list(l);
		if (memcmp(l, S.cur_chan_list, sizeof(l))) return "the current list is not the one of the settings";
		if (memcmp(l, wiphy_.l, sizeof(l))) return "the wiphy has other channels";
		if (memcmp(l, pm, sizeof(l))) return "the policy manager has other channels";
		if (memcmp(H.reg.alpha2, PS.cur_country, 2)) return "HDD has another country";
		for (int i = 0; i < NUM_CHANNELS; i++) if (l[i].state == CHANNEL_STATE_ENABLE) { f.f[f.n++] = FREQ[i]; if (i == 1) p = l[i].tx_power; }
		h.n = M.scan.base_channels.numChannels; memcpy(h.f, M.scan.base_channels.channel_freq_list, sizeof(h.f)); if (!same(f, h)) return "SME has other channels";
		if (!same(f, fw_scan) || p != fw_power) return "the scan list of the firmware is another one";
	}
	return roam ? roam_differs() : NULL;
}
static int cases, wrong; static char ctx[200]; static const char *d;
#define CHECK(x, ...) do { cases++; if (!(x)) { wrong++; printf("BAD %s [band %d fcc %d lists %d roam state %d%s]: ", ctx, B.band, B.fcc, B.lists, B.rso, B.first ? ", first list" : ""); printf(__VA_ARGS__); printf("\n"); } } while (0)
static void clean(void) { CHECK(!refs && live == !!R.cfg_param.specific_chan_info.num_chan + !!R.cfg_param.pref_chan_info.num_chan, "%d references and %d allocations", refs, live); }
static void again(int k) { memset(fail, 0, sizeof(fail)); int q = run(k); if (k == CLEAR) reg_set_fcc_constraint(&pdev_, S.set_fcc_channel); /* repairs a list which was lost in between */ settle(); CHECK(!q && set(k) && !(d = differs(true)), "the same command once more: %d, %s", q, set(k) ? d : "not set"); }
static void failures(int k)
{
	for (int w = 0; w < WAYS; w++) for (int n = 1; n < 40; n++) {
		snprintf(ctx, sizeof(ctx), "%s, %s %d fails", KIND[k], WAY[w], n); before(); fail[w] = n; int q = run(k); bool sync = failed; failed = false;
		if (B.first && !answer) memcpy(answer_, "AA", 3), answer = true;
		settle(); if (!sync && !failed) break;
		if (q) { CHECK(sync, "an error without a reason"); CHECK(!(d = differs(false)), "error, and %s", d); }
		else if (!failed && k < CONFIG) CHECK(set(k) && !(d = differs(true)), "success, but %s", set(k) ? d : "not set");
		if (q && k >= CCB && k <= CCC) CHECK(!PS.new_user_ctry_pending[0], "waits for a country which was not requested");
		/* the configuration and the indoor list have no command of the user, any request for what is in force repairs them */
		if (k < CONFIG) again(k); else { memset(fail, 0, sizeof(fail)); reg_set_fcc_constraint(&pdev_, S.set_fcc_channel); settle(); CHECK(!(d = differs(true)), "the next request does not repair: %s", d); }
		clean();
	}
}
/* the answer is about now, not about what the country work repairs later */
static void at_once(int k)
{
	for (int w = 0; w < WAYS; w++) for (int n = 1; n < 40; n++) {
		snprintf(ctx, sizeof(ctx), "%s, %s %d fails, before anything else runs", KIND[k], WAY[w], n); before(); fail[w] = n; int q = run(k); if (!failed) { settle(); break; }
		if (!q) CHECK(!(d = roam_differs()), "success, but %s", d);
		else { memset(fail, 0, sizeof(fail)); q = run(k); CHECK(!q && !(d = roam_differs()), "the same command once more: %d, %s", q, d); }
		settle(); CHECK(!(d = differs(true)), "%s", d); clean();
	}
}
/* what the second thread does */
enum { TAKES, LIST, OTHERBAND, OTHERFCC, AVOID, SECONDS }; static const char *SECOND[] = { "the messages are delivered", "the firmware sends a list", "another band", "another FCC limit", "channels to avoid" };
static void do_second(void)
{
	if (second == TAKES) deliver(); else if (second == LIST) event("CC"); else if (second == OTHERBAND) hdd_reg_set_band(&ndev, 3); else if (second == OTHERFCC) reg_set_fcc_constraint(&pdev_, !B.fcc);
	else { PS.ch_avoid_ind = true; reg_send_scheduler_msg_nb(&psoc_, &pdev_); }
}
static unsigned long points;
static void meetings(int k)
{
	for (second = 0; second < SECONDS; second++) for (int n = 1; n < 200; n++) {
		snprintf(ctx, sizeof(ctx), "%s, at point %d %s", KIND[k], n, SECOND[second]); before(); start_at = n; int q = run(k); if (count < n) { start_at = 0; settle(); break; } points++;
		while (running) { if (blocked && !S.chan_list_lock.depth && !H.regulatory_status_lock.depth && !rso_lock.depth && !sme_lock.depth) give(1); else die("the second thread does not end"); }
		start_at = 0; if (B.first && !answer && !S.chan_list_recvd) memcpy(answer_, "AA", 3), answer = true; settle();
		CHECK(!q || (k == CCC && second == LIST && set(k)), "result %d", q); /* refused: the country is in force already */ CHECK(!(d = differs(true)), "%s", d); if (second == AVOID && !B.first) CHECK(avoided, "HDD does not know the channels to avoid"); clean();
	}
}
static void special(void)
{
	int q; snprintf(ctx, sizeof(ctx), "channels to avoid");
	for (int ext = 0; ext < 2; ext++) {
		before(); prefer_ext = ext; *(ext ? &PS.ch_avoid_ext_ind : &PS.ch_avoid_ind) = true; fail[POST] = 1; reg_send_scheduler_msg_nb(&psoc_, &pdev_); CHECK(!avoided, "told without a message");
		q = run(B.band == 1 ? BAND5 : BAND2); settle(); CHECK(!q && avoided == 1, "HDD was told %d times with the next message", avoided); CHECK(!(d = differs(true)), "with a new band, %s", d); clean();
	}
	snprintf(ctx, sizeof(ctx), "two failures, SETROAMSCANCONTROL 0 and then a band"); before(); fail[RSO] = 1; if (run(CLEAR)) { run(B.band == 1 ? ALL : BAND2); settle(); CHECK(!(d = differs(true)), "%s", d); }
	/* nothing to send for roaming: the band is set as before */
	for (int i = 0; i < 4; i++) { static const char *W[] = { "no vdev", "no roam configuration", "no roam offload", "interface down" }; snprintf(ctx, sizeof(ctx), "%s", W[i]); before(); no_vdev = i == 0 || i == 3; no_rso = i == 1; if (i == 2) X.cfg.lfr.roam_scan_offload_enabled = false; if (i == 3) A.vdev_id = WLAN_UMAC_VDEV_ID_MAX;
		for (int k = 0; k <= ALL; k++) { q = run(k); settle(); CHECK(!q && set(k) && !(d = differs(false)), "band: %d, %s", q, d); } if (i) CHECK(!run(CLEAR), "SETROAMSCANCONTROL 0 fails"); no_vdev = no_rso = false; clean(); }
	snprintf(ctx, sizeof(ctx), "not connected any more"); before(); connected = false; CHECK(!run(CLEAR), "SETROAMSCANCONTROL 0 fails"); CHECK(rstate != RUNS || R.is_roam_freqs_deferred || !B.lists, "the next RSO start is not needed"); clean();
	before(); uint8_t c[] = "SETROAMSCANCONTROL 1"; struct hdd_priv_data p; snprintf(ctx, sizeof(ctx), "%s", c); CHECK(!drv_cmd_set_roam_scan_control(&A, &H, c, 18, &p) && !differs(true), "changes something");
}
int main(void)
{
	static const int BANDS[] = { 1, 3, 7 };
	for (int b = 0; b < 3; b++) for (int f = 0; f < 2; f++) for (int l = 0; l < 4; l++) for (int s = RUNS; s <= ROAMING; s++) for (int first = 0; first < 1 + (s == STOPPED); first++) { /* nobody roams before the first list */
		B.band = BANDS[b]; B.fcc = f; B.lists = l; B.rso = s; B.first = first;
		for (int k = 0; k < KINDS; k++) {
			snprintf(ctx, sizeof(ctx), "%s", KIND[k]); before(); int q = run(k); if (first && !answer) memcpy(answer_, "AA", 3), answer = true; settle();
			if (k < CONFIG || !first) CHECK(!q && set(k), "result %d", q); CHECK(!(d = differs(true)), "%s", d); clean(); if (k < CONFIG) again(k);
			if (first && k >= CONFIG) continue;
			failures(k); if (k <= ALL || k == CLEAR) at_once(k); if (l == 3 || l == 0) meetings(k);
		}
		if (!first) special();
	}
	printf("CASES %d POINTS %lu WRONG %d\n", cases, points, wrong);
}
"""
def run(text):
    # the payload type is needed by one stub, the locks of the older source do not exist
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["clang", "-w", "-Werror=implicit-function-declaration", "-g", "-O1", "-pthread", "-ferror-limit=0", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c", "-", "-o", d + "/t"],
                       input=PRE.replace("static void reg_fill_freq_ext_payload(struct reg_sched_payload", "struct reg_sched_payload;\nstatic void reg_fill_freq_ext_payload(struct reg_sched_payload") + text + MAIN, text=True, check=True)
        p = subprocess.run([d + "/t"], capture_output=True, text=True, timeout=600)
    n = re.search(r"^CASES (\d+) POINTS (\d+) WRONG (\d+)$", p.stdout, re.M); bad = re.findall(r"^(?:BAD|FAULT) (.*)$", p.stdout, re.M)
    if p.returncode or not n: bad.append(f"stopped, {p.returncode}: " + (re.search(r"ERROR: .*|runtime error: .*", p.stderr) or [p.stderr[-300:]])[0])
    return (int(n.group(1)), int(n.group(2))) if n else (0, 0), bad
text = code(); n, bad = run(text)
kinds = {}
for b in bad: kinds.setdefault(re.sub(r"\d+", "N", re.sub(r"\[.*?\]", "", b)), []).append(b)
print(f"{'FAIL' if bad else 'PASS'} {n[0]} checks, {n[1]} meetings of two changes, {len(bad)} wrong"); print("".join(f"  {len(v)} times, first: {k[:220]}\n" for v in list(kinds.values())[:40] for k in v[:1]), end="")
if bad: sys.exit(1)
BAND = fn(r(Q + "hdd/src/wlan_hdd_regulatory.c"), "hdd_reg_set_band"); assert BAND.count("regulatory_status_lock") == 2
PLANTS = {
    "the list is read while it changes": ("\tqdf_mutex_acquire(&pdev_priv_obj->chan_list_lock);\n\tqdf_mem_copy(load->chan_list,\n\t\t     pdev_priv_obj->cur_chan_list,\n\t\t     NUM_CHANNELS *\n\t\t     sizeof(struct regulatory_channel));\n\tqdf_mutex_release(&pdev_priv_obj->chan_list_lock);\n",
                                          "\tqdf_mem_copy(load->chan_list,\n\t\t     pdev_priv_obj->cur_chan_list,\n\t\t     NUM_CHANNELS *\n\t\t     sizeof(struct regulatory_channel));\n"),
    "a message which fails forgets the list": ("\tif (payload->chan_list_ind)\n\t\tpdev_priv_obj->chan_list_pending = true;\n", ""),
    "a message which fails forgets the channels to avoid": ("\t\t\tpsoc_priv_obj->ch_avoid_ind = true;\n", "\t\t\t;\n"),
    "channels to avoid hide the list": ("\tif (avoid_freq_ind && load->chan_list_ind) {", "\tif (0) {"),
    "a list of the firmware which nobody hears of is forgotten": ("\tpdev_priv_obj->chan_list_pending = true;\n\tif (dir == NORTHBOUND)", "\tif (dir == NORTHBOUND)"),
    "the same band is not sent again": ("\t\tstatus = reg_send_pending_chan_list(psoc, pdev);\n\t\tgoto unlock;\n\t}\n\n\treg_info(\"set band", "\t\tstatus = 0;\n\t\tgoto unlock;\n\t}\n\n\treg_info(\"set band"),
    "the same country is not sent again": ("\t\t\tstatus = ucfg_reg_send_pending_chan_list(hdd_ctx->pdev);\n", "\t\t\tstatus = 0;\n"),
    "no setting before the first list": ("\tif (!pdev_priv_obj->chan_list_recvd)\n\t\treturn QDF_STATUS_SUCCESS;\n", "\tif (!pdev_priv_obj->chan_list_recvd)\n\t\treturn QDF_STATUS_E_FAILURE;\n"),
    "a country which was not sent is waited for": ("\t\t\t*pending = was_pending;\n", ""),
    "a country which was not sent is a success": ("\t\t\t*pending = was_pending;\n\t\t\treturn status;\n", "\t\t\t*pending = was_pending;\n\t\t\treturn 0;\n"),
    "a band is a success without its roam channels": ("\tret = qdf_status_to_os_return(status);\n\nunlock:", "\tret = 0;\n\nunlock:"),
    "two bands at the same time": (BAND, re.sub(r"\tqdf_mutex_\w+\(&hdd_ctx->regulatory_status_lock\);\n", "", BAND)),
    "no memory for the scan list is forgotten": ("\tif (!pChanList) {\n\t\twlan_reg_set_chan_list_pending(mac->pdev);\n", "\tif (!pChanList) {\n"),
    "a scan list which was not queued is forgotten": ("\t\tqdf_mem_free(pChanList);\n\t\twlan_reg_set_chan_list_pending(mac->pdev);\n", "\t\tqdf_mem_free(pChanList);\n"),
    "a scan list which was not sent is forgotten": ("\tif (QDF_IS_STATUS_ERROR(qdf_status)) {\n\t\twma_err(\"Failed to send WMI_SCAN_CHAN_LIST_CMDID\");\n\t\twlan_reg_set_chan_list_pending(wma_handle->pdev);\n", "\tif (QDF_IS_STATUS_ERROR(qdf_status)) {\n"),
    "country work which SME does not get is forgotten": ("\t\thdd_err(\"Failed to update the scan channels, status %d\", status);\n\t\twlan_reg_set_chan_list_pending(hdd_ctx->pdev);\n", ""),
    "the roam channels stay after a country change": ("\t\t\tstatus = ucfg_cm_set_roam_band_update(hdd_ctx->psoc,\n\t\t\t\t\t\t\t      adapter->vdev_id);\n\t\t\tif", "\t\t\tstatus = 0;\n\t\t\tif"),
    "roam channels which were not sent are forgotten": ("\trso_cfg->is_roam_freqs_deferred = QDF_IS_STATUS_ERROR(status);\n\nunlock:", "\nunlock:"),
    "the end of a roam forgets the channels": ("\t\t\twlan_reg_set_chan_list_pending(wlan_vdev_get_pdev(vdev));\n", ""),
    "SETROAMSCANCONTROL 0 is always a success": ("\tret = qdf_status_to_os_return(status);\n\nexit:", "\tret = 0;\n\nexit:"),
    "the firmware keeps the specific channels after a failure": ("\t\tif (!rso_cfg->cfg_param.specific_chan_info.num_chan) {\n", "\t\tif (0) {\n"),
}
for name, (a, b) in PLANTS.items():
    assert text.count(a) == 1, f"cannot plant ({text.count(a)}): " + name
    n = run(text.replace(a, b))[1]; print(f"{'PASS' if n else 'FAIL'} planted '{name}': {len(n)} wrong, first: {(n or ['-'])[0][:150]}"); bad += [] if n else [name]
sys.exit(bool(bad))
