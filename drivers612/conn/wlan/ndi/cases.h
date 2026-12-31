#define NDI "aware_data0"
static QDF_STATUS ucfg_nan_get_callbacks(void *p, struct nan_callbacks *c) { (void)p; *c = (struct nan_callbacks){ hdd_ndi_open, hdd_ndi_set_mode, hdd_ndi_start, hdd_ndi_delete, hdd_ndi_close }; return 0; }
static struct hdd_adapter *wlan0;
static struct hdd_adapter *ndi(void) { return hdd_get_adapter_by_iface_name(&H, NDI); }
static struct hdd_adapter *user_add(const char *n) { struct osif_vdev_sync *s; struct hdd_adapter *a = alloc(n, QDF_STA_MODE); rtnl_lock(); wiphy_lock(&radio); CHECK(!cfg80211_register_netdevice(a->dev)); list_add_(a); CHECK(!osif_vdev_sync_create_and_trans(&DEV, &s)); osif_vdev_sync_register(a->dev, s); osif_vdev_sync_trans_stop(s); wiphy_unlock(&radio); rtnl_unlock(); return a; }
static void up(struct hdd_adapter *a) { rtnl_lock(); dev_open(a->dev); rtnl_unlock(); }
static void down(struct hdd_adapter *a) { rtnl_lock(); dev_close(a->dev); rtnl_unlock(); hdd_ndi_iface_closed(&H); }
static void user_del(struct hdd_adapter *a) { rtnl_lock(); dev_close(a->dev); wiphy_lock(&radio); struct osif_vdev_sync *s = osif_vdev_sync_unregister(a->dev); s->used = false; hdd_stop_adapter(&H, a); a->inited = false; a->is_virtual_iface = true; hdd_close_adapter(&H, a, true); wiphy_unlock(&radio); rtnl_unlock(); }
static pthread_t unloader;
static void *unload_task(void *x) { task = 1; pthread_mutex_lock(&turn_lock); wait_turn(); pthread_mutex_unlock(&turn_lock); hdd_ndi_ctx_close(&H);
 if (cmd_open) reject("UNLOAD_WITH_OPEN_COMMAND", "hdd_ndi_ctx_close"); pthread_mutex_lock(&turn_lock); leaving = 2; turn = 0; pthread_cond_broadcast(&turn_change); pthread_mutex_unlock(&turn_lock); return x; }
static void gap_leave(void) { leaving = 1; CHECK(!pthread_create(&unloader, NULL, unload_task, NULL)); hand_over(); }
static void unload_ends(void) { if (!leaving) return; if (leaving == 1 && asleep) reject("UNLOAD_NEVER_WAKES", "wait_event"); while (leaving == 1) hand_over(); pthread_join(unloader, NULL); }
static int send(struct hdd_adapter *on, int cmd, bool notid) { struct req r = { { 0, cmd }, { 0, 7 }, { NDI, 0 }, notid }; wiphy_lock(&radio); cmd_open = true; int ret = wlan_hdd_cfg80211_process_ndp_cmd(&radio, &on->wdev, &r, sizeof r); CHECK(wl && !rtnl); cmd_open = false; wiphy_unlock(&radio); unload_ends(); CHECK(!H.ndi_windows.v && !H.ndi_rtnl_task); return ret; }
#define CREATE() send(wlan0, QCA_WLAN_VENDOR_ATTR_NDP_INTERFACE_CREATE, false)
#define DELETE() send(wlan0, QCA_WLAN_VENDOR_ATTR_NDP_INTERFACE_DELETE, false)
static void works(void) { for (int i = 0; i < 5; i++) if (!(run_work(&H.ndi_reap_work) | run_work(&H.ndi_off_work))) return; }
static int nsync(void) { int n = 0; for (int i = 0; i < 8; i++) { n += syncs[i].used; CHECK(!syncs[i].trans); } return n; }
static void clean(void) { CHECK(!ndi()); CHECK(regs == 1 && nsync() == 1 && !nvdev && !rtnl && !wl && !wlan0->dev->refs); }
static void fw_refuses(void) { callback = true; hdd_ndi_close(ndi()->vdev_id); callback = false; }
static void restart(bool ok) { struct hdd_adapter *a = ndi(); ssr = true; if (a) hdd_stop_adapter(&H, a), a->inited = false; fail_vdev = !ok; if (a) hdd_ndi_start(a->dev->name, 0); fail_vdev = false; ssr = false; }
#define NO_WORK() CHECK(!H.ndi_reap_work.queued && !H.ndi_off_work.queued)
static void adapters_go(void) { NO_WORK(); unloading = true; for (int i = 0; i < 8; i++) if (tab[i]) { struct hdd_adapter *a = tab[i]; hdd_stop_adapter(&H, a); a->inited = false; struct osif_vdev_sync *s = osif_vdev_sync_unregister(a->dev); if (s) s->used = false; tab[i] = NULL; rtnl_lock(); unregister_netdevice(a->dev); rtnl_unlock(); } NO_WORK(); CHECK(!regs && !nvdev && !nsync()); }
static void unload(void) { hdd_ndi_ctx_close(&H); adapters_go(); }
static void gap_wlan0(void) { rtnl = 1; struct hdd_adapter *a = wlan0; dev_close(a->dev); a->dev->reg_state = NETREG_UNREGISTERED; rtnl = 0; }
static void gap_user(void) { user_add(NDI); }
static void gap_unload(void) { unloading = true; }
static void gap_ssr(void) { ssr = true; }
int main(int c, char **v) {
 CHECK(c == 2); const char *t = v[1];
 H.psoc = &PS; H.wiphy = &radio; H.parent_dev = &DEV; hdd_ndi_ctx_init(&H); wlan0 = user_add("wlan0"); up(wlan0);
#define CASE(n) else if (!strcmp(t, n))
 if (!strcmp(t, "create-delete-twice")) { for (int i = 0; i < 2; i++) { CHECK(CREATE() == 0); CHECK(ndi() && regs == 2 && nvdev == 1 && nsync() == 2); if (i) up(ndi()); events = 0; CHECK(DELETE() == 0); CHECK(events == 1); clean(); works(); clean(); } CHECK(edge); }
 CASE("borrowed") { struct hdd_adapter *a = user_add(NDI); up(a); CHECK(CREATE() == 0 && ndi() == a && regs == 2); CHECK(DELETE() == 0); works(); CHECK(ndi() == a && a->dev->up && regs == 2 && !nvdev); CHECK(CREATE() == 0 && DELETE() == 0); user_del(a); clean(); }
 CASE("borrowed-start-fails") { struct hdd_adapter *a = user_add(NDI); fail_bss = true; CHECK(CREATE() == -EFAULT); works(); CHECK(ndi() == a && regs == 2 && !nvdev); fail_bss = false; CHECK(CREATE() == 0); user_del(a); clean(); }
 CASE("borrowed-fw-refuses") { struct hdd_adapter *a = user_add(NDI); CHECK(CREATE() == 0); fw_refuses(); works(); CHECK(ndi() == a && regs == 2 && !nvdev); CHECK(CREATE() == 0); user_del(a); clean(); }
 CASE("second-create") { CHECK(CREATE() == 0); struct hdd_adapter *a = ndi(); CHECK(CREATE() == -EEXIST); works(); CHECK(ndi() == a && nvdev == 1); CHECK(DELETE() == 0); clean(); }
 CASE("delete-twice") { CHECK(CREATE() == 0 && DELETE() == 0 && DELETE() == -EINVAL); works(); clean(); }
 CASE("vdev-fails") { fail_vdev = true; CHECK(CREATE() == -EFAULT); clean(); works(); clean(); fail_vdev = false; CHECK(CREATE() == 0 && DELETE() == 0); clean(); }
 CASE("bss-fails") { fail_bss = true; CHECK(CREATE() == -EFAULT); clean(); works(); clean(); }
 CASE("register-fails") { fail_reg = true; CHECK(CREATE() == -EINVAL); works(); clean(); }
 CASE("bad-request") { CHECK(send(wlan0, 1, true) == -EINVAL); works(); clean(); no_disc = true; CHECK(CREATE() == -EOPNOTSUPP); works(); clean(); }
 CASE("fw-refuses") { CHECK(CREATE() == 0); up(ndi()); fw_refuses(); CHECK(ndi() && H.ndi_reap_work.queued); works(); clean(); CHECK(CREATE() == 0 && DELETE() == 0); clean(); }
 CASE("fw-refuses-then-delete") { CHECK(CREATE() == 0); fw_refuses(); CHECK(DELETE() == 0); clean(); works(); clean(); }
 CASE("fw-refuses-then-create") { CHECK(CREATE() == 0); fw_refuses(); CHECK(CREATE() == 0); CHECK(ndi() && nvdev == 1); works(); CHECK(ndi() && nvdev == 1); CHECK(DELETE() == 0); clean(); }
 CASE("late-delete-response") { CHECK(CREATE() == 0); int id = ndi()->vdev_id; CHECK(DELETE() == 0); callback = true; hdd_ndi_close(id); callback = false; works(); clean(); }
 CASE("restart-ok") { CHECK(CREATE() == 0); up(ndi()); restart(true); works(); CHECK(ndi() && nvdev == 1); CHECK(DELETE() == 0); clean(); }
 CASE("restart-fails") { CHECK(CREATE() == 0); up(ndi()); restart(false); works(); clean(); CHECK(CREATE() == 0 && DELETE() == 0); clean(); }
 CASE("restart-in-gap") { gap = gap_ssr; CHECK(CREATE() < 0); works(); ssr = false; works(); clean(); }
 CASE("refused-during-restart") { CHECK(CREATE() == 0); fw_refuses(); ssr = true; works(); CHECK(ndi() && H.ndi_reap_work.queued); ssr = false; works(); clean(); }
 CASE("wifi-off") { CHECK(CREATE() == 0); up(ndi()); down(wlan0); CHECK(ndi() && H.ndi_off_work.queued && H.ndi_off_work.ms >= 1000); works(); clean(); CHECK(idle_timer == 1); }
 CASE("mac-change") { CHECK(CREATE() == 0); up(ndi()); down(wlan0); up(wlan0); works(); CHECK(ndi() && nvdev == 1); CHECK(DELETE() == 0); clean(); }
 CASE("borrowed-wifi-off") { struct hdd_adapter *a = user_add(NDI); CHECK(CREATE() == 0); up(a); down(wlan0); works(); CHECK(ndi() == a && nvdev == 1); user_del(a); clean(); }
 CASE("unload") { CHECK(CREATE() == 0); up(ndi()); unload(); CHECK(!regs && !nvdev && !nsync()); CHECK(!H.ndi_reap_work.queued && !H.ndi_off_work.queued); }
 CASE("unload-refused") { CHECK(CREATE() == 0); fw_refuses(); unload(); CHECK(!regs && !nvdev && !nsync()); }
 CASE("unload-after-wifi-off") { CHECK(CREATE() == 0); up(ndi()); down(wlan0); CHECK(H.ndi_off_work.queued); unload(); }
 CASE("unload-waits-for-create") { gap = gap_leave; CHECK(CREATE() == 0 && leaving == 2 && ndi()); adapters_go(); }
 CASE("unload-waits-for-failed-create") { gap = gap_leave; fail_bss = true; CHECK(CREATE() == -EFAULT && leaving == 2 && !ndi()); adapters_go(); }
 CASE("unload-waits-for-delete") { CHECK(CREATE() == 0); gap = gap_leave; CHECK(DELETE() == 0 && leaving == 2); adapters_go(); }
 CASE("unload-in-gap") { gap = gap_unload; CHECK(CREATE() == -ENODEV); unloading = false; clean(); }
 CASE("closing") { hdd_ndi_ctx_close(&H); CHECK(CREATE() == -ENODEV); clean(); }
 CASE("caller-gone") { gap = gap_wlan0; CHECK(CREATE() == -ENETDOWN); CHECK(!ndi() && !nvdev && !wlan0->dev->refs); }
 CASE("user-adds-in-gap") { gap = gap_user; CHECK(CREATE() == 0); struct hdd_adapter *a = ndi(); CHECK(DELETE() == 0); works(); CHECK(ndi() == a && regs == 2); user_del(a); clean(); }
 CASE("command-on-itself") { CHECK(CREATE() == 0); struct hdd_adapter *a = ndi(); up(a); fw_refuses(); CHECK(send(a, 1, false) == -ENETDOWN); works(); clean(); CHECK(CREATE() == 0); a = ndi(); up(a); CHECK(send(a, 2, false) == 0); clean(); }
 else CHECK(!"known case");
 CHECK(!rtnl && !wl); printf("OK\n"); return 0; }
