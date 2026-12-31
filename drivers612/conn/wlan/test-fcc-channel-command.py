#!/usr/bin/env python3
"""SET_FCC_CHANNEL: every input value must leave the state that the 5.4 driver leaves, on a chip with and without 6 GHz; a value
the framework does not know changes nothing and fails. Compiles the real command, band and constraint functions of both drivers.
Then every failure on the way of the notification (no memory, no reference, no place in the queue), with the real functions down to the
callbacks: the state is always the one which the consumers have, and the same command once more does the whole work.
Usage: test-fcc-channel-command.py SRC [OLD] (SRC: bsp612/round/wlan/source.sh; OLD: drivers/staging of the 5.4 kernel)"""
import os, re, subprocess, sys, tempfile
src = sys.argv[1]
old = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/git/kernel_a52sxq_bone/drivers/staging")
KNOWN = (-1, 0, 1, 3)
def fn(text, name):
    m = re.search(r"^[a-zA-Z][\w \*]*\b" + name + r"\([^;{]*\)\n\{.*?^\}\n", text, re.M | re.S)
    assert m, name + " is missing"
    return m.group()
def code(tree):
    r = lambda p: open(os.path.join(tree, p), errors="replace").read()
    reg = r("qca-wifi-host-cmn/umac/regulatory/core/src/reg_utils.c")
    return "".join([fn(reg, "reg_set_band"), fn(reg, "reg_get_band"), fn(reg, "reg_set_fcc_constraint"),
                    fn(r("qcacld-3.0/core/hdd/src/wlan_hdd_regulatory.c"), "hdd_reg_set_band"),
                    fn(r("qcacld-3.0/core/hdd/src/wlan_hdd_ioctl.c"), "drv_cmd_set_fcc_channel")])
def told(tree):
    r = lambda p: open(os.path.join(tree, p), errors="replace").read()
    cb = r("qca-wifi-host-cmn/umac/regulatory/core/src/reg_callbacks.c")
    load = re.search(r"^struct reg_sched_payload \{.*?^\};\n", r("qca-wifi-host-cmn/umac/regulatory/dispatcher/inc/reg_services_public_struct.h"), re.M | re.S).group()
    return load + "".join(fn(cb, n) for n in ("reg_call_chan_change_cbks", "reg_alloc_and_fill_payload", "reg_drop_payload", "reg_chan_change_flush_cbk_sb",
                                                   "reg_sched_chan_change_cbks_sb", "reg_send_scheduler_msg_sb", "reg_announce_chan_list", "reg_send_pending_chan_list")) + code(tree)
PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE };
enum { REG_BAND_2G, REG_BAND_5G, REG_BAND_6G };
#define BIT(n) (1u << (n))
#define REG_BAND_MASK_ALL 7u
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define hdd_err(...) ((void)0)
#define hdd_debug(...) ((void)0)
#define reg_err(...) ((void)0)
#define reg_info(...) ((void)0)
#define reg_debug(...) ((void)0)
enum { NUM_CHANNELS = 3 };
struct regulatory_channel { unsigned x; };
struct wlan_regulatory_pdev_priv_obj { bool set_fcc_channel; uint32_t band_capability; bool chan_list_recvd, chan_list_pending; int chan_list_lock; struct regulatory_channel cur_chan_list[NUM_CHANNELS]; } S;
struct wlan_regulatory_psoc_priv_obj { int x; } PS;
struct wlan_objmgr_psoc { int x; } psoc_;
struct wlan_objmgr_pdev { int x; } pdev_;
struct hdd_context { struct wlan_objmgr_pdev *pdev; struct wlan_objmgr_psoc *psoc; int curr_band, regulatory_status_lock; } H = { &pdev_, &psoc_, 0 };
struct hdd_adapter;
struct net_device { struct hdd_adapter *a; };
struct hdd_adapter { struct net_device *dev; int vdev_id; };
struct hdd_priv_data { int x; };
static bool six, rf; static unsigned chans, roam;
#define WLAN_HDD_GET_PRIV_PTR(d) ((d)->a)
#define WLAN_HDD_GET_CTX(a) ((void)(a), &H)
#define reg_get_pdev_obj(p) (&S)
#define reg_get_psoc_obj(p) (&PS)
#define IS_VALID_PDEV_REG_OBJ(p) ((p) != NULL)
#define IS_VALID_PSOC_REG_OBJ(p) ((p) != NULL)
#define wlan_pdev_get_psoc(p) (&psoc_)
#define reg_send_scheduler_msg_sb(a, b) QDF_STATUS_SUCCESS
#define reg_announce_chan_list(a, b) QDF_STATUS_SUCCESS
#define reg_send_pending_chan_list(a, b) QDF_STATUS_SUCCESS
static int locks;      /* one thread, only the balance counts */
#define qdf_mutex_acquire(l) (locks++, *(l) += 1)
#define qdf_mutex_release(l) (locks--, *(l) -= 1)
/* bit 0: channels 1-11, 1: 12/13 usable, 2: 12/13 at full power, 3: 5 GHz, 4: 6 GHz */
static void reg_compute_pdev_current_chan_list(struct wlan_regulatory_pdev_priv_obj *p)
{
	chans = (p->band_capability & 1 ? 3 | (p->set_fcc_channel ? 0 : 4) : 0) | (p->band_capability & 2 ? 8 : 0) |
		(six && p->band_capability & 4 ? 16 : 0);
	p->cur_chan_list[0].x = chans;
}
#define ucfg_reg_get_band reg_get_band
#define ucfg_reg_set_band reg_set_band
#define ucfg_reg_set_fcc_constraint reg_set_fcc_constraint
#define wlan_reg_band_bitmap_to_band_info(b) ((int)(b))
#define wlan_reg_is_6ghz_supported(p) (six)
#define ucfg_mlme_is_rf_test_mode_enabled(p, o) (*(o) = rf, QDF_STATUS_SUCCESS)
#define ucfg_cm_set_roam_band_mask(p, v, b) (roam = (b))
#define ucfg_cm_set_roam_band_update(p, v) QDF_STATUS_SUCCESS
#define ucfg_cm_send_deferred_roam_freqs(p, v) QDF_STATUS_SUCCESS
#define qdf_status_to_os_return(s) ((s) ? -EINVAL : 0)
static int kstrtos8(const uint8_t *s, int base, int8_t *out)
{
	int neg = *s == '-', v = 0, n = 0;
	(void)base; s += neg || *s == '+';
	for (; *s >= '0' && *s <= '9'; s++, n++) if ((v = v * 10 + *s - '0') > 999) return -ERANGE;
	if (*s == '\n') s++;
	if (!n || *s) return -EINVAL;
	v = neg ? -v : v;
	if (v < -128 || v > 127) return -ERANGE;
	*out = v; return 0;
}
int hdd_reg_set_band(struct net_device *dev, uint32_t band_bitmap);
"""
TOLD = r"""
#include <stdlib.h>
enum { WLAN_REGULATORY_SB_ID, QDF_MODULE_ID_REGULATORY, QDF_MODULE_ID_TARGET_IF, REG_MAX_CHAN_CHANGE_CBKS = 2, QDF_STATUS_E_NOMEM = 20 };
#define reg_alert(...) ((void)0)
#define qdf_mem_copy memcpy
#define qdf_spin_lock_bh(l) ((void)0)
#define qdf_spin_unlock_bh(l) ((void)0)
#define reg_check_coex_unsafe_nb_user_prefer(p) false
#define reg_fill_freq_ext_payload(p, o) ((void)0)
#define reg_restore_freq_ext_ind(o) ((void)0)
/* the n-th use of one of these fails: memory, queue, psoc reference, pdev reference */
static int fail[4], live, refs;
static bool hit(int w) { return fail[w] && !--fail[w]; }
static void *qdf_mem_malloc(size_t n) { if (hit(0)) return NULL; live++; return calloc(1, n); }
static void qdf_mem_free(void *p) { live -= p != NULL; free(p); }
#define wlan_objmgr_psoc_try_get_ref(p, i) (hit(2) ? QDF_STATUS_E_FAILURE : (refs++, 0))
#define wlan_objmgr_pdev_try_get_ref(p, i) (hit(3) ? QDF_STATUS_E_FAILURE : (refs++, 0))
#define wlan_objmgr_psoc_release_ref(p, i) ((void)refs--)
#define wlan_objmgr_pdev_release_ref(p, i) ((void)refs--)
struct avoid_freq_ind_data { int freq_list, chan_list; };
typedef void (*reg_chan_change_callback)(struct wlan_objmgr_psoc *, struct wlan_objmgr_pdev *, struct regulatory_channel *, struct avoid_freq_ind_data *, void *);
struct chan_change_cbk_entry { reg_chan_change_callback cbk; void *arg; };
struct scheduler_msg { void *bodyptr; QDF_STATUS (*callback)(struct scheduler_msg *), (*flush_callback)(struct scheduler_msg *); } Q[8]; static int queued;
static QDF_STATUS scheduler_post_message(int a, int b, int c, struct scheduler_msg *m) { if (hit(1)) return QDF_STATUS_E_FAILURE; Q[queued++] = *m; return 0; }
"""
TOLDMAIN = r"""
static unsigned seen; static int cases;
static void consumer(struct wlan_objmgr_psoc *a, struct wlan_objmgr_pdev *b, struct regulatory_channel *l, struct avoid_freq_ind_data *d, void *e) { seen = l[0].x; }
static int run(const char *v) { struct hdd_adapter a = {0}; struct net_device d = { &a }; struct hdd_priv_data p; char c[40]; a.dev = &d; sprintf(c, "SET_FCC_CHANNEL %s", v); return drv_cmd_set_fcc_channel(&a, &H, (uint8_t *)c, 15, &p); }
static void deliver(void) { for (int i = 0; i < queued; i++) Q[i].callback(&Q[i]); queued = 0; }
static void before(int c, unsigned b, bool list) { memset(fail, 0, sizeof(fail)); S.set_fcc_channel = c; S.band_capability = b; S.chan_list_recvd = list; H.curr_band = wlan_reg_band_bitmap_to_band_info(b); reg_compute_pdev_current_chan_list(&S); seen = chans; }
#define CHECK(x, ...) do { cases++; if (!(x)) { printf("BAD 6GHz=%d rf_test=%d before constraint=%d band=%u value %s, %s %d fails: ", six, rf, c, b, V[v], W[w], n); printf(__VA_ARGS__); printf("\n"); } } while (0)
int main(void)
{
	static const char *V[] = { "-1", "0", "1", "3" }, *W[] = { "allocation", "post", "psoc reference", "pdev reference" };
	PS.cbk_list[1].cbk = consumer;
	for (int m = 0; m < 4; m++) for (int c = 0; c < 2; c++) for (unsigned b = 1; b < 8; b++) for (int v = 0; v < 4; v++) {
		six = m & 1; rf = m & 2; int w = 0, n = 0, r;
		before(c, b, true); r = run(V[v]); deliver(); CHECK(!r && seen == chans, "result %d", r);
		int fcc = S.set_fcc_channel; unsigned band = S.band_capability, want = chans;
		for (w = 0; w < 4; w++) for (n = 1; n < 9; n++) {
			before(c, b, true); fail[w] = n; r = run(V[v]); deliver(); if (fail[w]) break;
			CHECK(seen == chans, "result %d, the consumers have %u, the state is %u", r, seen, chans);
			CHECK(H.curr_band == wlan_reg_band_bitmap_to_band_info(S.band_capability), "result %d, the band of HDD is another one", r);
			CHECK(r || (S.set_fcc_channel == fcc && S.band_capability == band), "success, but not set");
			r = run(V[v]); deliver(); CHECK(!r && seen == want && chans == want && S.set_fcc_channel == fcc && S.band_capability == band, "the same command once more: result %d, the consumers have %u, wanted %u", r, seen, want);
			CHECK(!live && !refs && !locks, "%d allocations, %d references and %d locks left", live, refs, locks);
		}
		/* the channel list of the firmware is not there yet: the setting waits for it */
		w = n = 0; before(c, b, false); seen = 999; r = run(V[v]); deliver(); CHECK(seen == 999 && S.set_fcc_channel == fcc && S.band_capability == band, "a setting before the channel list is lost");
		S.chan_list_recvd = true; reg_compute_pdev_current_chan_list(&S); reg_send_scheduler_msg_sb(&psoc_, &pdev_); deliver(); CHECK(seen == want, "not applied when the channel list comes");
	}
	printf("CASES %d\n", cases);
}
"""
MAIN = r"""
static void one(const char *v, int c, unsigned b)
{
	struct hdd_adapter a; struct net_device d = { &a }; struct hdd_priv_data p; char cmd[40]; int r;
	a.dev = &d; a.vdev_id = 0; S.set_fcc_channel = c; S.band_capability = b; reg_compute_pdev_current_chan_list(&S);
	snprintf(cmd, sizeof(cmd), "SET_FCC_CHANNEL %s", v);
	unsigned before = chans; r = drv_cmd_set_fcc_channel(&a, &H, (uint8_t *)cmd, 15, &p);
	for (char *q = cmd; *q; q++) if (*q == '\n') *q = '$';
	printf("%d %d %d %u|%s|%d %d %u %u %u\n", six, rf, c, b, cmd + 16, r, S.set_fcc_channel, S.band_capability, chans, before);
}
int main(void)
{
	static const char *odd[] = { "", "x", "0x", "0 1", " 0", "128", "-129", "0\n", "-1\n", "+1", "-" }; char n[8];
	for (int m = 0; m < 4; m++) for (int c = 0; c < 2; c++) for (unsigned b = 1; b < 8; b++) {
		six = m & 1; rf = m & 2;
		for (int v = -128; v < 128; v++) { snprintf(n, sizeof(n), "%d", v); one(n, c, b); }
		for (unsigned i = 0; i < sizeof(odd) / sizeof(*odd); i++) one(odd[i], c, b);
	}
}
"""
def run(text):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["clang", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c", "-", "-o", d + "/t"],
                       input=PRE + text + MAIN, text=True, check=True)
        out = subprocess.run([d + "/t"], capture_output=True, text=True, timeout=60, check=True).stdout
    return {(k, v): tuple(map(int, r.split())) for k, v, r in (l.split("|") for l in out.splitlines())}
def judge(new, ref):
    bad = []
    assert new.keys() == ref.keys() and len(new) == 4 * 2 * 7 * 267
    for (k, v), n in new.items():
        six, rf, c, b = map(int, k.split()); o = ref[k, v]
        try: known = int(v.replace("$", "")) in KNOWN or abs(int(v.replace("$", ""))) > 127 and v != "-128"
        except ValueError: known = True       # not a number: both drivers refuse it
        if v == " 0": known = True
        if known: ok, want = n == o, o
        else: ok, want = n[0] < 0 and n[1:4] == (c, b, n[4]), "an error and no change"
        if known and n[0] == 0 and bin(n[3]).count("1") < bin(o[3]).count("1"): ok = False
        if not ok: bad.append(f"6GHz={six} rf_test={rf} before constraint={c} band={b} value '{v}': {n[:4]}, wanted {want[:4] if known else want}")
    return bad
def failures(text):
    pre = PRE; load, rest = re.match(r"(struct reg_sched_payload \{.*?^\};\n)(.*)", text, re.M | re.S).groups()
    for a, b in (("#define reg_send_scheduler_msg_sb(a, b) QDF_STATUS_SUCCESS\n#define reg_announce_chan_list(a, b) QDF_STATUS_SUCCESS\n#define reg_send_pending_chan_list(a, b) QDF_STATUS_SUCCESS\n", ""), ("struct wlan_regulatory_psoc_priv_obj { int x; } PS;\n", "")):
        assert pre.count(a) == 1; pre = pre.replace(a, b)
    ps = "struct wlan_regulatory_psoc_priv_obj { int cbk_list_lock; struct chan_change_cbk_entry cbk_list[2]; bool ch_avoid_ind; int avoid_freq_list, unsafe_chan_list; } PS;\n"
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["clang", "-w", "-Werror=implicit-function-declaration", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c", "-", "-o", d + "/t"],
                       input=pre + TOLD + ps + load + rest + TOLDMAIN, text=True, check=True)
        p = subprocess.run([d + "/t"], capture_output=True, text=True, timeout=60)
    n = re.search(r"^CASES (\d+)$", p.stdout, re.M); assert n and p.returncode == 0, (p.stdout + p.stderr)[-600:]
    return int(n.group(1)), re.findall(r"^BAD (.*)$", p.stdout, re.M)
ref, text = run(code(old)), code(src)
new = run(text)
print("chip without 6 GHz, before: constraint 1, band 3 (after a 0). ret/constraint/band")
for v in ("-1", "0", "1", "3", "2", "-2", "127"):
    print(f"  value {v:>3}: 5.4 {ref['0 0 1 3', v][:3]}  this source {new['0 0 1 3', v][:3]}")
bad = judge(new, ref)
print(f"{'FAIL' if bad else 'PASS'} {len(new)} cases against 5.4, {len(bad)} wrong"); print("".join("  " + b + "\n" for b in bad[:12]), end="")
if bad: sys.exit(1)
way = told(src); n, bad = failures(way)
print(f"{'FAIL' if bad else 'PASS'} {n} checks of failed notifications, {len(bad)} wrong"); print("".join("  " + b + "\n" for b in bad[:12]), end="")
if bad: sys.exit(1)
PLANTS = {
    "country value 3 restricts": ("\tcase 3:\n\t\tfcc_constraint = false;", "\t\tfcc_constraint = false;\n\t\tbreak;\n\tcase 3:\n\t\tfcc_constraint = true;"),
    "value -1 keeps the limit": ("\tcase -1:\n", "\tcase -1:\n\t\tfcc_constraint = true;\n\t\tbreak;\n"),
    "bands come back only with 6 GHz": ("\t\t\tband_bitmap = REG_BAND_MASK_ALL;", "\t\t\tband_bitmap = six ? REG_BAND_MASK_ALL : 0;"),
    "an unknown value lifts the limit": ('hdd_err("unknown fcc parameter %d", input_value);\n\t\treturn -EINVAL;', "fcc_constraint = false;"),
    "0 leaves 6 GHz on": ("(BIT(REG_BAND_5G) | BIT(REG_BAND_2G))", "REG_BAND_MASK_ALL"),
    "0 disables 5 GHz": ("(BIT(REG_BAND_5G) | BIT(REG_BAND_2G))", "BIT(REG_BAND_2G)"),
}
for name, (a, b) in PLANTS.items():
    assert text.count(a) == 1, "cannot plant: " + name
    n = len(judge(run(text.replace(a, b)), ref)); print(f"{'PASS' if n else 'FAIL'} planted '{name}': {n} wrong"); bad += [] if n else [name]
TOLD_PLANTS = {
    "the constraint stays without a notification": ("\tif (QDF_IS_STATUS_ERROR(status))\n\t\tgoto unlock;\n\n\tpdev_priv_obj->set_fcc_channel =", "\tpdev_priv_obj->set_fcc_channel ="),
    "the channel list is not computed again": ("set_fcc_channel = fcc_constraint;\n\treg_compute_pdev_current_chan_list(pdev_priv_obj);\n", "set_fcc_channel = fcc_constraint;\n"),
    "the band stays without a notification": ("\tif (QDF_IS_STATUS_ERROR(status))\n\t\tgoto unlock;\n\n\tpdev_priv_obj->band_capability =", "\tpdev_priv_obj->band_capability ="),
    "HDD remembers a band which was not set": ("\tif (QDF_IS_STATUS_ERROR(ucfg_reg_set_band(", "\thdd_ctx->curr_band = wlan_reg_band_bitmap_to_band_info(band_bitmap);\n\tif (QDF_IS_STATUS_ERROR(ucfg_reg_set_band("),
    "a setting before the channel list is dropped": ("\tif (!pdev_priv_obj->chan_list_recvd)\n\t\treturn QDF_STATUS_SUCCESS;\n", "\tif (!pdev_priv_obj->chan_list_recvd)\n\t\treturn QDF_STATUS_E_FAILURE;\n"),
    "memory is needed after the post": ("\tcbk_list = psoc_priv_obj->cbk_list;\n", "\tvoid *late = qdf_mem_malloc(8);\n\tif (!late)\n\t\treturn;\n\tqdf_mem_free(late);\n\tcbk_list = psoc_priv_obj->cbk_list;\n"),
}
for name, (a, b) in TOLD_PLANTS.items():
    assert way.count(a) == 1, "cannot plant: " + name
    n = failures(way.replace(a, b))[1]; print(f"{'PASS' if n else 'FAIL'} planted '{name}': {len(n)} wrong, first: {(n or ['-'])[0][:150]}"); bad += [] if n else [name]
sys.exit(bool(bad))
