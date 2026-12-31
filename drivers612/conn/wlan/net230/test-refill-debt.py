#!/usr/bin/env python3
"""RX buffers which could not be allocated are made up by the next polls; before, the refill ring stayed smaller for good.
Real code: __dp_rx_buffers_replenish and both free list functions. Ring, allocator and lock are stand-ins.
Not covered: a ring which is completely empty gets no poll (needs an owner outside the interrupt).
Usage: test-refill-debt.py SRC"""
import re, subprocess, sys, tempfile
from pathlib import Path
D = Path(sys.argv[1]) / "qca-wifi-host-cmn/dp/wifi3.0"


def fn(path, start):
    s = (D / path).read_text(errors="replace")
    i = s.index(start)
    return s[i:s.index("\n}\n", i) + 3]


CODE = {"get": fn("dp_rx_desc.c", "uint16_t dp_rx_get_free_desc_list("),
        "put": fn("dp_rx_desc.c", "void dp_rx_add_desc_list_to_free_list("),
        "fill": fn("dp_rx.c", "QDF_STATUS __dp_rx_buffers_replenish(")}
DEBT = "refill_debt" in (D / "dp_types.h").read_text()
HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#define qdf_unlikely(x) (x)
#define qdf_min(a,b) ((a)<(b)?(a):(b))
#define qdf_assert_always(x) do{if(!(x)){printf("ASSERT %s\n",#x);exit(1);}}while(0)
#define dp_rx_err(...) do{}while(0)
#define dp_err_rl(...) do{}while(0)
#define dp_rx_debug(...) do{}while(0)
#define dp_verbose_debug(...) do{}while(0)
#define QDF_TRACE(...) do{}while(0)
#define DP_STATS_INC(a,b,c) do{}while(0)
#define DP_STATS_DEC(a,b,c) do{}while(0)
#define DP_STATS_INC_PKT(a,b,c,d) do{}while(0)
typedef int QDF_STATUS; enum{QDF_STATUS_SUCCESS,QDF_STATUS_E_NOMEM=2,QDF_STATUS_E_FAULT=6,QDF_STATUS_E_FAILURE=16};
#define QDF_IS_STATUS_ERROR(s) ((s)!=0)
#define CRITICAL_BUFFER_THRESHOLD 64
#define RX_DESC_REPLENISHED 1
struct dp_rx_desc{int in_use,in_err_state,cookie;};
union dp_rx_desc_list_elem_t{union dp_rx_desc_list_elem_t*next;struct{void*pad;struct dp_rx_desc rx_desc;};};
struct dp_pdev{int lmac_id;}; struct dp_soc{void*hal_soc;}; struct dp_srng{void*hal_srng;uint32_t num_entries;uint32_t refill_debt;};
struct rx_desc_pool{int rx_mon_dest_frag_enable,owner,lock;union dp_rx_desc_list_elem_t*freelist;};
struct dp_rx_nbuf_frag_info{union{void*nbuf;}virt_addr;uint64_t paddr;};
#define SZ 4096
#define ND (SZ*3)
static int locked,allocs,budget=-1; static struct dp_pdev pd; static union dp_rx_desc_list_elem_t d[ND];
static int ring[ND],head,tail_,filled; static char inring[ND]; static int ent;
static void qdf_spin_lock_bh(int*l){qdf_assert_always(!*l);*l=1;} static void qdf_spin_unlock_bh(int*l){qdf_assert_always(*l);*l=0;}
static struct dp_pdev*dp_get_pdev_for_lmac_id(void*s,int m){return &pd;}
static void hal_srng_access_start(void*a,void*b){qdf_assert_always(!locked);locked=1;}
static void hal_srng_access_end(void*a,void*b){qdf_assert_always(locked);locked=0;}
static uint32_t hal_srng_src_num_avail(void*a,void*b,int s){return SZ-1-filled;}
static QDF_STATUS dp_pdev_frag_alloc_and_map(void*a,void*b,void*c,void*e){return 0;}
static QDF_STATUS dp_pdev_nbuf_alloc_and_map_replenish(void*a,int m,int n,void*f,void*p,void*q){allocs++;if(!budget)return QDF_STATUS_E_NOMEM;if(budget>0)budget--;return 0;}
static void*hal_srng_src_get_next(void*a,void*b){qdf_assert_always(locked);return filled>=SZ-1?0:&ent;}
#define dp_rx_desc_frag_prep(a,b) do{}while(0)
#define dp_rx_desc_prep(a,b) do{}while(0)
#define dp_rx_desc_update_dbg_info(a,b,c) do{}while(0)
#define dp_rx_refill_ring_record_entry(...) do{}while(0)
#define dp_rx_schedule_refill_thread(s) do{}while(0)
static void hal_rxdma_buff_addr_info_set(void*a,void*b,uint64_t p,int k,int o){qdf_assert_always(!inring[k]);inring[k]=1;ring[head]=k;head=(head+1)%ND;filled++;}
@CODE@
static struct dp_soc soc; static int x; static struct dp_srng R={&x,SZ,0}; static struct rx_desc_pool pool;
typedef union dp_rx_desc_list_elem_t E; static E*hl[4],*ht[4]; static int hn[4];
/* a poll takes n buffers; what it asks for is given back later, so other groups can be in flight */
static void take(int g,int n){hl[g]=ht[g]=0;if(n>filled)n=filled;hn[g]=n;while(n--){E*e=&d[ring[tail_]];tail_=(tail_+1)%ND;inring[e->rx_desc.cookie]=0;filled--;e->rx_desc.in_use=0;e->next=hl[g];if(!hl[g])ht[g]=e;hl[g]=e;}}
static void give(int g){if(hn[g])__dp_rx_buffers_replenish(&soc,0,&R,&pool,hn[g],&hl[g],&ht[g],"");hn[g]=0;}
static void poll(int n){take(0,n);give(0);}
static int freecount(void){int n=0;for(E*e=pool.freelist;e&&n<=ND;e=e->next)n++;return n;}
static void init(void){int i;memset(inring,0,sizeof inring);head=tail_=filled=0;R.refill_debt=0;budget=-1;pool.freelist=0;for(i=ND-1;i>=0;i--){d[i].rx_desc.cookie=i;d[i].rx_desc.in_use=0;d[i].next=pool.freelist;pool.freelist=&d[i];}
 E*l=0,*t=0;__dp_rx_buffers_replenish(&soc,0,&R,&pool,SZ,&l,&t,"");qdf_assert_always(filled==SZ-1);}
static int bad; static void want(const char*n,int got,int w){int ok=got==w;if(!ok)bad=1;printf("%s %s: %d, wanted %d\n",ok?"PASS":"FAIL",n,got,w);}
static void whole(const char*n){char b[99];snprintf(b,99,"%s, descriptors",n);want(b,freecount()+filled,ND);}
int main(void){int i,k,g;
 init();allocs=0;for(i=0;i<1000;i++)poll(32);want("healthy: ring",filled,SZ-1);want("healthy: allocations",allocs,32000);whole("healthy");
 for(k=1;k<=100;k*=10){init();for(i=0;i<k;i++){budget=0;poll(32);budget=-1;}for(i=0;i<200;i++)poll(32);char b[99];snprintf(b,99,"%d short failures: ring",k);want(b,filled,SZ-1);whole(b);}
 init();for(i=0;i<100;i++){budget=i%33;poll(32);}budget=-1;for(i=0;i<200;i++)poll(32);want("half filled polls: ring",filled,SZ-1);whole("half filled polls");
 init();budget=0;while(filled>10)poll(filled>42?32:filled-10);budget=-1;allocs=0;poll(1);want("10 left, first poll adds at most 64 and its own",allocs,65);for(i=0;i<200;i++)poll(1);want("10 left, memory back: ring",filled,SZ-1);whole("10 left");
 /* three groups in flight: nobody fills the place of a buffer which another group still holds */
 init();allocs=0;for(i=0;i<500;i++){for(g=1;g<4;g++)take(g,40);for(g=1;g<4;g++)give(g);}want("three groups, healthy: allocations",allocs,60000);want("three groups, healthy: ring",filled,SZ-1);whole("three groups, healthy");
 init();srand(7);for(i=0;i<20000;i++){budget=rand()%5?-1:rand()%20;for(g=1;g<4;g++)take(g,rand()%64);for(g=3;g;g--)give(g);if(i%997==0&&freecount()+filled!=ND)break;}budget=-1;for(i=0;i<200;i++)poll(32);want("random: ring",filled,SZ-1);whole("random");
 init();take(1,40);budget=0;poll(32);budget=-1;for(i=0;i<5;i++)poll(32);want("the place of buffers in flight stays free",filled,SZ-1-40);give(1);want("in flight, given back: ring",filled,SZ-1);whole("in flight");
 init();for(i=0;i<9;i++){budget=0;E*l=0,*t=0;poll(32);__dp_rx_buffers_replenish(&soc,0,&R,&pool,SZ,&l,&t,"");}want("a request for the whole ring is not owed twice",R.refill_debt,SZ-1-filled);
 init();poll(SZ-1);want("the whole ring in one poll: ring",filled,SZ-1);whole("the whole ring in one poll");
 init();take(1,30);take(0,SZ-31);give(0);want("nearly the whole ring in one poll: ring",filled,SZ-1);give(1);whole("nearly the whole ring in one poll");
 return bad;}
'''


def run(code):
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "t.c"
        c.write_text(HARNESS.replace("@CODE@", "\n".join(code[k] for k in ("get", "put", "fill"))))
        subprocess.run(["cc", "-w", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", t + "/t", str(c)], check=True)
        r = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr[-300:]


rc, out = run(CODE)
print(out, end="")
if rc or not DEBT:
    sys.exit("the refill ring stays short after failed allocations")
PLANT = (("the debt is not kept", "dp_rxdma_srng->refill_debt += num_req_buffers - count -", "dp_rxdma_srng->refill_debt = 0 -"),
         ("made up buffers stay owed", "			made_up = num_alloc_desc;\n", ""),
         ("the debt is not limited to the free entries", "num_entries_avail - count);", "~0u);"),
         ("no room check before the append", "(*desc_list) && num_entries_avail > num_req_buffers &&", "(*desc_list) &&"),
         ("the append is not limited to the free entries", "num_entries_avail - num_req_buffers);\n		num_alloc", "~0u);\n		num_alloc"),
         ("every poll appends 64", "					     dp_rxdma_srng->refill_debt);\n		num_append", "					     ~0u);\n		num_append"))
for name, a, b in PLANT:
    assert CODE["fill"].count(a) == 1, name
    rc, out = run(dict(CODE, fill=CODE["fill"].replace(a, b)))
    if not rc:
        sys.exit("NOT FOUND: " + name)
    print("found:", name)
print("ok")
