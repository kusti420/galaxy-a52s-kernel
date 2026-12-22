"""Replay IPA control packets against the direct transmitter and queue worker."""
import argparse, subprocess, tempfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--red',action='store_true')
a=p.parse_args()
ipa=a.tree/'drivers612/conn/data/src/dataipa/drivers/platform/msm/ipa/ipa_v3'
src=(ipa/'rmnet_ctl_ipa.c').read_text()
callbacks=src[src.index('int ipa_rmnet_ctl_xmit('):src.index('\n}',src.index('static void apps_rmnet_ctl_tx_complete_notify(void *priv,\n',src.index('int ipa_rmnet_ctl_xmit(')))+2]
code=r'''
#include <stdio.h>
#include <errno.h>
#include <assert.h>
#include <string.h>
struct sk_buff { int len; } p[3]={{1},{2},{3}};
struct work_struct {int unused;};
struct ipa_tx_meta {int pkt_init_dst_ep_valid,pkt_init_dst_ep,pkt_init_ex_valid,pkt_init_dst_ep_remote,pkt_ex_init_valid;};
struct {int rmnet_ctl_enable,is_suspend_mode_enabled,ipa_hw_type;} ipa={1},*ipa3_ctx=&ipa;
struct context {unsigned int submitters; int state; struct {int tx_pkt_dropped,tx_byte_dropped,tx_pkt_sent,tx_byte_sent,outstanding_pkts;}stats;} ctx,*rmnet_ctl_ipa3_ctx=&ctx;
enum {RMNET_CTRL_QUEUE_MAX=3,IPA_RMNET_CTL_START=1,IPA_HW_v5_5=2,true=1};
int locked,n,pending,pm,err,drops,delivered,releases,complete_in_send;
enum ipa_dp_evt_type { IPA_WRITE_DONE };
static void apps_rmnet_ctl_tx_complete_notify(void *, enum ipa_dp_evt_type, unsigned long);
struct sk_buff *q[3];
static void enqueue(struct sk_buff *s,int head){
 assert(locked&&n<3);
 if(head)memmove(q+1,q,n*sizeof *q);
 q[head?0:n]=s;n++;
}
static struct sk_buff *pop(void){
 assert(locked&&n);struct sk_buff *s=q[0];memmove(q,q+1,--n*sizeof *q);return s;
}
static int send_packet(struct sk_buff *s){
 assert(!locked);
 if(complete_in_send){
  complete_in_send=0;
  apps_rmnet_ctl_tx_complete_notify(NULL,IPA_WRITE_DONE,(unsigned long)&p[2]);
  assert(!locked && !releases);
 }
 if(!err)delivered=10*delivered+s->len;
 return err;
}
#define IPAERR(...)
#define IPAERR_RL(...)
#define EXPORT_SYMBOL(...)
#define spin_lock_irqsave(l,f) do{assert(!locked);(f)=0;locked=1;}while(0)
#define spin_unlock_irqrestore(l,f) do{assert(locked&&!(f));locked=0;}while(0)
#define skb_queue_head(q,s) enqueue(s,1)
#define skb_queue_tail(q,s) enqueue(s,0)
#define skb_queue_len(q) n
#define skb_dequeue(q) pop()
#define queue_delayed_work(...) pending=1
#define ipa_pm_activate(...) pm
#define ipa_pm_activate_sync(...) pm
#define atomic_dec(x) (--*(x))
#define ipa_pm_deferred_deactivate(...) do{assert(locked && !ctx.submitters);releases++;}while(0)
#define ipa_get_ep_mapping(...) 0
#define ipa_tx_dp(d,s,m) send_packet(s)
#define atomic_read(x) (*(x))
#define atomic_inc(x) (++*(x))
#define kfree_skb(s) drops++
'''
tests=r'''
static void run(void){
 assert(pending&&!locked);pending=0;rmnet_ctl_wakeup_ipa(NULL);assert(!locked);
}
static void reset(void){
 ctx=(struct context){.state=IPA_RMNET_CTL_START};
 n=pending=pm=err=drops=delivered=releases=complete_in_send=0;
}
int main(void){
 int errors[]={-ENOMEM,-EAGAIN,-EBUSY,-EFAULT};
 for(int i=0;i<4;i++)for(int j=0;j<3;j++){
  reset();err=errors[i];
  for(int k=0;k<3;k++)assert(!ipa_rmnet_ctl_xmit(&p[k]));
  assert(n==3&&!delivered&&!locked&&!drops);
  if(!pending){printf("ORPHAN %d %d\n",i,j);continue;}
  if(j==1){run();assert(pending&&n==3&&!drops);}
  err=j==2?-EPIPE:0;run();
  assert(!n&&!pending&&drops==(j==2?3:0));
  assert(delivered==(j==2?0:123)&&ctx.stats.tx_pkt_sent==(j==2?0:3));
 }
 reset();assert(!ipa_rmnet_ctl_xmit(p)&&delivered==1&&!n&&!pending);
 reset();err=-EPIPE;ipa_rmnet_ctl_xmit(p);assert(drops==1&&!n&&!pending&&!locked);
 reset();pm=-EINPROGRESS;assert(!ipa_rmnet_ctl_xmit(p)&&pending&&n==1);
 pm=0;run();assert(delivered==1&&!n&&!pending);
 for(int worker=0;worker<2;worker++){
  reset();ctx.stats.outstanding_pkts=1;complete_in_send=1;
  pm=worker?-EINPROGRESS:0;
  assert(!ipa_rmnet_ctl_xmit(p));
  if(worker){pm=0;run();}
  assert(!ctx.submitters&&!releases&&ctx.stats.outstanding_pkts==1);
  apps_rmnet_ctl_tx_complete_notify(NULL,IPA_WRITE_DONE,(unsigned long)p);
  assert(releases==1&&!ctx.stats.outstanding_pkts&&!locked);
 }
 reset();pm=-EINPROGRESS;assert(!ipa_rmnet_ctl_xmit(p));pm=-EFAULT;run();
 assert(pending&&n==1&&!ctx.submitters&&!locked);
 pm=0;run();assert(!n&&!ctx.submitters&&ctx.stats.outstanding_pkts==1);
 puts("CONTROLS_OK");
}
'''
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'control'
 subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code+callbacks+tests,text=True,check=True)
 lines=subprocess.check_output([exe],text=True).splitlines()
 print(*lines,sep='\n')
 expected=[f'ORPHAN {i} {j}' for i in range(4) for j in range(3)] if a.red else []
 if lines!=expected+['CONTROLS_OK']:raise SystemExit('unexpected queue behavior')
