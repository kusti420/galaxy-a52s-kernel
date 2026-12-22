"""Compile the production flow publication paths against a faulting allocator."""
from pathlib import Path
import tempfile,subprocess,sys
src=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/datarmnet/core/qmi_rmnet.c'
s=src.read_text()
def fn(sig):
    a=s.rindex(sig)
    return s[a:s.index('\n}',a)+2]
c=r'''
#include <stdio.h>
#include <stdbool.h>
#include <stdlib.h>
#include <errno.h>
typedef unsigned char u8;
typedef unsigned u32;
enum {MAX_MQ_NUM=16,ACK_MQ_OFFSET=15,DEFAULT_MQ_NUM=0,DEFAULT_GRANT=1,DEFAULT_CALL_GRANT=2,INVALID_MQ=255,DFC_MODE_SA=4};
struct net_device{int run[32];};
struct qmi_info{int unused;};
struct tcmsg{unsigned tcm__pad1,tcm_handle,tcm_parent,tcm_ifindex;};
struct rmnet_bearer_map{unsigned tcp_bidir,ack_req,seq,bearer_id,flow_ref,grant_size,grant_thresh,mq_idx,ack_mq_idx;void *qos;int list;struct {int current_ch;}ch_switch;};
struct rmnet_flow_map{unsigned flow_id,ip_type,mq_idx,bearer_id;struct rmnet_bearer_map *bearer;int list;};
struct mq_map{struct rmnet_bearer_map *bearer;int is_ll_ch,drop_on_remove;};
struct qos_info{struct mq_map mq[MAX_MQ_NUM];struct rmnet_bearer_map *removed_bearer;int flow_head,bearer_head;};
static struct qos_info q;
static struct rmnet_flow_map *flow;
static struct rmnet_flow_map sibling;
#define list_for_each_entry(p,h,l) for(p=flow;p;p=(p==flow&&shared)?&sibling:NULL)
static struct rmnet_bearer_map *new_b,*shared;
static int dfc_mode,fail,live;
#define net_log(...)
#define ASSERT_RTNL()
#define spin_lock_bh(x)
#define spin_unlock_bh(x)
#define trace_dfc_flow_info(...)
#define smp_mb()
#define timer_setup(...)
#define rmnet_get_qos_pt(d) (&q)
#define qmi_rmnet_grant_per(n) ((n)/2)
#define qmi_rmnet_get_flow_map(q,i,t) flow
#define qmi_rmnet_get_bearer_map(q,id) ((shared&&shared->bearer_id==(id))?shared:NULL)
#define list_add(p,h) do{if((h)==&q.flow_head)flow=itm;}while(0)
#define list_del(p) do{if(flow && (void*)(p)==(void*)&flow->list)flow=NULL;}while(0)
#define list_empty(p) (!flow&&!shared)
#define netif_tx_wake_all_queues(d) do{for(int j=0;j<32;j++)(d)->run[j]=1;}while(0)
#define qmi_rmnet_note_flow(...)
#define qmi_rmnet_log_bearer(...)
#define pr_info_ratelimited(...)
#define dfc_send_ack(...) abort()
#define qmi_rmnet_flow_control(d,i,on) ((d)->run[i]=(on))

static void *alloc(size_t n){if(fail&&!--fail)return NULL;live++;return calloc(1,n);}
#define kzalloc(n,g) alloc(n)
#define kfree(p) do{live--;free(p);}while(0)
static void qmi_rmnet_bearer_clean(struct qos_info *p){if(p->removed_bearer){kfree(p->removed_bearer);p->removed_bearer=NULL;}}
'''
if len(sys.argv)>2:
    dfc=Path(sys.argv[2]).read_text()
else:
    dfc=src.with_name('dfc_qmi.c').read_text()
a=dfc.index('int dfc_bearer_flow_ctl(')
c+=dfc[a:dfc.index('\n}',a)+2]
c+=fn('static void qmi_rmnet_update_flow_map(')
c+=s[s.index('static struct rmnet_bearer_map *__qmi_rmnet_bearer_get('):s.index('static int qmi_rmnet_add_flow(struct net_device *dev, struct tcmsg *tcm,', s.index('static void __qmi_rmnet_update_mq'))].replace('list_add(&bearer->list, &qos_info->bearer_head);','new_b=bearer;')
c+=fn('static int\nqmi_rmnet_del_flow(')
c+=fn('static int qmi_rmnet_add_flow(struct net_device *dev, struct tcmsg *tcm,' if s.count('static int qmi_rmnet_add_flow(')==1 else 'static int qmi_rmnet_add_flow(struct net_device *dev, struct tcmsg *tcm,\n\t\t\t      struct qmi_info *qmi)\n{')
ll=(Path(sys.argv[3]) if len(sys.argv)>3 else src.with_name('rmnet_ll_qmap.c')).read_text()
a=ll.index('static void ll_qmap_maybe_set_ch(')
c+=r'''
enum {SWITCH_STATUS_DEFAULT=0,SWITCH_STATUS_LL=1,RMNET_CH_DEFAULT=0,RMNET_CH_LL=1};
struct sk_buff{unsigned protocol,mark;int ack,nexthdr,icmp6_type;};
#define htons(x) (x)
#define ETH_P_IPV6 6
#define IPPROTO_ICMPV6 58
#define AF_INET6 6
#define AF_INET 4
#define ipv6_hdr(s) (s)
#define icmp6_hdr(s) (s)
#define qmi_rmnet_is_tcp_ack(s) ((s)->ack)
#define likely(x) (x)
#define unlikely(x) (x)
'''
c+=ll[a:ll.index('\n}',a)+2]
c+=fn('static int qmi_rmnet_get_queue_sa(')
c+=r'''
int main(int argc,char **v){
 dfc_mode=atoi(v[1]);int mode=atoi(v[2]);unsigned idx=atoi(v[3]);
 struct tcmsg t={2,idx,5,4};struct net_device d={0};
 if(mode>=5){
   if(qmi_rmnet_add_flow(&d,&t,NULL))return 2;
   unsigned dst=1+idx%15;
   int sa=dfc_mode==DFC_MODE_SA;
   if(mode>=9&&mode!=14&&mode!=15&&mode!=17){sibling=*flow;sibling.flow_id++;shared=flow->bearer;shared->flow_ref++;}
   flow->bearer->grant_size=0;
   dfc_bearer_flow_ctl(&d,flow->bearer,&q);
   if(d.run[idx]||(sa&&d.run[idx+ACK_MQ_OFFSET]))return 2;
   if(mode==14)dst=0;
   if(mode==15){static struct rmnet_bearer_map foreign={.bearer_id=7};q.mq[dst].bearer=&foreign;}
   if(mode==17)flow->bearer->tcp_bidir=1;
   if(mode!=10)t.tcm_handle=dst;
   fail=mode==6?1:mode==7?2:0;
   int rc=qmi_rmnet_add_flow(&d,&t,NULL);
   if(rc==-ENOMEM&&(mode==6||mode==7)){
     return !(live==2&&flow&&flow->mq_idx==idx&&flow->bearer&&
       flow->bearer==q.mq[idx].bearer&&!q.mq[dst].bearer&&
       !d.run[idx]&&(!sa||!d.run[idx+ACK_MQ_OFFSET]));
   }
   if(mode==15)return !(rc==-EBUSY&&flow&&flow->mq_idx==idx&&
        flow->bearer==q.mq[idx].bearer&&q.mq[dst].bearer->bearer_id==7);
   if(rc||live!=2||!flow||!flow->bearer)return 2;
   if(mode==10)dst=idx;
   struct rmnet_bearer_map *b=flow->bearer;
   struct sk_buff skb={.ack=1};
   if(mode==14&&sa)
     return !!(q.mq[0].bearer||q.mq[idx].bearer||b->mq_idx!=INVALID_MQ||
        b->ack_mq_idx!=INVALID_MQ||qmi_rmnet_get_queue_sa(&q,&skb));
   if(flow->mq_idx!=dst||q.mq[dst].bearer!=b||b->mq_idx!=dst||
      (sa&&b->ack_mq_idx!=dst+ACK_MQ_OFFSET))return 1;
   if(!shared&&(q.mq[idx].bearer||!d.run[idx]||
       (sa&&!d.run[idx+ACK_MQ_OFFSET])))return 1;
   if(mode==11||mode==12){
      if(mode==11){
        if(qmi_rmnet_del_flow(&d,&t,NULL)||flow||q.mq[dst].bearer||
          !q.mq[dst].drop_on_remove||!d.run[dst])return 1;
      }else{
        t.tcm__pad1=3;
        if(qmi_rmnet_add_flow(&d,&t,NULL)||q.mq[dst].bearer!=flow->bearer||
           q.mq[dst].bearer==shared||!d.run[dst])return 1;
      }
      if(q.mq[idx].bearer!=shared||shared->mq_idx!=idx||shared->flow_ref!=1||
         (sa&&shared->ack_mq_idx!=idx+ACK_MQ_OFFSET))return 1;
      shared->grant_size=50;dfc_bearer_flow_ctl(&d,shared,&q);
      return !d.run[idx]||(sa&&!d.run[idx+ACK_MQ_OFFSET]);
   }
   if(mode==13){
      ll_qmap_maybe_set_ch(&q,b,SWITCH_STATUS_LL);
      if(!q.mq[idx].is_ll_ch||!q.mq[dst].is_ll_ch)return 1;
      ll_qmap_maybe_set_ch(&q,b,SWITCH_STATUS_DEFAULT);
      return q.mq[idx].is_ll_ch||q.mq[dst].is_ll_ch;
   }
   if(mode==16){
      if(sa){
        struct rmnet_flow_map *save=flow;
        flow=&sibling;
        int ack=qmi_rmnet_get_queue_sa(&q,&skb);
        flow=save;
        if(ack!=idx+ACK_MQ_OFFSET)return 1;
      }
      t.tcm_handle=idx;
      if(qmi_rmnet_add_flow(&d,&t,NULL))return 2;
      return q.mq[dst].bearer||b->mq_idx!=idx||q.mq[idx].bearer!=b;
   }
   if(mode==17)return d.run[dst]||(sa&&!d.run[dst+ACK_MQ_OFFSET]);
   if(mode==8&&(b->grant_size||d.run[dst]||(sa&&d.run[dst+ACK_MQ_OFFSET])))return 1;
   b->grant_size=100;
   dfc_bearer_flow_ctl(&d,b,&q);
   if(shared&&(q.mq[idx].bearer!=b||b->flow_ref!=2||
      !d.run[idx]||(sa&&!d.run[idx+ACK_MQ_OFFSET])))return 1;
   return !d.run[dst]||(sa&&!d.run[dst+ACK_MQ_OFFSET]);
 }
 int rebind=mode>=3;
 if(rebind){
   if(qmi_rmnet_add_flow(&d,&t,NULL))return 2;
   d.run[idx]=d.run[idx+ACK_MQ_OFFSET]=0;
   t.tcm__pad1=3;
 }
 fail=mode==1?1:mode==2?2:mode==3?1:0;
 if(fail){
   if(qmi_rmnet_add_flow(&d,&t,NULL)!=-ENOMEM)return 2;
   if(rebind){
     if(live!=2||!flow||flow->bearer_id!=2||!q.mq[idx].bearer||
        q.mq[idx].bearer!=flow->bearer||flow->bearer->flow_ref!=1||
        d.run[idx]||d.run[idx+ACK_MQ_OFFSET])return 1;
   } else if(live||flow){
     if(qmi_rmnet_add_flow(&d,&t,NULL)==0&&!q.mq[idx].bearer)
       return 1;
     return 2;
   }
 }
 if(qmi_rmnet_add_flow(&d,&t,NULL))return 2;
 if(live!=2||!flow||!flow->bearer||flow->bearer!=new_b||
   flow->bearer_id!=t.tcm__pad1||flow->bearer->flow_ref!=1||
   q.mq[idx].bearer!=flow->bearer||!d.run[idx]||d.run[idx+ACK_MQ_OFFSET]!=(dfc_mode==DFC_MODE_SA))return 2;
 kfree(flow->bearer);kfree(flow);return live?2:0;
}
'''
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'case'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-o',p,'-'],input=c,text=True,check=True)
    total=0
    for mode in range(18):
        cases=[subprocess.run([p,str(sa),str(mode),str(idx)]).returncode for sa in (0,4) for idx in range(1,16)]
        if set(cases)-{0,1}:raise ValueError(cases)
        print(['add','flow allocation fault','bearer allocation fault','rebind fault','rebind','move','move first alloc fault','move second alloc fault','move preserves stop','shared move grant recovery','shared duplicate grant recovery','shared delete','shared rebind','shared LL switch','default queue','busy queue','shared ACK and return','bidir stop'][mode],sum(cases),'failures of',len(cases))
        total+=sum(cases)
    sys.exit(bool(total))
