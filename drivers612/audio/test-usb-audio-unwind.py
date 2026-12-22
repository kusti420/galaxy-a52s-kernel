#!/usr/bin/env python3
"""Host test of the USB audio offload error paths: real code of usb_audio_qmi_svc.c (the handler's enable
branch, prepare_qmi_response's event ring set-up and its error labels) after bsp612/patches/soc-repo/0028.
usage: test-usb-audio-unwind.py [soc-repo dir] (default: ../../bsp612/soc-repo, not in git)."""
import subprocess, sys, tempfile, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
repo = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'bsp612/soc-repo'
patch = ROOT / 'bsp612/patches/soc-repo/0030-usb-audio-qmi-undo-a-failed-stream-setup.patch'
with tempfile.TemporaryDirectory() as t:
    f = Path(t, 'sound/usb/usb_audio_qmi_svc.c'); f.parent.mkdir(parents=True)
    shutil.copy(repo / 'sound/usb/usb_audio_qmi_svc.c', f)
    if patch.exists() and 'bool new_ir' not in f.read_text():
        subprocess.run(['patch', '-s', '-p1', '--fuzz=0', '-d', t, '-i', str(patch)], check=True)
    s = f.read_text()
    fn = s[s.index('static int prepare_qmi_response('):]
    decl = 'bool new_ir, new_er;' if 'bool new_ir, new_er;' in fn else ''
    setup = fn[fn.index('\t/* event ring */'):fn.index('\tresp->speed_info_valid = 1;')]
    labels = fn[fn.index('unmap_er:\n'):fn.index('drop_sync_ep:\n')]
    h = s[s.index('static void handle_uaudio_stream_req('):]
    branch = h[h.index('\tif (req_msg->enable) {\n\t\tmutex_lock'):h.index('\t} else {\n\t\tinfo = &uadev')] + '\t}\n'
    STUB = r'''
#include <assert.h>
#include <stdio.h>
#include <stdbool.h>
#include <errno.h>
#define PAGE_SIZE 4096
#define IOVA_BASE 0x1000
#define MEM_EVENT_RING 0
#define PREPEND_SID_TO_IOVA(v, s) (v)
#define USB_AUDIO_DEVICE_SPEED_INVALID_V01 -1
#define dev_err(d, ...) do {} while (0)
#define uaudio_dbg(...) do {} while (0)
struct sg_table { struct scat { int x; unsigned long dma; } *sgl; };
#define sg_page(s) (s)
#define page_to_phys(p) 0x5000UL
#define sg_dma_address(s) 0x5000UL
#define sg_free_table(s) do {} while (0)
static struct { void *dev; int intr_num, sid; bool er_mapped; } q, *uaudio_qdev = &q;
static struct { int sb; } uadev[1];
static int ir, speed, fail_buffer;
static int xhci_sideband_create_interrupter(int sb, int n, bool a, int i, int nr) { if (ir) return -EBUSY; ir = 1; return 0; }
static void xhci_sideband_remove_interrupter(int sb) { ir = 0; }
static struct sg_table *xhci_sideband_get_event_buffer(int sb) { static struct scat c; static struct sg_table t = { &c }; return fail_buffer || !ir ? 0 : &t; }
static unsigned long uaudio_iommu_map(int m, bool c, unsigned long pa, int n, void *s) { q.er_mapped = true; return IOVA_BASE; }
static void uaudio_iommu_unmap(int m, unsigned long va, int a, int b) { q.er_mapped = false; }
static int get_speed_info(int x) { return speed; }
struct resp { struct { struct { unsigned long pa, va; int size; } evt_ring; } xhci_mem_info; int speed_info; };
static struct { struct { int speed; } *dev; } subs_s;
static int setup(void)
{
	struct resp r, *resp = &r; struct sg_table *sgt; struct { struct { struct { void *sysdev; } *bus; int speed; } *dev; } *subs;
	static struct { void *sysdev; } bus; static struct { __typeof__(bus) *bus; int speed; } dev = { &bus, 3 };
	static struct { __typeof__(dev) *dev; } sub = { &dev }; subs = (void *)&sub;
	unsigned long va, xhci_pa; int ret = 0, card_num = 0; bool dma_coherent;
	''' + decl + r'''
#define dev_is_dma_coherent(d) true
''' + setup + r'''
	return 0;
''' + labels + r'''
drop_sync_ep:
	return ret;
}
/* the handler's enable branch */
struct atomic { int v; };
static void atomic_inc(struct atomic *a) { a->v++; } static void atomic_dec(struct atomic *a) { a->v--; }
static struct { struct atomic in_use; } ua[1];
static int enable_ret, prepare_ret, prepared, disabled_with_in_use;
static int enable_audio_stream(void *s, int f, int c, int r, int d) { if (!enable_ret) prepared++; return enable_ret; }
static void disable_audio_stream(void *s) { prepared--; disabled_with_in_use = ua[0].in_use.v; }
static int prepare_qmi_response(void *s, void *m, void *r, int i) { return prepare_ret; }
#define map_pcm_format(x) 0
#define mutex_lock(x) do {} while (0)
#define mutex_unlock(x) do {} while (0)
static int handler(void)
{
	static struct { int enable, audio_format, number_of_ch, bit_rate; } m = { 1 }, *req_msg = &m;
	static struct { int mutex; } c, *chip = &c; static int resp; void *subs = 0;
	int ret, pcm_card_num = 0, datainterval = 0, info_idx = 0;
#define uadev ua
''' + branch + r'''
	return ret;
}
#undef uadev
int main(void)
{
	/* one stream, set-up fails: nothing left behind, the retry works */
	speed = -1; assert(setup() == -ENODEV && !ir && !q.er_mapped);
	speed = 3; assert(!setup() && ir && q.er_mapped);
	/* second stream of the card fails at every ring step: the first keeps its ring */
	speed = -1; assert(setup() == -ENODEV); assert(ir && "interrupter of the running stream removed"); assert(q.er_mapped && "event ring of the running stream unmapped");
	speed = 3; fail_buffer = 1; assert(setup() == -ENODEV && ir && q.er_mapped);
	fail_buffer = 0; assert(!setup());
	/* handler: a failed reply undoes the enable, before in_use is dropped */
	prepare_ret = -ENOMEM; assert(handler() == -ENOMEM);
	assert(!prepared && "stream left prepared"); assert(disabled_with_in_use == 1 && !ua[0].in_use.v);
	prepare_ret = 0; enable_ret = -EINVAL; assert(handler() == -EINVAL && !prepared);	/* nothing to undo */
	enable_ret = 0; assert(!handler() && prepared == 1 && ua[0].in_use.v == 1);
	/* second stream fails while the first runs */
	prepare_ret = -ENODEV; assert(handler() && prepared == 1 && ua[0].in_use.v == 1);
	puts("PASS usb audio offload unwind: one and two streams, retry, enable failure");
	return 0;
}
'''
    c = Path(t, 't.c'); c.write_text(STUB)
    subprocess.run(['cc', '-w', '-o', t + '/t', str(c)], check=True)
    subprocess.run([t + '/t'], check=True, timeout=10)
