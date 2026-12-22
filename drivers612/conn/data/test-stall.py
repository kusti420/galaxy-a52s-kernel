"""python3 -B test-stall.py TREE [--legacy CORE54] [--base REV] runs the real DFC functions on two muxes.

Prints what a lost TX-on, a wildcard grant while TX is off and one stopped mux do to the queues,
checks the rmnet_dfc evidence lines, and with --base replays random events against REV to prove
that the evidence changes no queue, grant or timer state."""
from pathlib import Path
import argparse, re, subprocess, tempfile
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--legacy',type=Path,help='datarmnet/core of the 5.4 kernel')
p.add_argument('--base',help='git revision whose behaviour must be identical')
a=p.parse_args()
REL='drivers612/conn/data/src/datarmnet/core/'
NAMES=[('qmi_rmnet.c',['qmi_rmnet_log_bearer','qmi_rmnet_note_flow','qmi_rmnet_log_stopped']),('dfc_qmi.c',['dfc_bearer_flow_ctl']),
 ('qmi_rmnet.c',['qmi_rmnet_watchdog_fn','qmi_rmnet_watchdog_add','qmi_rmnet_watchdog_remove','__qmi_rmnet_bearer_put','qmi_rmnet_enable_all_flows','qmi_rmnet_all_flows_enabled']),
 ('dfc_qmi.c',['dfc_all_bearer_flow_ctl','dfc_adjust_grant','dfc_update_fc_map','dfc_update_tx_link_status']),('rmnet_config.c',['rmnet_all_flows_enabled'])]
NEW={'qmi_rmnet_log_bearer','qmi_rmnet_note_flow','qmi_rmnet_log_stopped'}
HEAD=r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned u32; typedef unsigned short u16; typedef unsigned char u8; typedef long long time64_t;
struct timer_list {bool pending;};
struct list_head {struct rmnet_bearer_map *b;};
struct net_device {struct qos_info *qos; int on[4];};
struct qos_info {u8 mux_id; int qos_lock; struct {struct rmnet_bearer_map *bearer; int is_ll_ch;} mq[2]; struct net_device *vnd_dev; struct list_head bearer_head; struct rmnet_bearer_map *removed_bearer;};
struct rmnet_bearer_map {int list; u8 bearer_id; int flow_ref; u32 grant_size,grant_thresh; u16 seq; u8 ack_req; u32 last_grant; u16 last_seq; u32 bytes_in_flight,last_adjusted_grant; bool tcp_bidir,rat_switch,tx_off; u32 ack_txid,mq_idx,ack_mq_idx; struct qos_info *qos; struct timer_list watchdog; bool watchdog_started,watchdog_quit; u32 watchdog_expire_cnt; struct {int current_ch,auto_switched;} ch_switch;
 time64_t stop_time; bool stop_logged; u32 tx_off_cnt,tx_on_cnt,held_cnt,held_all_cnt;};
struct rmnet_flow_map {struct rmnet_bearer_map *bearer;};
struct dfc_flow_status_info_type_v01 {u32 mux_id,bearer_id,num_bytes,rx_bytes_valid,rx_bytes,seq_num,ll_status;};
struct dfc_bearer_info_type_v01 {int bearer_id;} info;
struct rmnet_endpoint {struct net_device *egress_dev;};
struct rmnet_port {struct rmnet_endpoint muxed_ep[2];} port;
enum {INVALID_MQ=0xff,RMNET_CH_LL=1,MAX_MQ_NUM=2,ACK_MQ_OFFSET=2,dfc_qmap=1,DFC_ACK_TYPE_DISABLE=1,STOP_REPORT_SEC=10};
static struct net_device dev[2]; static struct qos_info Q[2]; static struct rmnet_bearer_map B[2];
static time64_t boot=100; static char lines[4096]; static int nlines, quiet;
static void log_line(const char *f,...){va_list v;char s[512];va_start(v,f);vsnprintf(s,sizeof s,f,v);va_end(v);nlines++;if(!quiet)strcat(lines,s);}
#define pr_info_ratelimited log_line
#define ktime_get_boottime_seconds() boot
#define net_log(...)
#define container_of(t,type,field) ((type*)((char*)(t)-offsetof(type,field)))
#define list_for_each_entry(it,h,n) for(it=(h)->b;it;it=NULL)
#define list_del(x)
#define hash_for_each_rcu(t,bkt,ep,n) for(bkt=0;bkt<2&&((ep=&(t)[bkt]),1);bkt++)
#define rcu_read_lock()
#define rcu_read_unlock()
#define rmnet_get_qos_pt(d) ((d)->qos)
#define __qmi_rmnet_unbind_mq(...) ((void)0)
#define qmi_rmnet_get_bearer_map(q,id) ((q)->bearer_head.b)
#define qmi_rmnet_get_bearer_noref(q,id) ((q)->bearer_head.b)
#define qmi_rmnet_flow_control(d,i,x) do{if((i)<4)(d)->on[i]=!!(x);}while(0)
#define qmi_rmnet_grant_per(g) ((g)/5)
#define DFC_IS_TCP_BIDIR(x) ((x)&1)
#define DFC_IS_RAT_SWITCH(x) ((x)&2)
#define spin_lock_bh(l) ((void)(l))
#define spin_unlock_bh(l) ((void)(l))
#define trace_dfc_watchdog(...)
#define trace_dfc_adjust_grant(...)
#define jiffies 0
#define WATCHDOG_EXPIRE_JF 0
#define mod_timer(t,x) (t)->pending=true
#define del_timer(t) (t)->pending=false
#define timer_pending(t) (t)->pending
#define unlikely(x) (x)
#define dfc_send_ack(...) ((void)0)
#define dfc_qmap_send_ack(...) ((void)0)
'''
MAIN=r'''
static void setup(void){memset(dev,0,sizeof dev);memset(Q,0,sizeof Q);memset(B,0,sizeof B);lines[0]=0;nlines=0;boot=100;
 for(int i=0;i<2;i++){dev[i].qos=&Q[i];dev[i].on[0]=dev[i].on[2]=1;Q[i].mux_id=i+1;Q[i].vnd_dev=&dev[i];Q[i].bearer_head.b=&B[i];Q[i].mq[0].bearer=&B[i];
  B[i].qos=&Q[i];B[i].bearer_id=5;B[i].flow_ref=1;B[i].mq_idx=0;B[i].ack_mq_idx=2;B[i].grant_size=100;B[i].grant_thresh=20;port.muxed_ep[i].egress_dev=&dev[i];}}
static void tx(int m,int s){dfc_update_tx_link_status(&dev[m],&Q[m],s,&info);}
static void grant(int m,u32 n,int anc,bool q){struct dfc_flow_status_info_type_v01 s={.num_bytes=n,.rx_bytes_valid=q,.seq_num=7};dfc_update_fc_map(&dev[m],&Q[m],0,anc,&s,q);}
static void wild(int m,u32 n,int anc){struct dfc_flow_status_info_type_v01 s={.num_bytes=n,.seq_num=8};dfc_all_bearer_flow_ctl(&dev[m],&Q[m],0,anc,&s);}
static void fire(int m){if(B[m].watchdog.pending){B[m].watchdog.pending=false;qmi_rmnet_watchdog_fn(&B[m].watchdog);}}
static void use(int m,u32 n){B[m].bytes_in_flight+=n;if(!B[m].grant_size)return;B[m].grant_size=n>=B[m].grant_size?0:B[m].grant_size-n;if(!B[m].grant_size)dfc_bearer_flow_ctl(&dev[m],&B[m],&Q[m]);}
static void tick(void){
#ifdef EVIDENCE
 qmi_rmnet_log_stopped(&port);
#endif
}
int main(int c,char **v){
 if(c>1){quiet=1;srand(atoi(v[1]));setup();unsigned h=0;for(int i=0;i<200000;i++){int m=rand()%2,r=rand()%9,n=rand()%4?rand()%200:0,anc=rand()%4;
   switch(r){case 0:tx(m,0);break;case 1:tx(m,1);break;case 2:grant(m,n,anc&1?anc:0,false);break;case 3:grant(m,n,0,true);break;case 4:wild(m,n,anc);break;case 5:fire(m);break;case 6:use(m,rand()%150);break;case 7:qmi_rmnet_enable_all_flows(&dev[m]);break;case 8:boot+=rand()%8;tick();}
   for(int k=0;k<2;k++)h=h*31+B[k].grant_size+3*B[k].grant_thresh+dev[k].on[0]*5+dev[k].on[2]*7+B[k].tx_off*11+B[k].rat_switch*13+B[k].watchdog.pending*17+B[k].watchdog_expire_cnt*19+B[k].bytes_in_flight*23+rmnet_all_flows_enabled(&port)*29;}
  printf("%08x\n",h);return 0;}
 setup();tx(0,0);fire(0);grant(0,500,0,false);qmi_rmnet_enable_all_flows(&dev[0]);printf("lost_tx_on_stays_stopped=%d\n",!dev[0].on[0]);
 boot+=11;tick();boot+=5;tick();printf("lost_tx_on_line=%s",*lines?lines:"none\n");lines[0]=0;tx(0,1);printf("resume_queue=%d line=%s",dev[0].on[0],*lines?lines:"none\n");
 setup();B[0].bytes_in_flight=100;grant(0,100,0,true);tx(0,0);fire(0);printf("zero_grant_watchdog_revives_while_off=%d\n",dev[0].on[0]);
 setup();tx(0,0);wild(0,500,0);printf("wildcard_revives_while_off=%d\n",dev[0].on[0]);boot+=11;tick();printf("wildcard_line=%s",*lines?lines:"none\n");
 setup();tx(0,0);printf("one_stopped_mux_blocks_powersave=%d other_mux_runs=%d\n",!rmnet_all_flows_enabled(&port),dev[1].on[0]);boot+=11;tick();printf("two_mux_lines=%d %s",nlines,*lines?lines:"none\n");
 setup();struct rmnet_flow_map f={&B[1]};__qmi_rmnet_bearer_put(&dev[1],&Q[1],&f,true);printf("healthy_removed_line=%s",*lines?lines:"none\n");
}
'''
def program(read,legacy=False):
    code=HEAD
    for k in ['DEFAULT_GRANT','DEFAULT_CALL_GRANT']:
        value,=re.findall(r'^#define\s+'+k+r'\s+([0-9]+)\s*$',read('qmi_rmnet_i.h'),re.M); code+=f'#define {k} {value}\n'
    found=set()
    for f,names in NAMES:
        text=read(f)
        for n in names:
            # The 5.4 body inlines the queue unbinding. Only its log line is under test.
            if legacy and n=='__qmi_rmnet_bearer_put': code+='#define __qmi_rmnet_bearer_put(...) ((void)0)\n'; continue
            m=re.findall(r'^(?:static )?(?:void|int|u32|bool) '+n+r'\([^;{]+\)\s*\{.*?^\}',text,re.M|re.S)
            if n in NEW and not m: continue
            assert len(m)==1,n
            found.add(n); code+=m[0]+'\n'
    assert not found&NEW or NEW<=found
    if NEW<=found: code='#define EVIDENCE\n'+code
    d=Path(tempfile.mkdtemp(prefix='stall-')); (d/'t.c').write_text(code+MAIN)
    subprocess.run(['cc','-std=gnu11','-O1','-fsanitize=address,undefined','-fno-sanitize-recover=all','-w','-Werror=implicit-function-declaration','-o',d/'t',d/'t.c'],check=True)
    return d/'t'
run=lambda x,*v:subprocess.run([x,*map(str,v)],check=True,capture_output=True,text=True).stdout
def show(name,x):
    o=run(x); print(f'== {name}\n{o}',end=''); return dict(l.split('=',1) for l in o.splitlines())
exe=program(lambda f:(a.tree/REL/f).read_text()); o=show('tree',exe)
if a.legacy:
    l=show('5.4',program(lambda f:(a.legacy/f).read_text(),True))
    assert l['lost_tx_on_stays_stopped']=='1' and l['one_stopped_mux_blocks_powersave']==o['one_stopped_mux_blocks_powersave'],'5.4 differs'
if a.base:
    b=program(lambda f:subprocess.run(['git','-C',a.tree,'show',f'{a.base}:{REL}{f}'],check=True,capture_output=True,text=True).stdout)
    for s in range(1,21): assert run(exe,s)==run(b,s),f'behaviour differs from {a.base}, seed {s}'
    print(f'behaviour identical to {a.base}: 20 seeds, 200000 events each')
bad=[]
def want(k,pat):
    if not re.fullmatch(pat,o[k]): bad.append(f'{k}: {o[k]}')
want('lost_tx_on_stays_stopped','1')
want('lost_tx_on_line',r'rmnet_dfc: stopped mux=1 bearer=5 t=111 stopped=11 grant=0 tx_off=1 rat=0 off=1 on=0 held=1 held_all=0 wd=0')
want('resume_queue',r'1 line=rmnet_dfc: resumed mux=1 bearer=5 t=116 stopped=16 .*off=1 on=1 held=1 .*')
want('wildcard_line',r'rmnet_dfc: stopped mux=1 .*tx_off=1 .*held=0 held_all=1 wd=0')
want('two_mux_lines',r'1 rmnet_dfc: stopped mux=1 .*')
want('healthy_removed_line',r'rmnet_dfc: removed mux=2 bearer=5 t=100 stopped=-1 grant=100 tx_off=0 .*')
for x in bad: print('FAIL',x)
raise SystemExit(bool(bad))
