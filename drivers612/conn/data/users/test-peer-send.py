"""Inject withdrawal, replacement and teardown at transaction creation or send."""
from pathlib import Path
import re, subprocess, sys, tempfile
p = Path('src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c')
src = p.read_text() if len(sys.argv)==1 else subprocess.check_output(
    ['git','show',sys.argv[1]+':drivers612/conn/data/'+str(p)], text=True)
fn, = re.findall(r'^static int ipa3_qmi_send_req_wait\([^;{}]*\)\s*\{.*?^\}',src,re.S|re.M)
code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define IPADBG(...)
#define IPAWANERR(...)
#define AF_QIPCRTR 42
#define QMI_IPA_INIT_MODEM_DRIVER_REQ_V01 33
#define QMI_IPA_INSTALL_FILTER_RULE_EX_REQ_V01 0x37
#define QMI_IPA_INSTALL_UL_FIREWALL_RULES_REQ_V01 0x3a
struct qmi_handle {int id;} q,*ipa_q6_clnt=&q;
struct sockaddr_qrtr {int sq_family,sq_node,sq_port;};
struct {struct sockaddr_qrtr server_sq;} ctx,*ipa3_qmi_ctx=&ctx;
struct ipa_msg_desc {int msg_id;};
struct qmi_txn {int n;};
int ipa3_peer_lock,ipa3_ind_lock,ipa3_qmi_lock,workqueues_stopped;
int ipa3_qmi_indication_fin,ipa3_ind_tx_lock;
unsigned int ipa3_connect_seq,ipa3_server_seq;
bool ipa3_init_unconfirmed;
int mode,sent,cancel,waited;
#define mutex_lock(l) assert(!(*(l))++)
#define mutex_unlock(l) assert((*(l))--==1)
#define qmi_txn_init(h,t,...) begin(t)
#define qmi_send_request(h,p,...) submit(p)
#define qmi_txn_cancel(t) (++cancel)
#define qmi_txn_wait(t,ms) finish()
static int begin(struct qmi_txn *txn){
    assert(ipa3_qmi_lock && !ipa3_ind_lock);
    if(mode==1 || mode==2) ipa3_server_seq++;
    if(mode==1) ctx.server_sq.sq_port=9;
    if(mode==3) ctx.server_sq=(struct sockaddr_qrtr){0};
    if(mode==4 || mode==6) workqueues_stopped=true;
    return 0;
}
static int submit(struct sockaddr_qrtr *peer){
    assert(ipa3_qmi_lock && !ipa3_ind_lock);
    if(mode==5) ctx.server_sq.sq_port=9;
    sent=peer->sq_port;
    return 0;
}
static int finish(void){
    assert(!ipa3_peer_lock);
    assert(ipa3_qmi_lock && !ipa3_ind_lock);
    waited++;
    return 0;
}
"""
trial = r"""
int main(void){
    int failed=0;
    for(mode=0;mode<=6;mode++){
        struct ipa_msg_desc req={mode==6?34:33};
        ctx.server_sq=(struct sockaddr_qrtr){42,7,8};
        sent=-1;
        waited=cancel=workqueues_stopped=ipa3_init_unconfirmed=0;
        ipa3_connect_seq=ipa3_server_seq=1;
        int ret=ipa3_qmi_send_req_wait(&q,&req,NULL,NULL,NULL,100);
        int reject=mode>=1 && mode<=4;
        int good=!ipa3_peer_lock && !ipa3_qmi_lock && !ipa3_ind_lock && cancel==reject &&
          waited==!reject && sent==(reject?-1:8) && ret==(reject?-ENOTCONN:0) &&
          ipa3_init_unconfirmed==(!reject && mode!=6);
        failed+=!good;
        printf("%s %d port=%d wait=%d cancel=%d ret=%d\n",good?"PASS":"FAIL",mode,sent,waited,cancel,ret);
    }
    printf("%d/7 failing\n",failed);
    return failed!=0;
}
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    exe=Path(tmp)/'test'
    subprocess.run(['cc','-Wall','-Werror','-x','c','-','-o',exe],input=code+fn+trial,text=True,check=True)
    sys.exit(subprocess.run([exe],timeout=5).returncode)
