"""Inject an ordered server callback during transaction setup on a separate Q6 client.
Run with ipa_qmi_service.c. Exit 1 for a behavioral mismatch, 2 for incomplete run.
Transport, locks, successful prior registration and modem responses are simulated.
"""
import sys, subprocess, re, hashlib, tempfile
from pathlib import Path
HEAD=r'''
#include <stdbool.h>
#include <stdlib.h>
#include <assert.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <stdio.h>
#include "ipa_qmi_service_v01.h"
#define IPAWANERR(...)
#define IPAWANERR_RL(...)
#define IPAWANDBG(...)
#define IPAWANDBG_LOW(...)
#define cancel_delayed_work(...) ((void)0)
#define IPADBG(...)
#define IPAERR(...)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define AF_QIPCRTR 42
#define MAX_NUM_QMI_RULE_CACHE 10
#define QMI_SEND_REQ_TIMEOUT_MS 5000
#define QMI_SEND_STATS_REQ_TIMEOUT_MS 5000
#define vmalloc malloc
#define kzalloc(n,f) calloc(1,n)
#define kfree free
#define unlikely(x) (x)
#define msecs_to_jiffies(x) (x)
#define ipa3_check_qmi_response(rc,...) (rc)
struct qmi_handle {int id;} client,server,*ipa_q6_clnt=&client;
struct qmi_txn {int id;};
struct sockaddr_qrtr {unsigned sq_family,sq_node,sq_port;};
struct ipa_msg_desc {int msg_id,max_msg_len; void *ei_array;};
struct {
 struct sockaddr_qrtr server_sq;
 void *ipa_install_fltr_rule_req_ex_msg_cache_ptr[10],*ipa_configure_ul_firewall_rules_req_msg_cache_ptr[10];
 int num_ipa_install_fltr_rule_req_ex_msg,num_ipa_configure_ul_firewall_rules_req_msg;
} ctx,*ipa3_qmi_ctx=&ctx;
struct sockaddr_qrtr ipa3_ind_peer={42,3,111};
unsigned ipa3_connect_seq=1,ipa3_server_seq=1,ipa3_ind_seq=1;
bool ipa3_qmi_modem_init_fin=true,ipa3_qmi_indication_fin=true,ipa3_init_unconfirmed,workqueues_stopped;
int ipa3_qmi_lock,ipa3_peer_lock,ipa3_ind_lock,ipa3_ind_tx_lock;
static void mutex_lock(int *p){assert(!*p);*p=1;}
static void mutex_unlock(int *p){assert(*p);*p=0;}
static int sends,cancels,waits,inits,expected;
static const char *event;
'''
MID=r'''
static void callback(void){
 if(!strcmp(event,"stop")) ipa3_qmi_stop_workqueues();
 if(!strcmp(event,"bye")) ipa3_a5_svc_bye(&server,3);
 if(!strcmp(event,"reset")) ipa3_a5_svc_net_reset(&server);
 if(!strcmp(event,"del")) ipa3_a5_svc_disconnect_cb(&server,3,111);
 if(!strcmp(event,"other-port")) ipa3_a5_svc_disconnect_cb(&server,3,112);
 if(!strcmp(event,"other-node")) ipa3_a5_svc_bye(&server,4);
}
static int qmi_txn_init(struct qmi_handle *h,struct qmi_txn *t,void *ei,void *resp){
 assert(h==&client && ipa3_qmi_lock && !ipa3_ind_lock && !ipa3_peer_lock);
 inits++; callback(); return 1;
}
static int qmi_send_request(struct qmi_handle *h,struct sockaddr_qrtr *a,struct qmi_txn *t,int id,int len,void *ei,void *req){
 assert(ipa3_qmi_lock && !ipa3_ind_lock && ipa3_peer_lock && h==&client);
 assert(a->sq_node==3 && a->sq_port==222 && id==expected && len>0);
 assert(ipa3_ind_tx_lock==(id==QMI_IPA_INSTALL_FILTER_RULE_EX_REQ_V01 || id==QMI_IPA_INSTALL_UL_FIREWALL_RULES_REQ_V01));
 if(!strcmp(event,"admitted")) ipa3_qmi_stop_workqueues();
 sends++;return 0;
}
static void qmi_txn_cancel(struct qmi_txn *t){cancels++;}
static int qmi_txn_wait(struct qmi_txn *t,int timeout){
 assert(!ipa3_peer_lock && !ipa3_ind_lock && !ipa3_ind_tx_lock);waits++;return 0;
}
'''
TAIL=r'''
int main(int argc,char **argv){
 const char *mode=argv[1]; event=argv[2];
 bool stats=!strcmp(mode,"stats"), pre=!strcmp(event,"prior"),lost=pre||!strcmp(event,"bye")||!strcmp(event,"del")||!strcmp(event,"reset");
 ctx.server_sq=(struct sockaddr_qrtr){42,3,222};
 if(!strcmp(event,"stopped")) ipa3_qmi_stop_workqueues();
 if(pre)ipa3_a5_svc_disconnect_cb(&server,3,111);
 int rc;
 if(stats){
  expected=QMI_IPA_GET_APN_DATA_STATS_REQ_V01;
  struct ipa_get_apn_data_stats_req_msg_v01 req={0};
  struct ipa_get_apn_data_stats_resp_msg_v01 resp={0};
  rc=ipa3_qmi_get_network_stats(&req,&resp);
 }else if(!strcmp(mode,"ul")){
  expected=QMI_IPA_INSTALL_UL_FIREWALL_RULES_REQ_V01;
  struct ipa_configure_ul_firewall_rules_req_msg_v01 req={0};
  req.firewall_rules_list_len=1;req.firewall_rules_list[0].ip_type=QMI_IPA_IP_TYPE_V4_V01;
  rc=ipa3_qmi_ul_filter_request_send(&req);
 }else{
  expected=QMI_IPA_INSTALL_FILTER_RULE_EX_REQ_V01;
  if(!strcmp(mode,"clean")) rc=ipa3_clean_modem_rule();
  else{
   struct ipa_install_fltr_rule_req_ex_msg_v01 req={0};
   req.filter_spec_ex_list_valid=1; req.filter_spec_ex_list_len=1;
   req.filter_spec_ex_list[0].ip_type=QMI_IPA_IP_TYPE_V4_V01;
   req.filter_spec_ex_list[0].is_mux_id_valid=1;
   req.filter_spec_ex_list[0].filter_action=QMI_IPA_FILTER_ACTION_EXCEPTION_V01;
   rc=ipa3_qmi_filter_request_ex_send(&req);
  }
 }
 bool stopped=!strcmp(event,"stop")||!strcmp(event,"stopped");
 bool allow=stats||(!lost&&!stopped);
 int bad=workqueues_stopped!=(stopped||!strcmp(event,"admitted"))||
   (!stats&&stopped&&rc!=-ENOTCONN)||(ipa3_qmi_indication_fin==lost)||inits!=(stats||!pre)||sends!=allow||waits!=allow||cancels!=(!allow&&!pre)||(allow?rc!=0:rc>=0)||ipa3_peer_lock||ipa3_ind_lock||ipa3_qmi_lock||ipa3_ind_tx_lock;
 printf("%s %s %s gate=%d init=%d send=%d cancel=%d wait=%d rc=%d\n",mode,event,bad?"FAIL":"PASS",ipa3_qmi_indication_fin,inits,sends,cancels,waits,rc);
 return bad;
}
'''
def main():
 p=Path(sys.argv[1]).resolve()
 h=p.parents[2]/'include/uapi/linux/ipa_qmi_service_v01.h'
 q=p.read_text()
 for f in (p,h,p.with_name('ipa.c')):
  print(hashlib.sha256(f.read_bytes()).hexdigest(),f,flush=True)
 def func(name,src=q):
  fn,=re.findall(r'^(?:static )?(?:void|int) '+name+r'\([^;{}]*\)\s*\{.*?^\}',src,re.M|re.S)
  return fn
 cb=func('ipa3_qmi_stop_workqueues')+'\n'
 cb+='\n'.join(func('ipa3_a5_svc_'+name) for name in ['disconnect_cb','bye','net_reset'])
 body='\n'.join(func('ipa3_qmi_'+name) for name in ['send_req_wait','filter_request_ex_calc_length','filter_request_ex_send','ul_filter_request_send','get_network_stats'])
 body+='\n'+func('ipa3_clean_modem_rule',p.with_name('ipa.c').read_text())
 defs='\n'.join('#define '+n+' NULL' for n in sorted(set(re.findall(r'\bipa3_\w+_ei\b',body))))
 with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
  exe=Path(tmp)/'filter'
  subprocess.run(['cc','-std=gnu11','-I',str(h.parent),'-x','c','-','-o',str(exe)],input='\n'.join([HEAD,defs,cb,MID,body,TAIL]),text=True,check=True)
  failed=[]
  for mode in ('ex','ul','clean','stats'):
   for event in ('none','prior','other-port','other-node','del','bye','reset','stop','stopped','admitted'):
    rc=subprocess.run([exe,mode,event],timeout=3).returncode
    if rc not in (0,1):raise RuntimeError(rc)
    if rc: failed.append(mode+'/'+event)
  print('TOTAL 40 failed',len(failed),*failed)
  return bool(failed)
if __name__=='__main__':
 try:sys.exit(main())
 except Exception as e: print('INCOMPLETE',repr(e),file=sys.stderr);sys.exit(2)
