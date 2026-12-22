"""Replay the BAR diagnostic from a qca-wifi-host-cmn/dp/wifi3.0 directory."""
from pathlib import Path
import subprocess
import sys
import tempfile

stub = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HZ 250
#define DP_MAX_TIDS 17
#define DP_MOD_ID_GENERIC_STATS 0
#define HAL_REO_CMD_SUCCESS 0
#define CMD_GET_QUEUE_STATS 1
#define CMD_FLUSH_CACHE 2
#define QDF_IS_STATUS_SUCCESS(s) ((s)==0)
#define qdf_mem_zero(p,n) memset(p,0,n)
#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_set(p,v) (*(p)=(v))
#define dp_check_pdev_exists(s,p) 1
#define dp_err_rl(...)
#define init_waitqueue_head(p) (*(p)=0)
#define wake_up(p) (*(p)=1)
#define atomic_set qdf_atomic_set
#define atomic_read qdf_atomic_read
#define atomic_read_acquire atomic_read
#define atomic_inc_return(p) (++*(p))
#define atomic_add(n,p) (*(p)+=(n))
#define WRITE_ONCE(x,v) ((x)=(v))
#define refcount_set atomic_set
#define refcount_dec_and_test(p) refcount_sub_and_test(1,p)
#define msecs_to_jiffies(ms) (((ms)*HZ+999)/1000)
typedef int QDF_STATUS, refcount_t, wait_queue_head_t, atomic_t;
static bool refcount_sub_and_test(int n,int *p){
    assert(n>0 && *p>=n);
    return !(*p-=n);
}
static int live, oom;
static void *qdf_mem_malloc(size_t n) {
    if(oom) return NULL;
    live++;
    return calloc(1,n);
}
static void qdf_mem_free(void *p){live--;free(p);}
struct dp_soc { int cmn_init_done; } soc={1};
struct dp_pdev {
    struct dp_soc *soc;
    int stats_cmd_complete;
    struct { struct { unsigned bar_recv_cnt; } rx; } stats;
} device={&soc};
struct dp_vdev { struct dp_pdev *pdev; } vdev={&device};
struct dp_rx_tid { int hw_qdesc_vaddr_unaligned; uint64_t hw_qdesc_paddr; };
struct dp_peer { struct dp_vdev *vdev; struct dp_rx_tid rx_tid[DP_MAX_TIDS]; } peer={&vdev};
struct hal_reo_cmd_params {
    struct { int need_status,addr_lo,addr_hi; } std;
    struct { struct { int flush_no_inval; } fl_cache_params; } u;
};
struct hal_reo_queue_status { struct { int status; } header; int bar_rcvd_cnt; };
union hal_reo_status { struct hal_reo_queue_status queue_status; };
typedef void (*dp_rxtid_stats_cmd_cb)(struct dp_soc *,void *,union hal_reo_status *);
static char output[128];
static int reported;
#define DP_PRINT_STATS(...) do { \
    snprintf(output,sizeof(output),__VA_ARGS__); \
    if(!strcmp(output,"REO stats failure 1")) reported++; \
} while(0)
static int peers=1;
#define dp_pdev_iterate_peer_lock_safe(p,fn,arg,id) \
    ({ for(int i=0;i<peers;i++) fn(&soc,&peer,arg); true; })
struct event {dp_rxtid_stats_cmd_cb fn; void *ctx; int value,status;};
static struct event pending[128];
static int first,last,inline_n,fail_at,bad_at,attempt,timeout,waits,ticks,interrupt;
static void deliver(void) {
    assert(first<last);
    struct event e=pending[first++];
    union hal_reo_status r={.queue_status={{e.status},e.value}};
    e.fn(&soc,e.ctx,&r);
}
static int dp_reo_send_cmd(struct dp_soc *s,int cmd,struct hal_reo_cmd_params *p,
                           dp_rxtid_stats_cmd_cb fn, void *ctx) {
    if(cmd==CMD_FLUSH_CACHE) return 0;
    if(++attempt==fail_at) return -1;
    pending[last++]=(struct event){fn,ctx,attempt==1?3:7,attempt==bad_at};
    if(attempt<=inline_n) deliver();
    return 0;
}
static void schedule_timeout_interruptible(int t) {
    ticks+=t; waits++;
    if(t>0 && !timeout && first<last) deliver();
}
#define wait_event_interruptible_timeout(w,condition,t) ({ \
    int ret=1; if(!(condition)){waits++; ticks+=(t); \
    if(interrupt) ret=-1; else { \
    while((t)>0 && !timeout && first<last && !(condition)) deliver(); \
    ret=(condition)?1:0; }} ret; })
'''

main = r'''
static int errors;
static void run(const char *label,int queues,int immediate,int stall,int expected,
                bool partial,int expected_waits) {
    for(int i=0;i<DP_MAX_TIDS;i++) peer.rx_tid[i].hw_qdesc_vaddr_unaligned=i<queues;
    inline_n=immediate; timeout=stall; ticks=attempt=waits=reported=0;
    unsigned cached=device.stats.rx.bar_recv_cnt;
    query(&device);
    char want[128];
    snprintf(want,sizeof(want),"BAR Received Count: = %u%s",expected,partial?" (partial)":"");
    bool ok=!strcmp(output,want) && waits==expected_waits && ticks==3*expected_waits;
    ok=ok && reported==!!bad_at;
    ok=ok && device.stats.rx.bar_recv_cnt==(partial?cached:expected);
    printf("%s %s [%s] waits=%d ticks=%d\n",ok?"PASS":"FAIL",label,output,waits,ticks);
    errors+=!ok;
    fail_at=bad_at=interrupt=oom=0;
    peers=1;
    if(strcmp(label,"timeout") && strcmp(label,"signal")){
        while(first<last) deliver();
        assert(!live);
        device=(struct dp_pdev){&soc};
    }
}
int main(void) {
    run("split",2,1,0,10,0,1);
    run("delayed",2,0,0,10,0,1);
    device.stats.rx.bar_recv_cnt=41;
    run("timeout",2,1,1,3,1,1);
    run("stale-during-next",1,0,0,3,0,1);
    while(first<last) deliver();
    run("zero",0,0,0,0,0,0);
    run("inline",2,2,0,10,0,0);
    run("all-tids",17,17,0,115,0,0);
    bad_at=2; run("drain",2,2,0,3,1,0);
    fail_at=2; run("reject-one",2,1,0,3,1,0);
    fail_at=1; run("reject-only",1,0,0,0,1,0);
    peers=2; run("two-peers",2,4,0,24,0,0);
    oom=1; run("oom",1,0,0,0,1,0);
    interrupt=1; run("signal",1,0,0,0,1,1);
    while(first<last) deliver();
    run("after-late",1,1,0,3,0,0);
    run("no-reply",2,0,1,0,1,1);
    fail_at=1; run("reject-first",2,0,0,7,1,1);
    assert(!live && first==last);
    return !!errors;
}
'''

def function(src, name):
    start = src.index(name)
    return src[start:src.index('\n}', start)+2]+'\n'

def extract(folder):
    stats = (folder/'dp_stats.c').read_text()
    peer = (folder/'dp_peer.c').read_text()
    code = function(peer, 'int dp_peer_rxtid_stats(')
    if 'struct dp_bar_result {' in stats:
        code += stats[stats.index('struct dp_bar_result {'):stats.index('void\ndp_print_pdev_tx_stats(')]
    else:
        code += next(line for line in stats.splitlines()
                     if line.startswith('#define STATS_PROC_TIMEOUT'))+'\n'
        code += function((folder/'dp_main.c').read_text(), 'void dp_rx_bar_stats_cb(')
        code += function(stats,'static void\ndp_peer_ctrl_frames_stats_get(')
    fn = function(stats, 'dp_print_pdev_rx_stats(struct dp_pdev *pdev)')
    code += 'static void query(struct dp_pdev *pdev)'+fn[fn.index('{'):fn.index('DP_PRINT_STATS')]
    start = fn.rindex('\n', 0, fn.index('dp_pdev_iterate_peer_lock_safe('))
    return code+fn[start:fn.index('DP_PRINT_STATS("RX Buffer Pool Stats:')]+'}\n'

if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp)/'bar'
        subprocess.run(['cc','-std=gnu11','-Werror','-x','c','-','-o',exe],
                       text=True, input=stub+extract(Path(sys.argv[1]))+main, check=True)
        sys.exit(subprocess.run([exe]).returncode)
