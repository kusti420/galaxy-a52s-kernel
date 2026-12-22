"""Replay actual IPA worker, send, stop and peer callbacks using the test-q6 scaffold.
Run from drivers612/conn/data. .81 CLO donor 46f13428ae2d
drivers/soc/qcom/qmi_interface.c 450-480,570-600,803-832
net/qrtr/af_qrtr.c 1979-2018,2174-2200
Only ENETRESET replaces the socket. DEL/NEW keep the old connected peer.
Stage 0 control, 1 replacement at txn init, 2 at encode, 3 after submission,
4 stop before admission, 5 stop at encode. Post-submit readiness is observed,
not checked. A queued send to an obsolete remote port can time out.
"""
from pathlib import Path
import runpy,re,subprocess
d=runpy.run_path('test-q6.py')
import argparse,hashlib
args=argparse.ArgumentParser()
args.add_argument('source',type=Path,nargs='?',default='src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c')
a=args.parse_args()
src=a.source.read_text()
print(a.source,hashlib.sha256(src.encode()).hexdigest(),flush=True)
import tempfile
def fn(n):
 return re.findall(r'^(?:static )?(?:void|int) ipa3_'+n+r'\([^{};]*\)\s*\{.*?^\}',src,re.M|re.S)[0]
h=d['HEAD'].replace('sq_port,sq_family','sq_port,sq_family,sq_node')
h+=r"""
#define QMI_SEND_REQ_TIMEOUT_MS 5000
struct qmi_service {int node,port;};
int connected,kind,deferred,blocked,deferrals,bad_order,bad_submit,cancels;
static int in_shutdown, in_discovery;
#undef mutex_lock
#define mutex_lock(l) do { \
 assert(!*(l) && locked<3); \
 if((l)==&ipa3_peer_lock) {assert(!ipa3_ind_lock && !client.sock_lock && !in_shutdown);} \
 if((l)==&ipa3_ind_lock && in_discovery && !ipa3_peer_lock) bad_order++; \
 if((l)==&ipa3_qmi_lock) assert(locked==0); \
 held[locked++]=(l); *(l)=1; \
}while(0)
static int connect_peer(void){
 bad_order+=locked!=2 || held[0]!=&client.sock_lock || held[1]!=&ipa3_ind_lock;
 connected=qctx.server_sq.sq_port;
 return connect_rc;
}
#undef kernel_connect
#define kernel_connect(...) connect_peer()
int pending,stage,inject,sent,socket_id,port,stale;
#define queue_delayed_work(...) (pending=1)
#define cancel_delayed_work(...) (pending=0)
"""
for n in ['q6_clnt_svc_event_notify_svc_new','q6_clnt_svc_event_notify_svc_exit','q6_clnt_svc_event_notify_net_reset','qmi_stop_workqueues','master_complete','check_qmi_response']:
 h+=fn(n)+'\n'
h+=r"""
#define QMI_SEND_REQ_TIMEOUT_MS 5000
struct qmi_service old={1,8},fresh={1,9};
#define NEW(s) ipa3_q6_clnt_svc_event_notify_svc_new(&client,&s)
static void complete(int i){
 if(i==4 || i==5){in_shutdown=1;ipa3_qmi_stop_workqueues();in_shutdown=0;return;}
 in_discovery=1;
 ipa3_q6_clnt_svc_event_notify_svc_exit(&client,&old);
 if(kind==0){
  ipa3_q6_clnt_svc_event_notify_net_reset(&client);
  mutex_lock(&client.sock_lock);
  client.sock=2;
  mutex_unlock(&client.sock_lock);
 }
 NEW(fresh);in_discovery=0;
}
static void dispatch(int i){
 if (stage!=i || inject++)return;
 assert(ipa3_qmi_lock && !client.sock_lock);
 if(kind==0 && i<4){
  mutex_lock(&client.sock_lock);
  client.sock=0;connected=0;
  mutex_unlock(&client.sock_lock);
 }
 if(ipa3_ind_lock || (i<4 && ipa3_peer_lock)){deferred=i;deferrals++;return;}
 complete(i);
}
static int flush_event(void){
 if(deferred){assert(!ipa3_ind_lock && !ipa3_peer_lock);complete(deferred);deferred=0;}
 return 0;
}
#undef qmi_txn_init
#define qmi_txn_init(a,b,c,d) ((void)(b),attempts++,dispatch(1),dispatch(4),0)
#undef qmi_send_request
#define qmi_send_request(h,p,...) submit(p)
static int submit(struct sockaddr_qrtr *peer){
 bad_submit+=locked!=2 || held[0]!=&ipa3_qmi_lock || held[1]!=&ipa3_peer_lock;
 dispatch(2);dispatch(5);
 mutex_lock(&client.sock_lock);
 socket_id=client.sock;
 if(!client.sock){blocked++;mutex_unlock(&client.sock_lock);return -EPIPE;}
 if(!peer && !connected){mutex_unlock(&client.sock_lock);return -ENOTCONN;}
 port=peer?peer->sq_port:connected;
 sent++;if(stage==2 && port==8 && !deferred)transport=-ETIMEDOUT;
 stale+=port!=qctx.server_sq.sq_port;
 mutex_unlock(&client.sock_lock);
 return 0;
}
#undef qmi_txn_cancel
#define qmi_txn_cancel(...) do{assert(!ipa3_ind_lock); cancels++;}while(0)
#undef qmi_txn_wait
#define qmi_txn_wait(a,b) (assert(locked==1 && ipa3_qmi_lock),flush_event(),dispatch(3),mock_wait(resp))
"""
h+=fn('qmi_send_req_wait')+'\n'+d['INIT']+fn('qmi_init_modem_send_sync_msg').split('resp_desc.ei_array = ipa3_init_modem_driver_resp_msg_data_v01_ei;')[1]+'\n'+fn('q6_clnt_svc_arrive')+'\n'
h+=r"""
int main(void){
 int fail=0;
 for(kind=0;kind<=1;kind++) for(stage=0;stage<6;stage++){
  ipa_q6_clnt=ipa3_svc_handle=&client;
  send_qmi_init_q6=1; client.sock=1; ipa3_init_unconfirmed=false;
  transport=12;
  cancels=bad_order=bad_submit=blocked=deferrals=inject=sent=socket_id=port=stale=handshake=workqueues_stopped=ipa3_qmi_modem_init_fin=0;
  in_discovery=1;NEW(old);in_discovery=0;
  while(pending){ pending=0; ipa3_q6_clnt_svc_arrive(NULL);assert(!locked); flush_event(); }
  fail+=bad_order+bad_submit;
  printf("bad_order=%d unlocked=%d cancels=%d %s blocked=%d deferred=%d stage=%d sent=%d socket=%d port=%d active=%d ready=%d unconfirmed=%d stopped=%d stale=%d\n",bad_order,bad_submit,cancels,kind?"DEL_NEW":"RESET",blocked,deferrals,stage,sent,socket_id,port,qctx.server_sq.sq_port,handshake,ipa3_init_unconfirmed,workqueues_stopped,stale);
  if(stage==2){
   fail+=stale || sent!=1 || deferrals!=1;
   if(kind==0) fail+=blocked!=1 || cancels!=1 || port!=9 || socket_id!=2 || handshake!=1;
   else fail+=blocked || cancels || port!=8 || socket_id!=1;
  }
  if (stage==0 || stage==1) assert(!stale && sent==1 && handshake==1 && port==(stage==0?8:9));
  if (stage==4) assert(!sent && workqueues_stopped);
  if (stage==5) fail+=stale || deferrals || !workqueues_stopped || handshake || ipa3_qmi_modem_init_fin;
 }
 printf("12 interleavings, %d contract violations\n",fail);
 return fail!=0;
}
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
 exe=Path(tmp)/'run'
 subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=h,text=True,check=True)
 raise SystemExit(subprocess.run([exe],timeout=5).returncode)
