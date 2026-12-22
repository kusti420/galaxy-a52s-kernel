"""Replay registration + Q6 service arrival with deterministic handshake hooks.
Pass ipa_qmi_service.c or omit for baseline 16dd05fb. 1 = violated contracts,
2 = incomplete. QRTR, handshake work, and unrelated client cache write mocked.
"""
import argparse, hashlib, re, subprocess, sys, tempfile
from pathlib import Path

CASES = ('early', 'late', 'during', 'worker-fail', 'stop', 'redirect',
         'response-fail', 'late-fail', 'init-fail', 'disconnect', 'unrelated', 'replace', 'stop-late', 'again',
         'bye', 'other-bye', 'reset', 'bye-new', 'reset-new', 'late-disconnect',
         'late-bye', 'late-reset', 'old-disconnect', 'old-bye',
         'encode-reset', 'encode-bye', 'encode-disconnect', 'encode-register')

HEAD = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
struct sockaddr_qrtr {unsigned short sq_family; unsigned int sq_node, sq_port;};
struct work_struct {int dummy;};
struct qmi_handle {int sock,sock_lock;} svc, client={.sock=1}, *ipa3_svc_handle=&svc, *ipa_q6_clnt=&client;
struct qmi_ops {
 void (*del_client)(struct qmi_handle *,unsigned int,unsigned int);
 void (*bye)(struct qmi_handle *,unsigned int);
 void (*net_reset)(struct qmi_handle *);
};
struct qmi_txn {int id;};
struct ipa_indication_reg_req_msg_v01 {int dummy;};
struct ipa_indication_reg_resp_msg_v01 {struct {int result,error;} resp;};
struct ipa_master_driver_init_complt_ind_msg_v01 {struct {int result;} master_driver_init_status;};
struct {struct sockaddr_qrtr client_sq,server_sq;} ctx={.server_sq={.sq_family=42}},*ipa3_qmi_ctx=&ctx;
struct {int apply_rg10_wa,is_ssr;} root,*ipa3_ctx=&root;
bool ipa3_qmi_modem_init_fin, ipa3_qmi_indication_fin, ipa3_modem_init_cmplt;
bool first_time_handshake, send_qmi_init_q6=true, ipa3_init_unconfirmed,workqueues_stopped;
static int response_rc,send_rc,init_rc,responses,attempts,delivered,wrong,stale;
static int handshakes,init_calls,error_after_failed_send,false_good,response_error;
static const char *scenario;
static struct sockaddr_qrtr peer={42,3,200};
static _Thread_local int locked;
static _Thread_local bool callback;
static pthread_mutex_t tx=PTHREAD_MUTEX_INITIALIZER;
static pthread_t rx;
static sem_t rendezvous;
static int overtook,contended,launched;
static void *event(void *unused);
static int ipa3_ind_tx_lock;
struct sockaddr_qrtr ipa3_ind_peer;
unsigned int ipa3_ind_seq;
bool ipa3_master_ready;
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define AF_QIPCRTR 42
int ipa3_ind_lock,ipa3_qmi_lock;
unsigned int ipa3_server_seq,ipa3_connect_seq;
static _Thread_local int *held[2];
static inline void mutex_lock(int *l){
 assert(locked<2);
 if(l==&ipa3_ind_tx_lock){
  assert(!locked);
  int rc=pthread_mutex_trylock(&tx);
  if(rc==EBUSY){
   assert(callback);
   contended=1;
   assert(!sem_post(&rendezvous));
   assert(!pthread_mutex_lock(&tx));
  } else assert(!rc);
 } else {assert(!*l); *l=1;}
 held[locked++]=l;
}
static inline void mutex_unlock(int *l){
 assert(locked && held[--locked]==l);
 if(l==&ipa3_ind_tx_lock) assert(!pthread_mutex_unlock(&tx));
 else {assert(*l); *l=0;}
}
#define lockdep_assert_held(l) assert(locked && held[0]==(l))
#define CASE(x) (!strcmp(scenario,x))
#define IPAWANDBG_LOW(...) ((void)0)
#define IPAWANERR(fmt,...) do {if(attempts && send_rc)error_after_failed_send++; \
 if(responses && response_rc)response_error++;} while(0)
#define IPAWANDBG(fmt,...) do {if(attempts && send_rc && strstr(fmt,"good"))false_good++;} while(0)
#define unlikely(x) (x)
#define kernel_connect(...) 0
#define ipa3_is_apq() 0
#define atomic_read(x) (*(x))
#define ipa3_uc_load_notify() assert(0)
#define ipa3_qmi_init_modem_send_sync_msg() (assert(!locked),++init_calls,init_rc)
#define cancel_delayed_work(x) ((void)0)
#define IPA_QMI_RESULT_SUCCESS_V01 0
#define QMI_IPA_MASTER_DRIVER_INIT_COMPLETE_IND_V01 0x31
#define qmi_send_response(h,s,t,id,len,ei,r) mock_response(h,s,r)
#define qmi_send_indication(h,s,id,len,ei,i) mock_send(h,s,id,i)
static int mock_response(struct qmi_handle *h,struct sockaddr_qrtr *s,
                         struct ipa_indication_reg_resp_msg_v01 *r){
 assert(h==&svc && s->sq_port==peer.sq_port && !r->resp.result);
 if(TX) assert(locked==1 && held[0]==&ipa3_ind_tx_lock);
 responses++;
 return response_rc;
}
static int mock_send(struct qmi_handle *h,struct sockaddr_qrtr *s,int id,
                     struct ipa_master_driver_init_complt_ind_msg_v01 *i){
 assert(h==&svc && id==QMI_IPA_MASTER_DRIVER_INIT_COMPLETE_IND_V01);
 assert(!i->master_driver_init_status.result);
 assert(locked==TX && (!locked || held[0]==&ipa3_ind_tx_lock));
 /* The service worker has snapshotted a destination. Run server RX on a
  * separate thread until it blocks at transport admission or completes. */
 if(!callback && !strncmp(scenario,"encode-",7)){
  launched=1;
  assert(!sem_init(&rendezvous,0,0));
  assert(!pthread_create(&rx,NULL,event,NULL));
  assert(!sem_wait(&rendezvous));
  overtook=!contended;
 }
 attempts++;
 wrong += (s->sq_family!=peer.sq_family || s->sq_node!=peer.sq_node || s->sq_port!=peer.sq_port);
 stale += workqueues_stopped;
 delivered += !send_rc;
 return send_rc;
}
static void ipa3_q6_handshake_complete(bool prior);
"""

TRIAL = r"""
static void registration(void){
 struct ipa_indication_reg_req_msg_v01 req={0};
 struct qmi_txn txn={0};
 ipa3_handle_indication_req(&svc,&peer,&txn,&req);
}
static void *event(void *unused){
 callback=true;
 if(CASE("encode-register")) registration();
 if(CASE("encode-reset") && server_ops.net_reset) server_ops.net_reset(&svc);
 if(CASE("encode-bye") && server_ops.bye) server_ops.bye(&svc,peer.sq_node);
 if(CASE("encode-disconnect")) server_ops.del_client(&svc,peer.sq_node,peer.sq_port);
 assert(!locked);
 if(!contended) assert(!sem_post(&rendezvous));
 return NULL;
}
static void ipa3_q6_handshake_complete(bool prior){
 assert(!prior);
 handshakes++;
 if(CASE("during")) registration();
 if(CASE("stop") || CASE("stop-late")) ipa3_qmi_stop_workqueues();
 if(CASE("disconnect") || CASE("unrelated") || CASE("replace")){
  ipa3_a5_svc_disconnect_cb(&svc,peer.sq_node,peer.sq_port+CASE("unrelated"));
  if(CASE("replace")) {peer.sq_port++;registration();}
 }
 if(CASE("old-disconnect") || CASE("old-bye")){
  struct sockaddr_qrtr old=peer;
  if(CASE("old-disconnect")) peer.sq_port++;
  else peer.sq_node++;
  registration();
  if(CASE("old-disconnect")) server_ops.del_client(&svc,old.sq_node,old.sq_port);
  else if(server_ops.bye) server_ops.bye(&svc,old.sq_node);
 }
 if((CASE("bye") || CASE("bye-new") || CASE("other-bye")) && server_ops.bye)
  server_ops.bye(&svc,peer.sq_node+CASE("other-bye"));
 if((CASE("reset") || CASE("reset-new")) && server_ops.net_reset) server_ops.net_reset(&svc);
 if(CASE("redirect")){
  /* Simulate the shared cache write at 16dd05fb:1805 by a different client. */
  struct sockaddr_qrtr other={42,9,888};
  memcpy(&ipa3_qmi_ctx->client_sq,&other,sizeof(other));
 }
}
int main(int argc,char **argv){
 assert(argc==2);
 scenario=argv[1];
 bool late=CASE("late")||CASE("late-fail")||CASE("stop-late");
 response_rc=CASE("response-fail")?-EPIPE:0;
 send_rc=(CASE("worker-fail")||CASE("late-fail"))?-ENOMEM:0;
 init_rc=CASE("init-fail")?-ETIMEDOUT:0;
 if(!late && !CASE("during")) registration();
 ipa3_q6_clnt_svc_arrive(NULL);
 if(launched){
  assert(!pthread_join(rx,NULL));
  assert(!sem_destroy(&rendezvous));
 }
 bool encode=!strncmp(scenario,"encode-",7);
 bool rejoin=CASE("bye-new")||CASE("reset-new");
 bool revoked=CASE("bye")||CASE("reset")||CASE("disconnect");
 bool after=CASE("late-disconnect")||CASE("late-bye")||CASE("late-reset");
 if(CASE("late-disconnect")) server_ops.del_client(&svc,peer.sq_node,peer.sq_port);
 if(CASE("late-bye") && server_ops.bye) server_ops.bye(&svc,peer.sq_node);
 if(CASE("late-reset") && server_ops.net_reset) server_ops.net_reset(&svc);
 int gate_bad=(revoked||rejoin||after) && ipa3_qmi_indication_fin;
 if(encode) gate_bad |= !launched || overtook || ipa3_qmi_indication_fin!=CASE("encode-register");
 if(rejoin) peer.sq_port++;
 if(late || CASE("again") || rejoin) registration();
 gate_bad |= rejoin && !ipa3_qmi_indication_fin;
 int expected=!(init_rc||response_rc||CASE("stop")||CASE("stop-late")||revoked) + CASE("again") + CASE("encode-register");
 int bad=gate_bad || locked || (send_rc && ipa3_qmi_indication_fin!=CASE("worker-fail")) || responses!=1+CASE("encode-register")+CASE("again")+CASE("replace")+rejoin+CASE("old-disconnect")+CASE("old-bye") || init_calls!=1 || handshakes!=(!init_rc) ||
  attempts!=expected || delivered!=(send_rc?0:expected) || wrong || stale ||
  (response_rc && !response_error) || (send_rc && !error_after_failed_send) ||
  false_good || (CASE("stop")&&!workqueues_stopped);
 printf("%s %s gate-error=%d responses=%d init=%d handshake=%d attempts=%d accepted=%d wrong-peer=%d after-stop=%d send-errors-logged=%d false-good=%d response-errors-logged=%d\n",
  scenario,bad?"FAIL":"PASS",gate_bad,responses,init_calls,handshakes,attempts,delivered,
  wrong,stale,error_after_failed_send,false_good,response_error);
 return bad;
}
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', nargs='?', type=Path)
    path = parser.parse_args().source
    baseline = '16dd05fb:drivers612/conn/data/src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c'
    src = path.read_bytes() if path else subprocess.check_output(
        ['git','-C',Path.home()/'git/a52sxq-mainline','show',baseline])
    digest = hashlib.sha256(src).hexdigest()
    print(path or baseline,digest,flush=True)
    if not path and digest != 'ce2a650b3eb518433e9325e02e43babe67930a93dff4b55a81e263e1ede4657f':
        raise ValueError('baseline mismatch')
    def function(name):
        matches = re.findall(r'^(?:static )?void '+name+r'\([^;{}]*\)\s*\{.*?^\}',src.decode(),re.M|re.S)
        if len(matches)!=1:
            raise ValueError(name)
        return matches[0]
    ops, = re.findall(r'^static struct qmi_ops server_ops = \{.*?^\};', src.decode(),re.M|re.S)
    callbacks = [function(name) for name in re.findall(r'\.\w+\s*=\s*(\w+)',ops)]
    tx = int(b'static DEFINE_MUTEX(ipa3_ind_tx_lock);' in src)
    code='\n'.join([f"#define TX {tx}",HEAD,function('ipa3_master_complete') if b'void ipa3_master_complete(' in src else '',function('ipa3_handle_indication_req'),
                    *callbacks,ops,function('ipa3_qmi_stop_workqueues'),function('ipa3_q6_clnt_svc_arrive'),TRIAL])
    failed=[]
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        exe=Path(tmp)/'run'
        subprocess.run(['cc','-pthread','-std=c11','-Wall','-Werror','-Wno-unused-but-set-variable',
                        '-x','c','-','-o',exe],input=code,text=True,check=True,cwd=tmp)
        for case in CASES:
            result=subprocess.run([exe,case],capture_output=True,text=True,cwd=tmp,timeout=5)
            if result.returncode not in (0,1) or not result.stdout.startswith(
                    case+(' FAIL ' if result.returncode else ' PASS ')):
                raise RuntimeError((case,result.returncode,result.stdout,result.stderr))
            print(result.stdout,end='')
            if result.returncode:
                failed.append(case)
    print('TOTAL',len(CASES),'failed',len(failed),*failed)
    return int(bool(failed))

if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('INCOMPLETE',repr(exc),file=sys.stderr)
        sys.exit(2)
