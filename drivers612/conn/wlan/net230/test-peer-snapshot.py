"""Replay the actual pdev iterator and BAR publication against changing peer lists."""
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
#define DP_PDEV_MAX_VDEVS 17
#define QDF_STATUS_SUCCESS 0
enum dp_mod_id { DP_MOD_ID_GENERIC_STATS=5 };
struct dp_soc { int id; } soc;
struct dp_peer { int id,refs; struct dp_peer *next; };
struct dp_vdev { int peer_list_lock,num_peers; struct dp_peer *peer_list; };
struct dp_pdev {
    struct dp_soc *soc;
    int vdev_list_lock,n;
    struct dp_vdev v[18];
    struct { struct { unsigned bar_recv_cnt; } rx; } stats;
} device;
typedef void dp_peer_iter_func(struct dp_soc *,struct dp_peer *,void *);
static struct dp_peer nodes[32];
static int locks,live,allocs,fail_at,reject,gets,puts_done,change,detach;
static unsigned seen;
static char output[128];
#define DP_PRINT_STATS(...) snprintf(output,sizeof(output),__VA_ARGS__)
#define WRITE_ONCE(x,v) ((x)=(v))
#define DP_PDEV_ITERATE_VDEV_LIST(p,vdev) \
    for(vdev=(p)->v;vdev<(p)->v+(p)->n;vdev++)
#define TAILQ_FOREACH_SAFE(p,head,field,tmp) \
    for(p=*(head);p && ((tmp=p->next),1);p=tmp)
static void qdf_spin_lock_bh(int *lock) {
    assert(!*lock && locks<2);
    if(lock==&device.v[0].peer_list_lock && change) {
        struct dp_vdev *v=&device.v[0];
        v->num_peers+=change;
        nodes[0].next=change==1? &nodes[1]:NULL;
    }
    *lock=1; locks++;
}
static void qdf_spin_unlock_bh(int *lock) {
    assert(*lock && locks>0);
    *lock=0; locks--;
}
static void *qdf_mem_malloc(size_t n) {
    assert(locks>0);
    if(!n || ++allocs==fail_at) return NULL;
    live++;
    return calloc(1,n);
}
#define qdf_mem_malloc_atomic qdf_mem_malloc
static void qdf_mem_free(void *p) {
    assert(!locks && p && live>0);
    live--; free(p);
}
static int dp_peer_get_ref(struct dp_soc *s,struct dp_peer *p,enum dp_mod_id m) {
    assert(s==&soc && locks==2 && !p->refs && m==DP_MOD_ID_GENERIC_STATS);
    if(p->id==reject) return 1;
    gets++; p->refs++; return 0;
}
static void dp_peer_unref_delete(struct dp_peer *p,enum dp_mod_id m) {
    assert(!locks && p->refs==1 && m==DP_MOD_ID_GENERIC_STATS);
    puts_done++; p->refs--;
}
struct dp_bar_result { unsigned count; bool partial; };
static void dp_peer_ctrl_frames_stats_get(struct dp_soc *s,struct dp_peer *p,void *arg) {
    assert(s==&soc && !locks && p->refs==1 && !(seen&(1u<<p->id)));
    seen|=1u<<p->id;
    ((struct dp_bar_result *)arg)->count++;
    if(detach) {
        device.n=0;
        memset(device.v,0,sizeof(device.v));
    }
}
'''

main = r'''
static int errors;
static void check(const char *sizes, unsigned want, bool partial, const char *label) {
    device=(struct dp_pdev){.soc=&soc,.n=strlen(sizes)};
    device.stats.rx.bar_recv_cnt=41;
    seen=allocs=gets=puts_done=0;
    memset(nodes,0,sizeof(nodes));
    int id=0;
    for(int i=0;i<device.n;i++) {
        struct dp_vdev *v=&device.v[i];
        v->num_peers=sizes[i]-'0';
        if(v->num_peers) v->peer_list=&nodes[id];
        for(int j=0;j<v->num_peers;j++,id++) {
            nodes[id].id=id;
            if(j+1<v->num_peers) nodes[id].next=&nodes[id+1];
        }
    }
    if(change==1) nodes[1].id=1;
    query(&device);
    assert(!live && !locks && gets==puts_done);
    for(int i=0;i<32;i++) assert(!nodes[i].refs);
    unsigned count=__builtin_popcount(want);
    char expected[128];
    snprintf(expected,sizeof(expected),"BAR Received Count: = %u%s",count,partial?" (partial)":"");
    bool ok=seen==want && !strcmp(output,expected) &&
        device.stats.rx.bar_recv_cnt==(partial?41:count);
    printf("%s %s peers=%x refs=%d/%d [%s]\n",ok?"PASS":"FAIL",label,seen,gets,puts_done,output);
    errors+=!ok;
    change=detach=fail_at=0; reject=-1;
}
int main(void) {
    reject=-1;
    check("",0,0,"no-vdev");
    check("2",3,0,"one");
    check("11",3,0,"two");
    check("132",63,0,"mixed");
    check("0102",7,0,"empty-gaps");
    check("11111111111111111",131071,0,"maximum");
    reject=1; check("31",13,1,"ref-failure");
    fail_at=2; check("111",5,1,"allocation-gap");
    fail_at=1; check("11",2,1,"first-oom");
    change=1; check("1",3,0,"join-before-lock");
    change=-1; check("2",1,0,"leave-before-lock");
    detach=1; check("22",15,0,"detach-during-callback");
    return !!errors;
}
'''

def extract(folder):
    hdr = (folder/'dp_peer.h').read_text()
    stats = (folder/'dp_stats.c').read_text()
    start = hdr.index('\ndp_pdev_iterate_peer_lock_safe(')
    code = hdr[hdr.rindex('static inline ', 0, start):hdr.index('\n}', start)+2]
    first = stats.index('dp_pdev_iterate_peer_lock_safe(')
    body = stats[stats.rindex('\n',0,first):stats.index('DP_PRINT_STATS("RX Buffer Pool Stats:', first)]
    return code+'\nstatic void query(struct dp_pdev *pdev) { struct dp_bar_result bar={0};'+body+'}\n'

if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp)/'peer'
        subprocess.run(['cc','-std=gnu11','-Werror','-x','c','-','-o',exe],
                       text=True, input=stub+extract(Path(sys.argv[1]))+main, check=True)
        sys.exit(subprocess.run([exe]).returncode)
