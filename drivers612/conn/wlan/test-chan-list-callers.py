#!/usr/bin/env python3
"""The DFS setting, the NOL and the LTE coex avoid list change the channel list from a command, a WMI tasklet or a NOL timer. Compiles the real
functions: every computation and message is made with the chan_list_lock, the lock is never taken in atomic context, and there a work does it.
Usage: test-chan-list-callers.py SRC (SRC has qca-wifi-host-cmn with the patches)"""
import os, re, subprocess, sys, tempfile
base = os.path.join(sys.argv[1], "qca-wifi-host-cmn/umac/regulatory/core/src/")
read = lambda f: open(base + f, errors="replace").read()
def fn(f, name, need=True):
    m = re.search(r"^(?:static )?[a-zA-Z][\w \*]*(?:\n)?\b" + name + r"\([^;{]*\)\n\{.*?^\}\n", read(f), re.M | re.S)
    assert m or not need, name + " is missing"
    return m.group() if m else ""
real = [fn("reg_callbacks.c", n, False) for n in ("reg_compute_and_send_chan_list", "reg_chan_list_work_handler", "reg_update_chan_list")]
real += [fn("reg_services_common.c", "reg_enable_dfs_channels"), fn("reg_services_common.c", "reg_update_nol_ch_for_freq"), fn("reg_lte.c", "reg_update_unsafe_ch")]
new = bool(real[2])
C = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE };
enum direction { NORTHBOUND, SOUTHBOUND };
enum channel_enum { CH0 };
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define reg_err(...) ((void)0)
#define reg_info(...) ((void)0)
#define IS_VALID_PDEV_REG_OBJ(p) ((p) != NULL)
#define IS_VALID_PSOC_REG_OBJ(p) ((p) != NULL)
typedef struct { int depth; } qdf_mutex_t;
typedef struct { bool queued; } qdf_work_t;
struct regulatory_channel { bool nol_chan; };
struct wlan_objmgr_pdev { int x; };
struct wlan_objmgr_psoc { int x; };
struct wlan_regulatory_pdev_priv_obj {
	struct wlan_objmgr_pdev *pdev_ptr;
	struct regulatory_channel mas_chan_list[1], cur_chan_list[1];
	bool dfs_enabled;
	qdf_mutex_t chan_list_lock;
	qdf_work_t chan_list_work;
};
struct wlan_regulatory_psoc_priv_obj { bool ch_avoid_ind; };
struct wlan_lmac_if_reg_tx_ops { void (*fill_umac_legacy_chanlist)(struct wlan_objmgr_pdev *, struct regulatory_channel *); };
static struct wlan_objmgr_pdev pdev;
static struct wlan_objmgr_psoc the_psoc;
static struct wlan_regulatory_pdev_priv_obj priv = { .pdev_ptr = &pdev };
static struct wlan_regulatory_psoc_priv_obj psoc_priv;
static struct wlan_lmac_if_reg_tx_ops the_tx_ops;
static int atomic, computed, sent, bad;
static const char *where;
#define check(c, what) do { if (!(c)) { printf("FAIL %s: %s\n", where, what); bad = 1; } } while (0)
#define in_interrupt() (atomic == 1)
#define irqs_disabled() (atomic == 2)
#define in_atomic() (atomic == 3)
static void qdf_mutex_acquire(qdf_mutex_t *l) { check(!atomic, "the mutex is taken in atomic context"); l->depth++; }
static void qdf_mutex_release(qdf_mutex_t *l) { check(l->depth-- > 0, "released without being held"); }
static void qdf_sched_work(void *h, qdf_work_t *w) { w->queued = true; }
static void reg_compute_pdev_current_chan_list(struct wlan_regulatory_pdev_priv_obj *p) { check(p->chan_list_lock.depth, "the list is computed without the lock"); computed++; }
static QDF_STATUS send(void) { check(priv.chan_list_lock.depth, "the message is posted without the lock"); sent++; return QDF_STATUS_SUCCESS; }
#define reg_send_scheduler_msg_sb(a, b) send()
#define reg_send_scheduler_msg_nb(a, b) send()
#define reg_send_changed_chan_list(a, b, d) send()
#define reg_get_pdev_obj(p) (&priv)
#define reg_get_psoc_obj(p) (&psoc_priv)
#define reg_get_psoc_tx_ops(p) (&the_tx_ops)
#define wlan_pdev_get_psoc(p) (&the_psoc)
#define reg_get_psoc_mas_chan_list(a, b) ((struct regulatory_channel *)NULL)
#define reg_get_chan_enum_for_freq(f) (CH0)
#define reg_is_chan_enum_invalid(e) false
#define reg_process_ch_avoid_freq(a, b) QDF_STATUS_SUCCESS
""" + "\n".join(real) + r"""
static void after(void)
{
	if (atomic) {
		check(!computed && !sent, "atomic context computes itself");
		check(priv.chan_list_work.queued, "no work is queued");
		atomic = 0;
#if NEW
		if (priv.chan_list_work.queued)
			reg_chan_list_work_handler(&priv);
#endif
	}
	check(computed == 1 && sent == 1, "not computed and posted exactly once");
	check(!priv.chan_list_lock.depth, "the lock stays held");
	computed = sent = 0;
	priv.chan_list_work.queued = false;
}
int main(void)
{
	static const char *const ctx[] = { "a command", "a tasklet", "irqs off", "a spinlock" };
	uint16_t freq = 5260;
	char name[64];

	where = name;
	for (int c = 0; c < 4; c++) {
		snprintf(name, sizeof(name), "DFS setting from %s", ctx[c]);
		atomic = c; priv.dfs_enabled = false;
		check(!reg_enable_dfs_channels(&pdev, true), "an error"); after();
		snprintf(name, sizeof(name), "NOL change from %s", ctx[c]);
		atomic = c; reg_update_nol_ch_for_freq(&pdev, &freq, 1, true); after();
		check(priv.mas_chan_list[0].nol_chan, "the NOL flag is not set");
		snprintf(name, sizeof(name), "avoid list from %s", ctx[c]);
		atomic = c; reg_update_unsafe_ch(&the_psoc, &pdev, NULL); after();
		priv.mas_chan_list[0].nol_chan = false;
	}
	puts(bad ? "chan list callers: FAIL" : "chan list callers: ok");
	return bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    open(d + "/t.c", "w").write(C)
    subprocess.run(["gcc", "-Wall", "-Wno-unused", "-Werror", "-DNEW=%d" % new, "-o", d + "/t", d + "/t.c"], check=True)
    sys.exit(subprocess.run([d + "/t"]).returncode)
