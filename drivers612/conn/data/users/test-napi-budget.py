"""Compile the WAN poll callback and receive loop with a finite GSI queue.
Usage: python3 users/test-napi-budget.py IPA_V3
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])


def extract(source, pattern):
    match, = re.findall(pattern, (root / source).read_text(), re.M | re.S)
    return match + '\n'


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
typedef unsigned u32;
struct napi_struct { int dummy; };
struct ipa_active_client_logging_info { int dummy; };
struct gsi_chan_xfer_notify { int dummy; };
struct ipa3_sys_context {
    int curr_polling_state, len, pm_hdl;
    struct napi_struct *napi_obj;
    struct { int napi_sort_page_thrshld_cnt; } *common_sys;
    void (*repl_hdlr)(struct ipa3_sys_context *);
};
struct ipa3_ep_context { int valid, client; struct ipa3_sys_context *sys; };
static struct {
    u32 ipa_num_pipes, ipa_wan_aggr_pkt_cnt;
    int enable_napi_chain;
    struct { int eot_activity; } transport_pm;
    struct ipa3_ep_context ep[1];
} ctx, *ipa3_ctx = &ctx;
static struct { u32 ipa3_to_apps_hdl; } wan, *rmnet_ipa3_ctx = &wan;
static int queued, processed, complete, rearm, pending, scheduled, low, forwarded;
#define KERNEL_VERSION(a,b,c) (((a)<<16)+((b)<<8)+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6,12,0)
#define IPA_ACTIVE_CLIENTS_PREP_SPECIAL(l,s) ((void)(l))
#define IPA_ACTIVE_CLIENTS_DEC_EP_NO_BLOCK(...)
#define IPA_EP_NOT_ALLOCATED (-1)
#define IPAERR(...)
#define IPAWANDBG_LOW(...)
#define IPADBG_LOW(...)
#define ipa_get_ep_mapping(x) 0
#define ipa3_wan_def_sys(i) NULL
#define ipa_pm_activate(...)
#define trace_ipa3_napi_poll_entry(...)
#define trace_ipa3_napi_poll_exit(...)
#define trace_ipa3_napi_rx_poll_cnt(...)
#define trace_ipa3_napi_rx_poll_num(...)
#define queue_delayed_work(...)
#define atomic_read(x) (*(x))
#define atomic_set(x,y) (*(x)=(y))
#define min_t(t,x,y) ((t)(x)<(t)(y)?(t)(x):(t)(y))
#define max_t(t,x,y) ((t)(x)>(t)(y)?(t)(x):(t)(y))
#define min(x,y) min_t(int,x,y)
#define GSI_STATUS_PENDING_IRQ 7
#define napi_complete(n) (++complete)
#define napi_schedule(n) (++scheduled)
static void replenish(struct ipa3_sys_context *sys) { sys->len=low?1:512; }
static int ipa3_rx_switch_to_intr_mode(struct ipa3_sys_context *sys) {
    ++rearm;
    if (!pending) return 0;
    queued=pending; pending=0;
    return -GSI_STATUS_PENDING_IRQ;
}
"""
for name in ('NAPI_WEIGHT', 'IPA_WAN_AGGR_PKT_CNT', 'IPA_WAN_NAPI_MAX_FRAMES',
             'IPA_DEFAULT_SYS_YELLOW_WM'):
    source = 'ipa_i.h' if name in ('NAPI_WEIGHT', 'IPA_WAN_AGGR_PKT_CNT') else 'ipa_dp.c'
    code += extract(source, rf'^#define {name} [^\n]+')

code += r"""
static int ipa_poll_gsi_n_pkt(struct ipa3_sys_context *sys,
        struct gsi_chan_xfer_notify *buf, int n, int *out) {
    assert(n>0 && n<=IPA_WAN_NAPI_MAX_FRAMES);
    if (!queued) return 1;
    *out=min(n,queued); queued-=*out;
    return 0;
}
static void ipa3_rx_napi_chain(struct ipa3_sys_context *sys,
        struct gsi_chan_xfer_notify *buf, int n) {
    processed+=n; sys->len-=n;
}
"""
code += extract('ipa_dp.c', r'^int ipa3_rx_poll\([^;{]+\)\s*\{.*?^\}')
code += r"""
static int record_poll(u32 handle, int allowance) {
    forwarded=allowance;
    return ipa3_rx_poll(handle, allowance);
}
#define ipa3_rx_poll record_poll
"""
code += extract('rmnet_ipa.c', r'^static int ipa3_rmnet_poll\([^;{]+\)\s*\{.*?^\}')
code += r"""
static int failed, tests;
static void check(int budget, int depth, int cost, int chain, int more, int starved,
                  int ring, int expected, int ret, int done) {
    struct ipa3_sys_context sys={.curr_polling_state=1,.len=ring,.repl_hdlr=replenish};
    typeof(*sys.common_sys) common={0};
    sys.common_sys=&common;
    ctx.ipa_num_pipes=1;
    ctx.ep[0]=(struct ipa3_ep_context){.valid=1,.sys=&sys};
    ctx.ipa_wan_aggr_pkt_cnt=cost;
    ctx.enable_napi_chain=chain;
    queued=depth; pending=more; low=starved;
    processed=complete=rearm=scheduled=forwarded=0;
    int rc=ipa3_rmnet_poll(NULL,budget);
    ++tests;
    if (forwarded!=budget || processed!=expected || rc!=ret || complete!=done ||
        rearm!=done || scheduled!=!!more || (!budget && common.napi_sort_page_thrshld_cnt)) {
        ++failed;
        printf("budget=%d depth=%d cost=%d chain=%d pending=%d low=%d ring=%d "
               "forwarded=%d rx=%d/%d rc=%d/%d complete=%d/%d rearm=%d scheduled=%d\n",
               budget,depth,cost,chain,more,starved,ring,forwarded,processed,expected,
               rc,ret,complete,done,rearm,scheduled);
    }
}
int main(void) {
    for (int c=0;c<=1;++c) {
        check(0,12,1,c,0,0,512,0,0,0);
        check(8,12,1,c,0,0,512,8,8,0);
        check(64,12,1,c,0,0,512,12,12,1);
        check(64,64,1,c,0,0,512,64,64,0);
        check(8,3,1,c,0,0,512,3,3,1);
        check(8,3,1,c,0,1,512,3,8,0);
        check(8,8,1,c,0,0,8,8,7,1);
        check(8,0,3,c,0,0,512,0,0,1);
        check(8,1,3,c,0,0,512,1,3,1);
        check(8,4,3,c,0,0,512,2,8,0);
        check(1,4,3,c,0,0,512,1,1,0);
        check(96,90,1,c,0,0,512,90,90,1);
        check(96,120,1,c,0,0,512,96,96,0);
        check(64,3,1,c,4,0,512,7,7,2);
    }
    printf("%d/%d failed\n",failed,tests);
    return !!failed;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = tmp + '/poll'
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-fsanitize=undefined',
                    '-fno-sanitize-recover=all', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe], timeout=5).returncode)
