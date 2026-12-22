"""Replay IPA control packets against the direct transmitter and queue worker."""
import argparse, subprocess, tempfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--red',action='store_true')
a=p.parse_args()
ipa=a.tree/'drivers612/conn/data/src/dataipa/drivers/platform/msm/ipa/ipa_v3'
src=(ipa/'rmnet_ctl_ipa.c').read_text()
callbacks=src[src.index('int ipa_rmnet_ctl_xmit('):src.index('EXPORT_SYMBOL(ipa_rmnet_ctl_xmit)')]
code=r'''
#include <stdio.h>
#include <errno.h>
#include <assert.h>
#include <string.h>
struct sk_buff { int len,protocol; void *dev,*data; } packet;
struct work_struct {int unused;};
struct ipa_tx_meta {int pkt_init_dst_ep_valid,pkt_init_dst_ep,pkt_init_ex_valid,pkt_init_dst_ep_remote,pkt_ex_init_valid;};
struct {int rmnet_ctl_enable,is_suspend_mode_enabled,ipa_hw_type;} ipa={1},*ipa3_ctx=&ipa;
struct context {unsigned int submitters; int state; struct {int tx_pkt_dropped,tx_byte_dropped,tx_pkt_sent,tx_byte_sent,outstanding_pkts;}stats;} ctx,*rmnet_ctl_ipa3_ctx=&ctx;
enum {RMNET_CTRL_QUEUE_MAX=3,IPA_RMNET_CTL_START=1,IPA_HW_v5_5=2,true=1};
int locked,n,pending,pm,err,drops,delivered;
struct sk_buff *q[3];
static void enqueue(struct sk_buff *s,int head){
 assert(locked&&n<3);
 if(head)memmove(q+1,q,n*sizeof *q);
 q[head?0:n]=s;n++;
}
struct sk_buff *pop(void){
 assert(locked&&n);struct sk_buff *s=q[0];memmove(q,q+1,--n*sizeof *q);return s;
}
static int send_packet(struct sk_buff *s){
 assert(!locked);if(!err)delivered=10*delivered+s->len;return err;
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
#define ipa_pm_deferred_deactivate(...)
#define ipa_get_ep_mapping(...) 0
#define ipa_tx_dp(d,s,m) send_packet(s)
#define atomic_read(x) (*(x))
#define atomic_inc(x) (++*(x))
#define kfree_skb(s) do{assert((s)==&packet && !drops && !delivered);drops++;}while(0)
'''
core=a.tree/'drivers612/conn/data/src/datarmnet/core'
def fn(src,symbol):
 text=(core/(src+'.c')).read_text()
 start=text.index('int '+symbol+'(')
 return text[start:text.index('\n}',start)+2]+'\n'
code+=r'''
#include <stdbool.h>
#include <arpa/inet.h>
typedef unsigned char u8;
typedef unsigned u32,__be32;
struct rmnet_ctl_dev {
 struct {int tx_err,tx_pkts;} stats;
 int (*xmit)(struct rmnet_ctl_dev*,struct sk_buff*);
};
struct rmnet_ctl_ipa_dev {struct rmnet_ctl_dev dev;int tx_lock;} ctl;
struct rmnet_ctl_client {int unused;} client;
struct {struct rmnet_ctl_client *client;struct rmnet_ctl_dev *dev;} ctl_ep;
void *rmnet_ctl_handle=&client,*real_data_dev;
struct {void (*log)(int,...);int (*send)(void *,struct sk_buff*);} iface,*rmnet_ctl=&iface;
struct dfc_qmi_data {struct {int ep_type,iface_id;} svc;} d,*qmap_dfc_data=&d;
struct hdr {int cd_bit,mux_id,pkt_len,cmd_name,cmd_type,tx_id;};
struct qmap_dfc_powersave_req {struct hdr hdr;int cmd_ver,mode,allow,autoshut,num_bearers,ep_type,iface_id;u8 bearer_id[10];};
struct qmap_ll_bearer {int bearer_id;};
struct qmap_ll_switch {struct hdr hdr;int cmd_ver,request_type,num_bearers;struct qmap_ll_bearer bearer[];};
union {long align;char buf[256];} storage;
enum {ETH_P_MAP=1,RMNET_CH_CTL,RMNET_CH_LL,QMAP_HDR_LEN,QMAP_DFC_POWERSAVE,QMAP_CMD_REQUEST,PS_MAX_BEARERS=10,QMAP_LL_MAX_BEARER,QMAP_LL_SWITCH,QMAP_LL_VER,QMAP_SWITCH_QUERY,QMAP_SWITCH_TO_LL,QMAP_SWITCH_TO_DEFAULT};
int txe,errors,held;
#define alloc_skb(...) (&packet)
#define skb_put(s,len) (assert((len)<=sizeof(storage)),(s)->len=(len),(void*)storage.buf)
#define container_of(d,t,m) ((t*)(d))
#define spin_lock_bh(l) do{assert((l)==&ctl.tx_lock);assert(!held);held=1;}while(0)
#define spin_unlock_bh(l) do{assert(held);held=0;}while(0)
#define rcu_read_lock()
#define rcu_read_unlock()
#define rcu_dereference(x) (x)
#define rmnet_ctl_log_info(...)
#define rmnet_ctl_log_err(...) txe++
#define trace_dfc_qmap(...)
#define trace_dfc_ll_switch(...)
#define trace_dfc_set_powersave_mode(...)
#define RMNET_CTL_LOG_DEBUG 0
#define rmnet_map_tx_qmap_cmd(...) assert(0)
#define rmnet_qmap_next_txid() 1
#define unlikely(x) (x)
#define pr_err(...) errors++
'''
for src,name in [('rmnet_ctl_ipa','rmnet_ctl_send_ipa'),('rmnet_ctl_client','rmnet_ctl_send_client'),('rmnet_qmap','rmnet_qmap_send'),('dfc_qmap','dfc_qmap_send_powersave'),('dfc_qmap','dfc_qmap_set_powersave'),('rmnet_ll_qmap','ll_qmap_send_switch')]:
 callbacks+=fn(src,name)
tests=r'''
int main(void){
 iface.send=rmnet_ctl_send_client;
 ctl_ep.client=&client;
 for(int command=0;command<3;command++)for(int scenario=0;scenario<10;scenario++){
  ctl.dev=(struct rmnet_ctl_dev){.xmit=rmnet_ctl_send_ipa};
  ctl_ep.dev=scenario==5?NULL:&ctl.dev;
  ipa.rmnet_ctl_enable=scenario!=0;
  ctx=(struct context){.state=scenario!=1};
  pm=scenario==2?-EINVAL:scenario==6?-EINPROGRESS:0;
  err=scenario==3?-EPIPE:0;
  n=scenario==4?3:scenario==7?1:0;
  pending=n!=0;
  drops=delivered=txe=errors=0;
  u8 id=1;__be32 txid=0;
  ctl_ep.client=scenario==9?NULL:&client;
  int rc=command<2?dfc_qmap_set_powersave(command,1,&id):
    ll_qmap_send_switch(1,RMNET_CH_LL,1,&id,&txid);
  assert(!locked&&!held);
  int fail=scenario<6||scenario==9;
  assert(drops==fail);
  assert(delivered==(scenario==8?packet.len:0));
  if(scenario==6||scenario==7)assert(n==(scenario==6?1:2)&&pending&&q[n-1]==&packet);
  int xmit=scenario!=5&&scenario!=9;
  if(rc!=(fail?-ECOMM:0)||txe!=(fail&&scenario!=9)||errors!=fail||
     ctl.dev.stats.tx_err!=(fail&&xmit)||ctl.dev.stats.tx_pkts!=!fail)
   printf("BAD_STATUS command=%d scenario=%d rc=%d txe=%d\n",command,scenario,rc,txe);
 }
 puts("CONTROLS_OK");
}
'''
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'control'
 subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code+callbacks+tests,text=True,check=True)
 lines=subprocess.check_output([exe],text=True).splitlines()
 print(*lines,sep='\n')
 expected=[f'BAD_STATUS command={i} scenario={j} rc=0 txe=0' for i in range(3) for j in range(4)] if a.red else []
 if lines!=expected+['CONTROLS_OK']:raise SystemExit('unexpected status')
