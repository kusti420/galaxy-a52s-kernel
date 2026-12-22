"""Replay actual Q6 service arrival, INIT result handling and response check.
Usage: fair-run 1 1 python3 -B test-q6.py /absolute/path/to/ipa_qmi_service.c
Exit 1 is a reproduced contract violation. Other errors are incomplete runs.
"""
from pathlib import Path
import argparse,hashlib,subprocess,re,tempfile,sys
def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('source',type=Path)
 a=p.parse_args()
 src=a.source.read_text()
 def function(name):
  matches=list(re.finditer(r'^(?:static )?(?:int|void) '+name+r'\([^;{}]*\)\s*\{.*?^\}',src,re.M|re.S))
  if len(matches)!=1: raise ValueError(f'{name}: expected one definition, found {len(matches)}')
  return matches[0].group()
 arrive=function('ipa3_q6_clnt_svc_arrive')
 check=function('ipa3_check_qmi_response')
 init=function('ipa3_qmi_init_modem_send_sync_msg')
 tail=init.split('resp_desc.ei_array = ipa3_init_modem_driver_resp_msg_data_v01_ei;',1)[1]
 service=function('ipa3_qmi_service_init')
 send=function('ipa3_qmi_send_req_wait')
 timeout=re.findall(r'^#define QMI_SEND_REQ_TIMEOUT_MS\s+\d+',src,re.M)
 if len(timeout)!=1: raise ValueError('timeout definition')
 print(a.source.resolve(),hashlib.sha256(a.source.read_bytes()).hexdigest(),timeout[0],flush=True)
 with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
  exe=Path(tmp)/'run'
  code='\n'.join([timeout[0],HEAD,function('ipa3_master_complete') if 'void ipa3_master_complete(' in src else '',service,check,send,INIT,tail,arrive,TRIAL])
  subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
  result=subprocess.run([exe],text=True,stdout=subprocess.PIPE,timeout=10)
  print(result.stdout,end='')
  if not re.search(r'^TOTAL 66 cases, \d+ failed, \d+ panic, \d+ false-ready, \d+ reentry-failure$',result.stdout,re.M) or result.returncode not in (0,1):
   raise RuntimeError(f'incomplete replay: {result.returncode}')
  return result.returncode
HEAD=r'''
#include <stdio.h>
#include <stdint.h>
int ipa_wan_platform,workqueues_stopped;
#define INIT_WORK(...) ((void)0)
#define schedule_work(...) ((void)0)
#include <stdbool.h>
#include <errno.h>
#include <string.h>
#include <assert.h>
enum ipa_qmi_result_type_v01 { IPA_QMI_RESULT_SUCCESS_V01, IPA_QMI_RESULT_FAILURE_V01 };
enum ipa_qmi_error_type_v01 { NONE, REJECT };
struct work_struct { int dummy; };
struct ipa_master_driver_init_complt_ind_msg_v01 {struct {int result;} master_driver_init_status;};
struct {int ipa_rmnet_ssr;} ipa3_rmnet_ctx;
struct {int is_ssr,apply_rg10_wa;} root,*ipa3_ctx=&root;
struct qmi_handle *ipa_q6_clnt;
struct qmi_handle *ipa3_svc_handle;
int send_qmi_init_q6,ipa3_qmi_modem_init_fin,first_time_handshake;
int ipa3_qmi_indication_fin=1,ipa3_modem_init_cmplt=1;
int transport,explicit_reject,connect_rc;
int panic,locked,release_count,free_count,handshake,indicated,loads,attempts,prior;
#define IPAWANERR(...) ((void)0)
#define IPAWANDBG(...) ((void)0)
#define IPAWANDBG_LOW(...) ((void)0)
#define pr_info(...) ((void)0)
#define unlikely(x) (x)
#define kernel_connect(...) connect_rc
#define ipa3_is_apq() 0
#define atomic_read(x) (*(x))
#define AF_QIPCRTR 42
int ipa3_peer_lock,ipa3_ind_lock,ipa3_qmi_lock,ipa3_ind_tx_lock;
#define lockdep_assert_held(l) assert(locked && held[0]==(l))
unsigned int ipa3_server_seq,ipa3_connect_seq;
int *held[3];
#define mutex_lock(l) do {assert(!*(l) && locked<3); held[locked++]=(l); *(l)=1;}while(0)
#define mutex_unlock(l) do {assert(locked && held[--locked]==(l) && *(l)); *(l)=0;}while(0)
#define qmi_handle_release(c) do{assert(locked && (c)==&client);release_count++;}while(0)
#define vfree(c) do{assert(locked && (c)==&client);free_count++;}while(0)
#define BUG() do { panic++; return; } while(0)
#define ipa3_uc_load_notify() loads++
#define ipa3_q6_handshake_complete(prev) do{prior=(prev);handshake++;}while(0)
struct sockaddr_qrtr {int sq_port,sq_family;} ipa3_ind_peer;
bool ipa3_master_ready;
unsigned int ipa3_ind_seq;
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define qmi_send_indication(h,s,id,len,ei,i) ((void)(h), (void)(s), (void)(i), ++indicated,0)
struct {struct sockaddr_qrtr client_sq,server_sq;} qctx={.server_sq={.sq_family=42}},*ipa3_qmi_ctx=&qctx;
#define QMI_IPA_INIT_MODEM_DRIVER_REQ_V01 0x21
#define QMI_IPA_INSTALL_FILTER_RULE_EX_REQ_V01 0x37
#define QMI_IPA_INSTALL_UL_FIREWALL_RULES_REQ_V01 0x3a
static bool ipa3_init_unconfirmed;
struct qmi_handle {int sock,sock_lock;} client={.sock=1};
struct ipa_msg_desc {int msg_id;};
struct qmi_txn {int n;};
struct reply {struct {int result,error;}resp;};
#define IPADBG(...) ((void)0)
#define qmi_txn_init(a,b,c,d) ((void)(b),attempts++,transport==-ENOMEM?-ENOMEM:0)
#define qmi_send_request(h,p,...) ((void)(p),transport==-EBUSY?-EBUSY:0)
#define qmi_txn_cancel(...) ((void)0)
#define qmi_txn_wait(a,b) mock_wait(resp)
static int mock_wait(struct reply *r) {
 assert(!ipa3_ind_tx_lock);
 if(transport>=0 && explicit_reject!=2)r->resp.result=explicit_reject;
 return transport;
}
'''
INIT=r'''
static int ipa3_qmi_init_modem_send_sync_msg(void){
 int rc;
 struct reply resp={0}; int req=0; struct ipa_msg_desc req_desc={0x21},resp_desc={0};
'''
TRIAL=r'''
static void arrive(void){
 ipa3_q6_clnt_svc_arrive(NULL);
 assert(!locked && release_count==free_count && release_count<=1);
 assert((ipa_q6_clnt==NULL)==(release_count==1));
}
int main(void){
 const char *phases[]={"cold","activeSSR","postSSR"};
 const char *cases[]={"ok","timeout","reject","ENOMEM","EIO","ENETRESET","ENODEV","ECONNRESET","connect","EBUSY","missing"};
 int errors[]={0,-ETIMEDOUT,0,-ENOMEM,-EIO,-ENETRESET,-ENODEV,-ECONNRESET,0,-EBUSY,12};
 int total=0,bad=0,panics=0,ready=0,miss=0;
 for(int phase=0;phase<3;phase++)for(int support=0;support<=1;support++)for(int m=0;m<11;m++){
  ipa3_master_ready=false;
  ipa3_svc_handle=&client;
  ipa3_init_unconfirmed=false;
  root.is_ssr=phase==1;root.apply_rg10_wa=1;
  ipa3_rmnet_ctx.ipa_rmnet_ssr=support;
  first_time_handshake=phase!=0;
  send_qmi_init_q6=1;ipa3_qmi_modem_init_fin=0;ipa_q6_clnt=&client;
  locked=panic=indicated=handshake=release_count=free_count=attempts=loads=0;prior=-1;
  transport=m?errors[m]:12;explicit_reject=m==10?2:m==2;connect_rc=m==8?-EHOSTUNREACH:0;
  arrive();
  assert(attempts==(m!=8));
  int false_ready=m && (ipa3_qmi_modem_init_fin||handshake||indicated||loads||!send_qmi_init_q6||first_time_handshake!=(phase!=0));
  int failed=panic||false_ready;
  int initial=panic,again=!m && (!ipa3_qmi_modem_init_fin || !first_time_handshake ||
    handshake!=1 || indicated!=1 || send_qmi_init_q6 || prior!=(phase!=0));
  const char *repeat="skipped";
  if(!panic && !false_ready){
   if(!ipa_q6_clnt){
    arrive();
    assert(!handshake&&!indicated&&!ipa3_qmi_modem_init_fin&&attempts==1);
    if(!root.is_ssr && (m==1 || m==2 || m==3 || m==9))again=1;
    repeat="client-released";
   }else{
    int expected=attempts+(m!=0);
    transport=explicit_reject=connect_rc=0;
    root.is_ssr=0;
    if(m && m!=8 && m!=3 && m!=9){
     /* Submitted INIT may have been accepted. Duplicate discovery must
      * not send it again. Model a real service restart separately. */
     arrive();
     again|=handshake||indicated||attempts!=1||ipa3_qmi_modem_init_fin;
     assert(!ipa3_qmi_service_init(0));
     ipa3_qmi_indication_fin=ipa3_modem_init_cmplt=1;
    }
    arrive();arrive();
    again|=ipa3_init_unconfirmed||panic||handshake!=1||indicated!=1||!ipa3_qmi_modem_init_fin||send_qmi_init_q6||
      attempts!=expected||prior!=(phase!=0)||!first_time_handshake;
    repeat=again?"broken":"one-handshake";
   }
  }
  failed|=again;
  total++;bad+=failed;panics+=initial;ready+=false_ready;miss+=again;
  printf("%s %s ssr-support=%d %s panic=%d false-ready=%d repeat=%s\n",failed?"FAIL":"PASS",phases[phase],support,cases[m],initial,false_ready,repeat);
 }
 printf("TOTAL %d cases, %d failed, %d panic, %d false-ready, %d reentry-failure\n",total,bad,panics,ready,miss);
 return !!bad;
}
'''
if __name__=='__main__':
 try:sys.exit(main())
 except Exception as e: print(f'INCOMPLETE {e}',file=sys.stderr);sys.exit(2)
