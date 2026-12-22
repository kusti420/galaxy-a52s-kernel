"""python3 -B test-all.py TREE [--red] tests extracted RMNET callbacks with serialized mocked queues and timers."""
from pathlib import Path
import tempfile, subprocess, re, argparse
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--red',action='store_true',help='require exact pre-fix failure set')
a=p.parse_args()
core=a.tree/'drivers612/conn/data/src/datarmnet/core'
def function(src,name):
    text=(core/src).read_text()
    matches=re.findall(r'^(?:static )?(?:void|int|u32) '+name+r'\([^;{]+\)\s*\{.*?^\}',text,re.M|re.S)
    if len(matches)!=1: raise ValueError(name)
    return matches[0]
code=r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stddef.h>
typedef unsigned u32,u16,u8;
struct net_device { int unused; } dev;
struct timer_list {int unused;};
struct qos_info {int mux_id;struct {struct rmnet_bearer_map *bearer;int is_ll_ch;} mq[2];struct net_device *vnd_dev;} Q={.vnd_dev=&dev};
struct rmnet_bearer_map {u32 ack_mq_idx,mq_idx,grant_size,grant_thresh,bytes_in_flight,tcp_bidir,ack_req,bearer_id,seq,rat_switch,tx_off,last_grant,last_seq,last_adjusted_grant,watchdog_started,watchdog_quit,watchdog_expire_cnt,tx_off_cnt,tx_on_cnt,held_cnt,held_all_cnt; struct timer_list watchdog; struct qos_info *qos; struct {int current_ch,auto_switched;} ch_switch;} B;
struct dfc_flow_status_info_type_v01 {u32 mux_id,bearer_id,num_bytes,rx_bytes_valid,rx_bytes,seq_num,ll_status;};
struct dfc_bearer_info_type_v01 {int bearer_id;} info;
enum {INVALID_MQ=99,RMNET_CH_LL,MAX_MQ_NUM=2,ACK_MQ_OFFSET=1,dfc_qmap=1};
int pending,on[2];
#define list_for_each_entry(it,h,n) for(it=&B;it;it=NULL)
#define container_of(t,type,field) ((type*)((char*)(t)-offsetof(type,field)))
#define qmi_rmnet_get_bearer_map(...) (&B)
#define qmi_rmnet_get_bearer_noref(...) (&B)
#define qmi_rmnet_flow_control(dev,i,x) on[i]=!!(x)
#define qmi_rmnet_grant_per(g) ((g)/5)
#define DFC_IS_TCP_BIDIR(x) ((x)&1)
#define DFC_IS_RAT_SWITCH(x) ((x)&2)
#define spin_lock_bh(...)
#define spin_unlock_bh(...)
#define trace_dfc_watchdog(...)
#define trace_dfc_adjust_grant(...)
#define mod_timer(...) pending=1
#define del_timer(...) pending=0
#define timer_pending(t) pending
#define unlikely(x) (x)
#define qmi_rmnet_note_flow(...)
#define dfc_send_ack(...) assert(0)
#define dfc_qmap_send_ack(...) assert(0)
"""
for k in ['DEFAULT_GRANT','DEFAULT_CALL_GRANT']:
    value,=re.findall(r'^#define\s+'+k+r'\s+([0-9]+)\s*$',(core/'qmi_rmnet_i.h').read_text(),re.M)
    code+=f'#define {k} {value}\n'
for src,names in [('dfc_qmi.c',['dfc_bearer_flow_ctl']),('qmi_rmnet.c',['qmi_rmnet_watchdog_fn','qmi_rmnet_watchdog_add','qmi_rmnet_watchdog_remove']),('dfc_qmi.c',['dfc_all_bearer_flow_ctl','dfc_adjust_grant','dfc_update_fc_map','dfc_update_tx_link_status'])]:
    for name in names:code+=function(src,name)+'\n'
code+=r"""
static void arm(int flight){
 B=(struct rmnet_bearer_map){.qos=&Q,.ack_mq_idx=1,.bytes_in_flight=flight,.tcp_bidir=1};
 Q.mq[0].bearer=&B;
 pending=0;on[0]=0;on[1]=1;
 struct dfc_flow_status_info_type_v01 s={.num_bytes=100,.rx_bytes_valid=1,.seq_num=65535};
 dfc_update_fc_map(&dev,&Q,0,1,&s,true);
 assert(B.watchdog_started&&pending&&B.grant_size==100-flight&&on[0]==(flight<100));
}
static void fire(void){pending=0;qmi_rmnet_watchdog_fn(&B.watchdog);assert(!B.watchdog_started);}
static void tx(int status){dfc_update_tx_link_status(&dev,&Q,status,&info);}
int main(void){
 arm(100);tx(0);assert(B.tx_off&&on[1]&&!on[0]);
 if(pending||B.watchdog_started||!B.watchdog_quit) puts("TX_OFF_NOT_CANCELLED");
 fire(); /* model timer dequeued before TX-off and waiting for qos_lock */
 if(on[0]||B.grant_size||B.watchdog_expire_cnt||B.bytes_in_flight!=100) puts("TX_OFF_REOPENED");
 tx(1);assert(!B.tx_off&&on[0]&&on[1]);
 arm(100);B.tx_off=1;fire();if(on[0]||B.grant_size||B.watchdog_expire_cnt) puts("TX_GUARD");
 arm(100);B.rat_switch=1;fire();if(on[0]||B.grant_size||B.watchdog_expire_cnt) puts("RAT_GUARD");
 arm(100);fire();assert(B.grant_size==DEFAULT_CALL_GRANT&&on[0]&&B.watchdog_expire_cnt==1);
 arm(95);fire();assert(B.grant_size==5&&B.grant_thresh==1&&on[0]);
 arm(95);tx(0);assert(!pending&&!on[0]&&!on[1]);fire();assert(!on[0]);tx(1);assert(on[0]);
 for(int rat=0;rat<2;rat++){
  arm(100);struct dfc_flow_status_info_type_v01 s={.num_bytes=0};
  dfc_update_fc_map(&dev,&Q,0,rat*2,&s,false);assert(!pending&&B.rat_switch==rat);
  fire();assert(!B.grant_size&&!on[0]);
  s.num_bytes=100;dfc_update_fc_map(&dev,&Q,0,rat*2,&s,false);
  assert(!B.rat_switch&&on[0]&&B.grant_size==100);
 }
 for(int flight=95;flight<=100;flight+=5){
  for(int tcp=0;tcp<=1;tcp++){
   for(int mode=0;mode<5;mode++){
    arm(flight);
    struct dfc_flow_status_info_type_v01 s={.num_bytes=(mode==0||mode==1)?0:200,.bearer_id=255};
    if(mode==3)tx(0);
    if(mode==4) {
     struct dfc_flow_status_info_type_v01 stop={.num_bytes=0};
     dfc_update_fc_map(&dev,&Q,0,2,&stop,false);
    }
    dfc_all_bearer_flow_ctl(&dev,&Q,0,tcp|(mode==1?2:0),&s);
    int armed=pending;
    fire(); /* model timer dequeued before the wildcard took qos_lock */
    int opened=mode==2;
    if(armed || B.watchdog_expire_cnt || on[0]!=opened ||
       B.grant_size!=(opened?200:0) || B.rat_switch!=(mode==1||mode==4) ||
       (mode<3 && (on[1]!=(opened||tcp) || B.bytes_in_flight)))
       printf("ALL_GRANT mode=%d flight=%d tcp=%d armed=%d expire=%u grant=%u data=%d\n",
              mode,flight,tcp,armed,B.watchdog_expire_cnt,B.grant_size,on[0]);
   }
  }
 }
 arm(95);
 B.ack_mq_idx=INVALID_MQ;
 Q.mq[1].bearer=&B;
 struct dfc_flow_status_info_type_v01 ll={.num_bytes=100,.ll_status=1};
 dfc_update_fc_map(&dev,&Q,0,0,&ll,false);
 if(!Q.mq[0].is_ll_ch||!Q.mq[1].is_ll_ch) puts("SHARED_AUTO_LL");
 puts("CONTROLS_OK");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe=Path(tmp)/'watch'
    subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
    got=subprocess.check_output([exe],text=True).splitlines()
    print(*got,sep='\n')
    wanted=[]
    if a.red:
        assert len(got)==22 and got[-2]=='SHARED_AUTO_LL' and all(line.startswith('ALL_GRANT') for line in got[:-2])
        wanted=got[:-1]
    if got!=wanted+['CONTROLS_OK']:raise SystemExit('unexpected watchdog behavior')
