"""Replay initial and retried LL requests with lost ACK or status."""
import argparse,subprocess,tempfile,re
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--red',action='store_true')
a=p.parse_args()
s=(a.tree/'drivers612/conn/data/src/datarmnet/core/rmnet_ll_qmap.c').read_text()
def extract(name):
 found,=re.finditer(r'^(?:static )?(?:void|int) '+name+r'\([^;{}]+\)\s*\{',s,re.M)
 return s[found.start():s.index('\n}',found.end())+2]+'\n'
code=r'''
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <errno.h>
#include <assert.h>
typedef unsigned char u8;
typedef unsigned int u32,__be32;
struct timer_list {int expiry;};
struct net_device { int unused; } dev;
struct tcmsg {int tcm__pad1,tcm__pad2,tcm_info,tcm_handle,tcm_parent;};
struct req {struct tcmsg tc;u8 bearer;} r={{1,1,2},2};
struct qos_info {int mux_id;} Q;
struct rmnet_ch_switch {
 int state,status_code,current_ch,switch_to_ch,switch_txid,retry_left,flags,nl_pid,nl_seq;
 bool timer_quit;
 struct timer_list guard_timer;
};
struct rmnet_bearer_map {struct qos_info *qos;u8 bearer_id;struct rmnet_ch_switch ch_switch;} B;
enum {CH_SWITCH_NONE,CH_SWITCH_FAILED_RETRY,CH_SWITCH_ACKED,CH_SWITCH_STARTED,SWITCH_STATUS_TIMEOUT,
 SWITCH_STATUS_NO_EFFECT,SWITCH_STATUS_FAIL_TEMP,SWITCH_STATUS_NONE,SWITCH_STATUS_LL,LL_MASK_AUTO_RETRY=2,
 QMAP_LL_MAX_BEARER=5,RMNET_CH_CTL=255,RMNET_CH_MAX=2,HZ=100};
int locked,jiffies,attempts,fail,acks;
#define rmnet_get_qos_pt(d) (&Q)
#define qmi_rmnet_get_bearer_map(q,id) ((id)==B.bearer_id?&B:NULL)
#define spin_lock_bh(l) do{assert(!locked);locked=1;}while(0)
#define spin_unlock_bh(l) do{assert(locked);locked=0;}while(0)
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
#define ll_send_nl_ack(b) acks++
#define mod_timer(t,e) do{assert(locked);(t)->expiry=(e);}while(0)
#define timer_pending(t) ((t)->expiry!=0)
#define del_timer(t) (t)->expiry=0
#define ll_qmap_send_switch(m,c,n,b,x) (*(x)=++attempts,fail)
#define C B.ch_switch
'''
for key in ('LL_TIMEOUT','LL_RETRY_TIME','LL_MAX_RETRY'):
 line,=re.findall(r'^#define '+key+r' .*$',s,re.M)
 code+=line+'\n'
if 'll_switch_started(' in s:code+=extract('ll_switch_started')
for name in ['ll_switch_complete','rmnet_ll_switch','rmnet_ll_guard_fn']:code+=extract(name)
code+=r'''
static void complete(int status){
 spin_lock_bh(0);ll_switch_complete(&B,status);spin_unlock_bh(0);
}
static void fire(void){
 assert(C.guard_timer.expiry>jiffies);jiffies=C.guard_timer.expiry;
 C.guard_timer.expiry=0;rmnet_ll_guard_fn(&C.guard_timer);
}
static int start(void){return rmnet_ll_switch(&dev,&r.tc,sizeof r);}
static void reset(void){
 B=(struct rmnet_bearer_map){.qos=&Q,.bearer_id=2};
 attempts=fail=acks=jiffies=0;
 assert(start()==0&&C.guard_timer.expiry==LL_TIMEOUT&&C.state==CH_SWITCH_STARTED);
}
int main(void){
 for(int i=1;i<=LL_MAX_RETRY;i++)for(int ack=0;ack<=1;ack++){
  reset();
  for(int j=1;j<=i;j++){
   complete(SWITCH_STATUS_FAIL_TEMP);
   assert(C.guard_timer.expiry==jiffies+LL_RETRY_TIME&&C.state==CH_SWITCH_FAILED_RETRY);
   fire();assert(C.state==CH_SWITCH_STARTED&&C.switch_txid==j+1);
  }
  if(ack)C.state=CH_SWITCH_ACKED;
  assert(start()==-EBUSY);
  if(!C.guard_timer.expiry){
   printf("UNGUARDED retry=%d ack=%d\n",i,ack);continue;
  }
  assert(C.guard_timer.expiry==jiffies+LL_TIMEOUT);
  fire();assert(!C.state&&C.status_code==SWITCH_STATUS_TIMEOUT&&acks==1);
  assert(!start()&&C.state==CH_SWITCH_STARTED);
 }
 reset();fire();assert(acks==1&&!C.state);
 reset();complete(SWITCH_STATUS_FAIL_TEMP);fail=-ECOMM;fire();assert(acks==1&&!C.state&&!C.guard_timer.expiry);
 reset();complete(SWITCH_STATUS_FAIL_TEMP);C.current_ch=1;fire();assert(acks==1&&!C.state&&attempts==1);
 reset();complete(SWITCH_STATUS_FAIL_TEMP);fire();complete(SWITCH_STATUS_LL);assert(acks==1&&!C.state&&!C.guard_timer.expiry);
 reset();complete(SWITCH_STATUS_FAIL_TEMP);C.timer_quit=true;fire();assert(attempts==1&&!acks&&!C.guard_timer.expiry);
 reset();for(int i=0;i<LL_MAX_RETRY;i++){complete(SWITCH_STATUS_FAIL_TEMP);fire();}
 complete(SWITCH_STATUS_FAIL_TEMP);assert(acks==1&&!C.state&&!C.guard_timer.expiry);
 reset();C.guard_timer.expiry=0;
 complete(SWITCH_STATUS_LL);assert(!start());
 rmnet_ll_guard_fn(&C.guard_timer);
 if(C.state!=CH_SWITCH_STARTED||acks!=1) puts("STALE_LL");
 else {fire();assert(!C.state&&acks==2);}
 puts("CONTROLS_OK");
}
'''
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'ll'
 subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
 lines=subprocess.check_output([exe],text=True).splitlines()
 print(*lines,sep='\n')
 expected=[f'UNGUARDED retry={i} ack={j}' for i in range(1,4) for j in range(2)] if a.red else []
 if a.red:expected.append("STALE_LL")
 if lines!=expected+['CONTROLS_OK']:raise SystemExit('unexpected LL state')
