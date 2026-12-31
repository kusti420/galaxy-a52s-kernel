/* Lock and lifetime model for R1. Grown from R1-LOCK-EXAM/lock-model.h: same REJECT rules, plus
 * netdev_run_todo() (6.12 net/core/dev.c), references, the osif sync table, delayed work, callback context.
 * The unload is a second task: it runs hdd_ndi_ctx_close() while a command is open. One task runs at a time, they
 * change over where the kernel would block and wherever the command gives a lock back. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <pthread.h>
#define KERNEL_VERSION(a,b,c) (((a)<<16)+((b)<<8)+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6,12,123)
#define CHECK(c) do { if (!(c)) { printf("FAILED line %d: %s\n", __LINE__, #c); exit(80); } } while (0)
typedef int QDF_STATUS; typedef uint8_t u8; typedef uint32_t u32;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NULL_VALUE };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define ETH_ALEN 6
#define IFNAMSIZ 16
#define MAX_NDI_ADAPTERS 2
#define nop(...) do {} while (0)
#define osif_debug nop
#define osif_err nop
#define hdd_err nop
#define hdd_debug nop
#define hdd_alert nop
#define hdd_enter nop
#define hdd_exit nop
#define hdd_enter_dev nop
#define hdd_nofl_info nop
#define WLAN_FEATURE_NAN 1
#define __acquires(x)
enum { QDF_MODULE_ID_HDD, WLAN_NAN_ID, WLAN_OSIF_NAN_ID, NET_DEV_HOLD_NDI_OPEN, NET_NAME_UNKNOWN, QDF_STA_MODE, QDF_NDI_MODE,
 QDF_GLOBAL_FTM_MODE, WLAN_STOP_ALL_NETIF_QUEUE_N_CARRIER, WLAN_CONTROL_PATH };
enum { SME_SESSION_OPENED, DEVICE_IFACE_OPENED, NET_DEVICE_REGISTERED };
enum { NAN_DATA_NDI_CREATING_STATE = 1, NAN_DATA_NDI_DELETING_STATE };
enum { NETREG_UNINITIALIZED, NETREG_REGISTERED, NETREG_UNREGISTERED };
enum { QCA_WLAN_VENDOR_ATTR_NDP_SUBCMD = 1, QCA_WLAN_VENDOR_ATTR_NDP_TRANSACTION_ID, QCA_WLAN_VENDOR_ATTR_NDP_IFACE_STR, QCA_WLAN_VENDOR_ATTR_NDP_PARAMS_MAX };
enum { QCA_WLAN_VENDOR_ATTR_NDP_INTERFACE_CREATE = 1, QCA_WLAN_VENDOR_ATTR_NDP_INTERFACE_DELETE, QCA_WLAN_VENDOR_ATTR_NDP_INITIATOR_REQUEST,
 QCA_WLAN_VENDOR_ATTR_NDP_RESPONDER_REQUEST, QCA_WLAN_VENDOR_ATTR_NDP_END_REQUEST };
struct nlattr { const char *s; uint32_t v; }; struct nla_policy { int x; }; static struct nla_policy vendor_attr_policy[1];
struct device { int x; }; struct wiphy { bool registered; };
struct work_struct { int x; }; struct delayed_work { struct work_struct work; void (*fn)(struct work_struct *); bool queued; unsigned ms; };
struct task_struct { int x; }; static struct task_struct me; 
#define current (&me)
typedef struct { int v; } atomic_t; typedef struct { int x; } wait_queue_head_t;
struct wireless_dev { struct net_device *netdev; bool registered; };
struct net_device { char name[IFNAMSIZ]; int refs, reg_state; bool up, todo; struct wireless_dev *ieee80211_ptr; struct hdd_adapter *priv; };
struct osif_vdev_sync { bool used, trans; struct net_device *dev; };
struct wlan_objmgr_vdev { struct hdd_adapter *a; int refs; }; struct wlan_objmgr_psoc { int x; };
struct vdev_osif_priv { struct wireless_dev *wdev; };
struct qdf_mac_addr { uint8_t bytes[6]; };
struct hdd_station_ctx { int x; };
struct hdd_adapter { struct net_device *dev; struct wireless_dev wdev; int device_mode; unsigned long event_flags; struct qdf_mac_addr mac_addr;
 bool is_virtual_iface, ndi_owned, delete_in_progress, listed, inited; uint8_t ndi_remove; int vdev_id, id, holds; struct hdd_station_ctx sta;
 struct wlan_objmgr_vdev vdev; struct vdev_osif_priv os; struct work_struct ipv4_notifier_work, ipv6_notifier_work; };
struct hdd_context { struct wlan_objmgr_psoc *psoc; struct wiphy *wiphy; struct device *parent_dev;
 struct delayed_work ndi_reap_work, ndi_off_work; struct task_struct *ndi_rtnl_task; wait_queue_head_t ndi_window_wq; atomic_t ndi_windows; bool ndi_closing; };
struct hdd_adapter_create_param { int is_add_virtual_iface; };
struct nan_callbacks { int (*ndi_open)(const char *, bool); int (*ndi_set_mode)(const char *); int (*ndi_start)(char *, uint16_t); int (*ndi_delete)(uint8_t, char *, uint16_t); void (*ndi_close)(uint8_t); };
static struct wiphy radio = { true }; static struct device DEV; static struct wlan_objmgr_psoc PS; static struct hdd_context H;
static struct osif_vdev_sync syncs[8]; static struct hdd_adapter *tab[8];
static int rtnl, wl; static bool edge, callback, fail_vdev, fail_bss, fail_reg, unloading, ssr, no_disc; static int events, regs, nvdev, idle_timer, vdev_in_cmd;
static void (*gap)(void);   /* what another task does before we get RTNL */
static void reject(const char *r, const char *site) { printf("REJECT %s site=%s rtnl=%d wiphy=%d\n", r, site, rtnl, wl); exit(79); }
/* the unload task */
static _Thread_local int task;               /* 0 command, 1 unload */
static int turn, leaving;                    /* leaving: 1 in hdd_ndi_ctx_close(), 2 it returned */
static bool asleep, cmd_open;                /* asleep: in wait_event(), only wake_up() ends it */
static pthread_mutex_t turn_lock = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t turn_change = PTHREAD_COND_INITIALIZER;
static void wait_turn(void) { while (turn != task) pthread_cond_wait(&turn_change, &turn_lock); }
static void hand_over(void) { pthread_mutex_lock(&turn_lock); turn = !task; pthread_cond_broadcast(&turn_change); wait_turn(); pthread_mutex_unlock(&turn_lock); }
static void may_switch(void) { if (!task && leaving == 1 && !asleep) hand_over(); }
static void wiphy_lock(struct wiphy *w) { (void)w; while (task && wl) hand_over(); if (callback) reject("LOCK_IN_CALLBACK", "wiphy"); if (wl) reject("WIPHY_REENTRY", "wiphy_lock"); if (rtnl) edge = true; wl = 1; }
static void wiphy_unlock(struct wiphy *w) { (void)w; CHECK(wl); wl = 0; may_switch(); }
static void rtnl_lock(void) { if (callback) reject("LOCK_IN_CALLBACK", "rtnl"); if (wl) reject("RTNL_WIPHY_INVERSION", "rtnl_lock"); CHECK(!rtnl);
 if (gap) { void (*g)(void) = gap; gap = NULL; g(); } rtnl = 1; }
static struct net_device *todo[8]; static int ntodo;
static void rtnl_unlock(void) { CHECK(rtnl); rtnl = 0; int n = ntodo; ntodo = 0; if (n && wl) reject("TODO_UNDER_WIPHY", "netdev_run_todo");
 for (int i = 0; i < n; i++) { if (todo[i]->refs) reject("WAITS_FOR_OWN_REFERENCE", "netdev_run_todo"); }
 may_switch(); }
#define ASSERT_RTNL() do { if (!rtnl) reject("RTNL_REQUIRED", __func__); } while (0)
static void notify(const char *e) { if (wl) reject("WIPHY_REENTRY", e); wiphy_lock(&radio); wiphy_unlock(&radio); }
static int hdd_stop_model(struct net_device *);
static void dev_close(struct net_device *d) { ASSERT_RTNL(); if (!d->up) return; notify("NETDEV_GOING_DOWN"); d->up = false; hdd_stop_model(d); notify("NETDEV_DOWN"); }
static void dev_open(struct net_device *d) { ASSERT_RTNL(); CHECK(d->reg_state == NETREG_REGISTERED); d->up = true; d->priv->event_flags |= 1ul << DEVICE_IFACE_OPENED; notify("NETDEV_UP"); }
static int cfg80211_register_netdevice(struct net_device *d) { if (!rtnl) reject("RTNL_REQUIRED", __func__); if (!wl) reject("WIPHY_REQUIRED", __func__);
 if (fail_reg) return -EEXIST;
 for (int i = 0; i < 8; i++) if (tab[i] && !strcmp(tab[i]->dev->name, d->name)) return -EEXIST; d->reg_state = NETREG_REGISTERED; d->ieee80211_ptr->registered = true; regs++; return 0; }
static void unregister_common(struct net_device *d) { dev_close(d); if (d->ieee80211_ptr->registered) notify("NETDEV_UNREGISTER"); d->ieee80211_ptr->registered = false; d->reg_state = NETREG_UNREGISTERED; regs--; todo[ntodo++] = d; }
static void cfg80211_unregister_netdevice(struct net_device *d) { if (!rtnl) reject("RTNL_REQUIRED", __func__); if (!wl) reject("WIPHY_REQUIRED", __func__); d->ieee80211_ptr->registered = false; unregister_common(d); }
static void unregister_netdevice(struct net_device *d) { ASSERT_RTNL(); unregister_common(d); }
static int register_netdevice(struct net_device *d) { return cfg80211_register_netdevice(d); }
#define wlan_cfg80211_register_netdevice cfg80211_register_netdevice
#define wlan_cfg80211_unregister_netdevice cfg80211_unregister_netdevice
#define dev_hold(d) ((d)->refs++)
#define dev_put(d) ((d)->refs--)
#define netif_running(d) ((d)->up)
#define netdev_name(d) ((d)->name)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x) = (v))
#define atomic_inc(a) ((a)->v++)
#define atomic_set(a,x) ((a)->v = (x))
#define atomic_read(a) ((a)->v)
#define atomic_dec_and_test(a) (--(a)->v == 0)
#define init_waitqueue_head(w) ((void)(w))
#define wake_up(w) do { (void)(w); asleep = false; may_switch(); } while (0)
#define wait_event(q,c) do { if (!task) CHECK(c); while (!(c)) { asleep = true; hand_over(); } } while (0)
#define msecs_to_jiffies(m) (m)
#define system_wq 0
#define INIT_DELAYED_WORK(w,f) ((w)->fn = (f))
#define container_of(p,t,m) ((t *)((char *)(p) - __builtin_offsetof(t, m)))
#define to_delayed_work(w) container_of(w, struct delayed_work, work)
static void schedule_delayed_work(struct delayed_work *w, unsigned ms) { CHECK(!H.ndi_closing); if (!w->queued) { w->queued = true; w->ms = ms; } }
#define mod_delayed_work(q,w,m) do { (w)->queued = false; schedule_delayed_work(w, m); } while (0)
static void cancel_delayed_work_sync(struct delayed_work *w) { CHECK(!rtnl && !wl); w->queued = false; }
static bool run_work(struct delayed_work *w) { if (!w->queued) return false; w->queued = false; CHECK(!rtnl && !wl); w->fn(&w->work); CHECK(!rtnl && !wl); return true; }
#define test_bit(b,p) (!!(*(p) & (1ul << (b))))
#define set_bit(b,p) (*(p) |= 1ul << (b))
#define clear_bit(b,p) (*(p) &= ~(1ul << (b)))
#define qdf_mem_copy memcpy
/* osif sync */
static int osif_vdev_sync_create_and_trans(struct device *d, struct osif_vdev_sync **o) { CHECK(d == &DEV); if (unloading || ssr) return -EBUSY; for (int i = 0; i < 8; i++) if (!syncs[i].used) { syncs[i] = (struct osif_vdev_sync){ true, true, NULL }; *o = &syncs[i]; return 0; } return -ENOMEM; }
static struct osif_vdev_sync *lookup(struct net_device *d) { for (int i = 0; i < 8; i++) if (syncs[i].used && syncs[i].dev == d) return &syncs[i]; return NULL; }
static int osif_vdev_sync_trans_start(struct net_device *d, struct osif_vdev_sync **o) { struct osif_vdev_sync *s = lookup(d); if (!s) return -EAGAIN; if (unloading || ssr || s->trans) return -EBUSY; s->trans = true; *o = s; return 0; }
static int osif_vdev_sync_trans_start_wait(struct net_device *d, struct osif_vdev_sync **o) { if (rtnl && ssr) reject("WAITS_FOR_RESTART_WITH_RTNL", __func__); return osif_vdev_sync_trans_start(d, o); }
static void osif_vdev_sync_trans_stop(struct osif_vdev_sync *s) { CHECK(s->used && s->trans); s->trans = false; }
static void osif_vdev_sync_destroy(struct osif_vdev_sync *s) { CHECK(s->used && !s->trans); s->used = false; s->dev = NULL; }
static void osif_vdev_sync_register(struct net_device *d, struct osif_vdev_sync *s) { CHECK(s->used && !lookup(d)); s->dev = d; }
static struct osif_vdev_sync *osif_vdev_sync_unregister(struct net_device *d) { struct osif_vdev_sync *s = lookup(d); if (s) s->dev = NULL; return s; }
#define osif_vdev_sync_wait_for_ops(s) CHECK((s)->used)
/* hdd */
static void *cds_get_context(int m) { (void)m; return &H; }
#define wiphy_priv(w) (&H)
#define WLAN_HDD_GET_CTX(a) (&H)
#define WLAN_HDD_GET_PRIV_PTR(d) ((d)->priv)
#define WLAN_HDD_GET_STATION_CTX_PTR(a) (&(a)->sta)
#define WLAN_HDD_IS_NDI(a) ((a)->device_mode == QDF_NDI_MODE)
#define WLAN_HDD_IS_NDP_ENABLED(h) true
#define hdd_get_conparam() 0
#define hdd_err_rl nop
#define hdd_debug_rl nop
#define hdd_is_ndp_allowed(h) true
#define wlan_hdd_validate_context(h) (unloading ? -ENODEV : ssr ? -EAGAIN : 0)
static struct hdd_adapter *nxt(int i) { for (; i < 8; i++) if (tab[i]) return tab[i]; return NULL; }
#define hdd_for_each_adapter_dev_held_safe(h,a,n,d) for (a = nxt(0); a && (a->holds++, dev_hold(a->dev), n = nxt(a->id + 1), true); a = n)
#define hdd_adapter_dev_put_debug(a,d) ((a)->holds--, dev_put((a)->dev))   /* hdd_check_for_net_dev_ref_leak() looks at holds only */
static struct hdd_adapter *hdd_get_adapter_by_iface_name(struct hdd_context *h, const char *n) { (void)h; for (int i = 0; i < 8; i++) if (tab[i] && !strcmp(tab[i]->dev->name, n)) return tab[i]; return NULL; }
static struct hdd_adapter *hdd_get_adapter_by_vdev(struct hdd_context *h, uint32_t id) { (void)h; for (int i = 0; i < 8; i++) if (tab[i] && test_bit(SME_SESSION_OPENED, &tab[i]->event_flags) && tab[i]->vdev_id == (int)id) return tab[i]; return NULL; }
static bool hdd_is_any_interface_open(struct hdd_context *h) { (void)h; for (int i = 0; i < 8; i++) if (tab[i] && test_bit(DEVICE_IFACE_OPENED, &tab[i]->event_flags)) return true; return false; }
#define hdd_psoc_idle_timer_start(h) (idle_timer++)
static int hdd_stop_model(struct net_device *d) { struct osif_vdev_sync *s; if (osif_vdev_sync_trans_start(d, &s)) return -1; clear_bit(DEVICE_IFACE_OPENED, &d->priv->event_flags); osif_vdev_sync_trans_stop(s); return 0; }
static struct hdd_adapter *alloc(const char *n, int mode) { struct hdd_adapter *a = calloc(1, sizeof *a); a->dev = calloc(1, sizeof *a->dev); strcpy(a->dev->name, n); a->dev->priv = a; a->dev->ieee80211_ptr = &a->wdev; a->wdev.netdev = a->dev; a->os.wdev = &a->wdev; a->device_mode = mode; a->vdev.a = a; return a; }
static void list_add_(struct hdd_adapter *a) { for (int i = 0; i < 8; i++) if (!tab[i]) { tab[i] = a; a->id = i; return; } abort(); }
#define cfg_nan_get_ndi_mac_randomize(p) true
static int hdd_get_random_nan_mac_addr(void *h, struct qdf_mac_addr *m) { (void)h; static uint8_t n; memset(m, ++n, 6); return 0; }
static uint8_t *wlan_hdd_get_intf_addr(void *h, int m) { (void)h; (void)m; static uint8_t a[6]; return a; }
#define wlan_hdd_release_intf_addr(h,a) ((void)(a))
#define hdd_update_dynamic_mac(h,a,b) nop()
#define qdf_net_update_net_device_dev_addr(d,a,n) ((void)(a))
#define wlan_hdd_netif_queue_control(...) nop()
#define hdd_deregister_hl_netdev_fc_timer(a) nop()
#define hdd_deregister_tx_flow_control(a) nop()
#define hdd_deinit_adapter(h,a,r) ((a)->inited = false)
static int hdd_vdev_destroy(struct hdd_adapter *a) { if (callback) reject("VDEV_DELETE_IN_CALLBACK", __func__); if (!test_bit(SME_SESSION_OPENED, &a->event_flags)) return -EINVAL; clear_bit(SME_SESSION_OPENED, &a->event_flags); CHECK(!a->vdev.refs); nvdev--; return 0; }
static void hdd_stop_adapter(struct hdd_context *h, struct hdd_adapter *a) { (void)h; if (test_bit(SME_SESSION_OPENED, &a->event_flags)) { events++; hdd_vdev_destroy(a); } }
static int hdd_init_nan_data_mode(struct hdd_adapter *a) { static int id; if (fail_vdev) return -EIO; set_bit(SME_SESSION_OPENED, &a->event_flags); a->vdev_id = ++id; a->inited = true; nvdev++; return 0; }
#define hdd_ndi_start_bss(a) (fail_bss ? -1 : 0)
static struct wlan_objmgr_vdev *hdd_objmgr_get_vdev_by_user(struct hdd_adapter *a, int id) { (void)id; if (!test_bit(SME_SESSION_OPENED, &a->event_flags)) return NULL; a->vdev.refs++; return &a->vdev; }
#define hdd_objmgr_put_vdev_by_user(v,i) ((v)->refs--)
#define wlan_objmgr_vdev_release_ref(v,i) ((v)->refs--)
#define ucfg_nan_set_ndp_create_transaction_id(v,t) ((void)(t))
#define ucfg_nan_set_ndi_state(v,t) nop()
#define os_if_nan_set_ndp_delete_transaction_id(v,t) nop()
#define os_if_nan_set_ndi_state(v,t) nop()
static struct wlan_objmgr_vdev *os_if_get_ndi_vdev_by_ifname(void *p, char *n) { (void)p; struct hdd_adapter *a = hdd_get_adapter_by_iface_name(&H, n); return a && WLAN_HDD_IS_NDI(a) ? hdd_objmgr_get_vdev_by_user(a, 0) : NULL; }
#define wlan_vdev_get_ospriv(v) (&(v)->a->os)
#define wlan_vdev_get_id(v) ((v)->a->vdev_id)
#define ucfg_nan_get_active_peers(v) 0
#define ucfg_is_nan_conc_control_supported(p) true
#define ucfg_is_nan_disc_active(p) (!no_disc)
#define os_if_nan_process_ndp_initiator_req(...) 0
#define os_if_nan_process_ndp_responder_req(...) 0
#define os_if_nan_process_ndp_end_req(...) 0
static uint32_t nla_get_u32(struct nlattr *a) { return a->v; }
static uint16_t nla_get_u16(struct nlattr *a) { return a->v; }
static void *nla_data(struct nlattr *a) { return (void *)a->s; }
static long nla_strscpy(char *d, struct nlattr *a, size_t n) { if (strlen(a->s) >= n) return -E2BIG; strcpy(d, a->s); return strlen(d); }
struct req { struct nlattr cmd, tid, name; bool notid; };
static int wlan_cfg80211_nla_parse(struct nlattr **tb, int max, const void *d, int len, const struct nla_policy *p) { (void)len; (void)p; struct req *r = (void *)d; memset(tb, 0, sizeof(*tb) * (max + 1)); tb[1] = &r->cmd; tb[2] = r->notid ? NULL : &r->tid; tb[3] = &r->name; return 0; }
static QDF_STATUS ucfg_nan_get_callbacks(void *p, struct nan_callbacks *c);
static int hdd_register_netdevice(struct hdd_adapter *, struct net_device *, struct hdd_adapter_create_param *);
static void hdd_unregister_netdevice(struct hdd_adapter *, struct net_device *);
static struct hdd_adapter *hdd_open_adapter(struct hdd_context *h, int mode, const char *n, uint8_t *mac, int t, bool r, struct hdd_adapter_create_param *p) { (void)h; (void)t; (void)r; struct hdd_adapter *a = alloc(n, mode); memcpy(a->mac_addr.bytes, mac, 6); if (hdd_register_netdevice(a, a->dev, p)) return NULL; list_add_(a); return a; }
static void hdd_close_adapter(struct hdd_context *h, struct hdd_adapter *a, bool held) { (void)h; CHECK(held); if (callback) reject("CLOSE_IN_CALLBACK", __func__); CHECK(!a->holds && !test_bit(SME_SESSION_OPENED, &a->event_flags) && !a->inited); tab[a->id] = NULL; clear_bit(DEVICE_IFACE_OPENED, &a->event_flags); hdd_unregister_netdevice(a, a->dev); }
