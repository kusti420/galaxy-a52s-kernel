#!/usr/bin/env python3
"""Run the actual SoundWire master connect/disconnect and PM release blocks on host."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    Path(__file__).parent / "audio-kernel/soc/swr-mstr-ctrl.c")
text = source.read_text()


def body(name):
    start = re.search(r"^static [^\n]*\b" + name + r"\(", text, re.M).start()
    return text[start:text.index("\n}", start) + 2]


driver = "\n".join(body("swrm_" + name) for name in (
    "is_port_en", "get_master_port", "get_port_req", "update_bus_clk",
    "cleanup_disabled_port_reqs", "connect_port", "disconnect_port"))
ssr, normal = [m.group() for m in re.finditer(
    r"^(\t+)if \(!swrm_is_port_en\(master\).*?^\1\}",
    body("swrm_slvdev_datapath_control"), re.M | re.S)]
driver += """
static void release_vote(struct swr_master *master, bool restart)
{
    struct swr_mstr_ctrl *swrm = &ctrl;
    bool enable = false;
    if (restart) {
""" + ssr + """
    } else {
""" + normal + """
    }
}
"""

stub = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char u8;
typedef unsigned int u32;
#define SWR_MAX_DEV_PORT_NUM 14
#define SWR_MAX_CH_PER_PORT 8
#define ENABLE_PENDING 0
#define DISABLE_PENDING 1
#define set_bit(n,p) (*(p) |= 1UL<<(n))
#define dev_dbg(...)
#define dev_err(...)
#define dev_err_ratelimited(...)
#define pr_err(...)
#define pr_err_ratelimited(...)
#define mutex_lock(...)
#define mutex_unlock(...)
#define swrm_get_clk_div_rate(m,a) (a)
#define swrm_is_fractional_sample_rate(r) ((r)==44100)
#define swrm_adjust_sample_rate(r) 48000
struct list_head {struct list_head *next, *prev;};
static void list_add(struct list_head *p, struct list_head *h) {
    p->prev=h; p->next=h->next; h->next->prev=p; h->next=p;
}
static void list_del(struct list_head *p) {
    p->prev->next=p->next; p->next->prev=p->prev;
}
struct swr_port_info {
    struct list_head list;
    u8 slave_port_id, master_port_id, dev_num, ch_en, req_ch, num_ch;
    u32 ch_rate, req_ch_rate;
};
#define node(p) ((struct swr_port_info *)(p))
#define list_for_each_entry(p,h,l) for(p=node((h)->next); p!=node(h); p=node(p->l.next))
#define list_for_each_entry_safe(p,q,h,l) for(p=node((h)->next); p!=node(h) && ((q=node(p->l.next)),1); p=q)
struct swrm_mports {
    struct list_head port_req_list;
    u8 ch_en, req_ch, port_en;
    u32 ch_rate;
};
struct swr_mstr_ctrl {
    bool dev_up, port_pm_held, dynamic_port_map_supported, clk_stop_mode0_supp;
    int num_ports, bus_clk, mclk_freq;
    unsigned long port_req_pending;
    struct {u8 port_type, ch_mask;} port_mapping[3][8];
    struct swrm_mports mport_cfg[SWR_MSTR_PORT_LEN];
} ctrl;
struct swr_master {u8 num_port; u32 port_en_mask;} master;
struct swr_params {
    u8 port_type[14], port_id[14], ch_en[14], num_ch[14], dev_num, num_port, tid;
    u32 ch_rate[14];
} p;
static int pm, gets, responses, result, fail, live, failures, checks;
#define swr_get_ctrl_data(m) (&ctrl)
#define swr_port_response(m,t) responses++
#define pm_runtime_get_sync(d) (pm++, gets++, result)
#define pm_runtime_put_noidle(d) pm--
#define pm_runtime_put_autosuspend(d) pm--
#define pm_runtime_mark_last_busy(d)
#define pm_runtime_set_autosuspend_delay(d,x) ((void)0)
#define kzalloc(n,f) (--fail==0 ? NULL : (live++, calloc(1,n)))
#define kfree(p) (live--, free(p))
"""

tests = r"""
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d %s pm=%d live=%d ports=%d\n",__LINE__,#x,pm,live,master.num_port); } } while(0)
static void reset(int n, bool dynamic) {
    for(int i=0;i<ctrl.num_ports;i++) {
        struct list_head *h=&ctrl.mport_cfg[i].port_req_list;
        while(h->next!=h) {
            struct list_head *q=h->next;
            list_del(q);
            kfree(q);
        }
    }
    CHECK(live==0);
    ctrl=(struct swr_mstr_ctrl){.dev_up=true,.num_ports=2,.bus_clk=900,
        .dynamic_port_map_supported=dynamic,.clk_stop_mode0_supp=true};
    for(int i=0;i<SWR_MSTR_PORT_LEN;i++) {
        struct list_head *h=&ctrl.mport_cfg[i].port_req_list;
        h->next=h->prev=h;
    }
    ctrl.port_mapping[1][0].port_type=1;
    ctrl.port_mapping[1][0].ch_mask=4;
    ctrl.port_mapping[2][0].port_type=2;
    ctrl.port_mapping[2][0].ch_mask=8;
    master=(struct swr_master){0};
    p=(struct swr_params){.num_port=n,.dev_num=1};
    for(int i=0;i<14;i++) {
        p.port_type[i]=1+i%2; p.port_id[i]=i;
        p.num_ch[i]=1; p.ch_en[i]=1; p.ch_rate[i]=48000;
    }
    pm=gets=fail=responses=result=0;
}
static void unchanged(int err) {
    struct swr_master m=master;
    struct swr_mstr_ctrl c=ctrl;
    int count=live, vote=pm, ack=responses;
    CHECK(swrm_connect_port(&master,&p)==err);
    CHECK(responses==ack+1);
    CHECK(pm==vote);
    CHECK(live==count);
    CHECK(!memcmp(&master,&m,sizeof m));
    CHECK(!memcmp(&ctrl,&c,sizeof c));
}
static void finish(bool restart) {
    swrm_cleanup_disabled_port_reqs(&master);
    CHECK(swrm_disconnect_port(&master,&p)==0);
    CHECK(!master.num_port && pm==1);
    swrm_cleanup_disabled_port_reqs(&master);
    release_vote(&master,restart);
    CHECK(live==0);
    CHECK(pm==0);
}
int main(void) {
    for(int dyn=0;dyn<2;dyn++) {
        reset(0,dyn);
        unchanged(0);
        CHECK(!gets);
        ctrl.dev_up=false;
        unchanged(-EINVAL);
        reset(15,dyn);
        /* A bad second mapping keeps unguarded baselines inside their arrays. */
        p.port_type[1]=99;
        unchanged(-EINVAL);
        CHECK(!gets && !fail);
        reset(1,dyn);
        CHECK(!swrm_connect_port(&master,&p));
        p.num_port=0;
        ctrl.port_req_pending=0;
        unchanged(0);
        p.num_port=1;
        finish(dyn);
        for(int i=1;i<=14;i++) {
            reset(14,dyn);
            fail=i;
            unchanged(-ENOMEM);
            CHECK(!swrm_connect_port(&master,&p));
            CHECK(live==14 && pm==1 && master.num_port==14);
            finish(i%2);
            reset(14,dyn);
            p.port_type[i-1]=99;
            unchanged(-EINVAL);
        }
        reset(3,dyn);
        result=-EIO;
        unchanged(-EIO);
        reset(1,dyn);
        result=1;
        CHECK(!swrm_connect_port(&master,&p));
        struct swr_port_info *r=swrm_get_port_req(&ctrl.mport_cfg[0],0,1);
        CHECK(r && r->req_ch!=r->ch_en);
        struct swr_port_info before=*r;
        master.port_en_mask|=4;
        ctrl.port_req_pending|=2;
        p.num_port=3; p.ch_en[0]=2;
        fail=2;
        unchanged(-ENOMEM);
        CHECK(!memcmp(&before,r,sizeof before));
        CHECK(gets==1);
        reset(2,dyn);
        p.port_type[1]=1; p.port_id[1]=0;
        p.ch_en[1]=2; p.ch_rate[1]=96000; p.num_ch[1]=2;
        CHECK(!swrm_connect_port(&master,&p));
        r=swrm_get_port_req(&ctrl.mport_cfg[0],0,1);
        CHECK(live==1 && master.num_port==2 && r->req_ch==3);
        CHECK(r->ch_rate==48000 && r->num_ch==1);
        CHECK(ctrl.mport_cfg[0].ch_rate==(dyn ? 144000 : 96000));
        CHECK(ctrl.bus_clk==(dyn ? 144000 : 900));
        finish(dyn);
        reset(1,dyn);
        CHECK(!swrm_connect_port(&master,&p));
        swrm_cleanup_disabled_port_reqs(&master);
        CHECK(!swrm_disconnect_port(&master,&p));
        CHECK(pm==1 && !master.num_port);
        p.num_port=0;
        unchanged(0);
        p.num_port=1;
        p.port_type[0]=99;
        unchanged(-EINVAL);
        p.port_type[0]=1;
        CHECK(!swrm_connect_port(&master,&p));
        CHECK(pm==1 && gets==1);
        finish(dyn);
    }
    reset(0,false);
    printf("%d checks, %d failures\n",checks,failures);
    return failures!=0;
}
"""
length = 13 if "req_ch_rate" in body("swrm_connect_port") else 8
with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "check"
    subprocess.run(["cc", "-Werror", "-std=gnu11", "-x", "c", "-",
                    f"-DSWR_MSTR_PORT_LEN={length}", "-o", exe],
                   input=stub + driver + tests, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
