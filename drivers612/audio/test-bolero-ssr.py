"""Inject Bolero SSR failures into both clock votes and the sync window."""
from pathlib import Path
import subprocess
import sys
import tempfile

path = (Path(sys.argv[1]) if len(sys.argv) > 1 else
        Path(__file__).parent / 'audio-kernel/asoc/codecs/bolero/bolero-clk-rsc.c')
source = path.read_text()
data = source[source.index('struct bolero_clk_rsc {'):source.index('static int bolero_clk_rsc_cb')]
body = source[source.index('static char __iomem *bolero_clk_rsc_get_clk_muxsel'):
              source.index('static int bolero_clk_rsc_check_and_update_va_clk')]
code = r"""
#include <stdio.h>
#include <stdbool.h>
#include <errno.h>
#define MAX_CLK 8
#define NPL_CLK_OFFSET 4
#define DEFINE_RATELIMIT_STATE(name,a,b) int name = 0
#define __ratelimit(x) (*(x))
#define pr_err(...)
#define dev_err_ratelimited(...)
#define dev_dbg(...)
#define mutex_lock(p) (++(p)->held)
#define mutex_unlock(p) (--(p)->held)
#define EXPORT_SYMBOL(x)
#define __iomem
#define iowrite32(v,p) (*(p)=(v))
#define ioread32(p) (*(p))
typedef unsigned int u32;
enum { TX_CORE_CLK, RX_CORE_CLK, WSA_CORE_CLK, VA_CORE_CLK };
struct mutex { int held; };
struct device { int parent; };
struct clk { int votes; };
""" + data + r"""
static struct bolero_clk_rsc state;
#define bolero_get_rsc_clk_device_ptr(x) dev
#define dev_get_drvdata(x) (&state)
static struct clk *fail;
static int underflow;
static int clk_prepare_enable(struct clk *p) {
    if (!p) return 0;
    if (p == fail) return -EIO;
    ++p->votes;
    return 0;
}
static void clk_disable_unprepare(struct clk *p) {
    if (p && --p->votes < 0) underflow++;
}
#define __clk_is_enabled(p) ((p) && (p)->votes > 0)
""" + body + r"""
static int request(int id, bool enable) {
    if (!id) return bolero_clk_rsc_mux0_clk_request(&state, id, enable);
    return bolero_clk_rsc_mux1_clk_request(&state, id, enable);
}
static int trial(int id, int nested, int npl, int fault, int mode) {
    struct device dev = {0};
    struct clk clocks[8] = {0};
    char mux = 0;
    state = (struct bolero_clk_rsc){.rx_clk_muxsel=&mux, .va_clk_muxsel=&mux,
                                     .wsa_clk_muxsel=&mux, .dev_up_gfmux=true};
    for (int i=0; i<4; i++) {
        state.clk[i] = &clocks[i];
        if (npl) state.clk[i+4] = &clocks[i+4];
    }
    fail = NULL;
    underflow = 0;
    for (int i=0; i<nested; i++)
        if (request(id, true)) return 1;
    fail = fault ? &clocks[id+(fault==2 ? 4 : 0)] : NULL;
    int err = bolero_rsc_clk_reset(&dev, id);
    int bad = err != (fault ? -EIO : 0) || state.clk_cnt[id] != nested ||
              clocks[id].votes != !fault || clocks[id+4].votes != (npl && !fault);
    if (mode == 0) fail = NULL;
    if (mode < 2) {
        bolero_clk_rsc_enable_all_clocks(&dev, true);
        bolero_clk_rsc_enable_all_clocks(&dev, false);
        int expected = !(fault && mode == 1);
        bad |= clocks[id].votes != expected || clocks[id+4].votes != (npl && expected);
    }
    if (mode == 1 && fault)
        bad |= request(id, true) != -EIO || state.clk_cnt[id] != nested;
    fail = NULL;
    /* Change demand during sync or fail sync with an existing vote. */
    if (mode >= 4) {
        if (mode == 6) fail = &clocks[id];
        bolero_clk_rsc_enable_all_clocks(&dev, true);
        fail = NULL;
        if (mode == 4) {
            bad |= request(id, true) != 0;
            nested++;
        } else if (mode == 5) {
            while (nested > 0) {
                bad |= request(id, false) != 0;
                nested--;
            }
        }
        bolero_clk_rsc_enable_all_clocks(&dev, false);
        int expected = nested && !(mode == 6 && fault);
        bad |= clocks[id].votes != expected || clocks[id+4].votes != (npl && expected);
    }
    if (mode == 3)
        bad |= bolero_rsc_clk_reset(&dev, id) != 0;
    if (mode != 2) {
        bad |= request(id, true) != 0 || state.clk_cnt[id] != nested+1 ||
               clocks[id].votes != 1 || clocks[id+4].votes != npl;
        nested++;
    }
    while (nested--) bad |= request(id, false) != 0;
    for (int i=0; i<8; i++) bad |= clocks[i].votes != 0 || state.clk_cnt[i] != 0;
    return !!(bad || underflow || state.rsc_clk_lock.held);
}
int main(void) {
    int errors = 0, tests = 0;
    for (int id=0; id<4; id++)
        for (int n=1; n<=2; n++)
            for (int pair=0; pair<=1; pair++)
                for (int fault=0; fault<=1+pair; fault++)
                    for (int mode=0; mode<7; mode++) {
                        tests++;
                        errors += trial(id,n,pair,fault,mode);
                    }
    printf("Bolero SSR: %d/%d failed\n", errors, tests);
    return errors != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'check'
    subprocess.run(['cc', '-std=c11', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe], timeout=5).returncode)
