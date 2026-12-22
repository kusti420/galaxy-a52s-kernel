"""Replay batched decoded QMI indications, deferred dispatch and query responses."""
from pathlib import Path
import subprocess, sys, tempfile

f = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/datarmnet/core/dfc_qmi.c'
s = f.read_text()
h = f.with_name('dfc_defs.h').read_text()
q = f.with_name('qmi_rmnet_i.h').read_text()
def extract(sig):
    i = s.index(sig)
    return s[i:s.index('\n}',i)+2]+'\n'
pre = r'''
#include <stddef.h>
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
struct list_head {int x;};
struct work_struct {int x;};
struct qmi_handle {int x;};
struct sockaddr_qrtr {int x;};
struct svc_info {int x;};
struct qmi_txn;
struct qmi_response_type_v01 {int x;};
typedef int spinlock_t;
struct net_device {int id;};
struct qos_info {int qos_lock;};
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
#define kzalloc(n,g) calloc(1,n)
#define kfree free
#define pr_err(...)
#define local_bh_disable()
#define local_bh_enable()
#define spin_lock_irqsave(l,f) ((f)=1)
#define spin_unlock_irqrestore(l,f) assert(f)
#define unlikely(x) (x)
#define trace_dfc_flow_ind(...)
#define trace_dfc_tx_link_status_ind(...)
#define DEFAULT_GRANT 1
'''
pre += ''.join(l+'\n' for l in (q+s).splitlines() if l.startswith(('#define DFC_MAX_BEARERS_V01 ', '#define QMI_DFC_FLOW_STATUS_IND_V01 ', '#define QMI_DFC_TX_LINK_STATUS_IND_V01 ')))
pre += h[h.index('#define DFC_MAX_QOS_ID_V01'):h.index('void dfc_do_burst_flow_control')]
pre += extract('struct dfc_get_flow_status_resp_msg_v01 {')+';\n'+extract('struct dfc_svc_ind {')+';\n'
pre += r'''
static struct dfc_svc_ind *pending;
#define list_add_tail(l,h) (pending=container_of(l,struct dfc_svc_ind,list))
#define list_first_entry_or_null(...) pending
#define list_del(l) (pending=NULL)
#define queue_work(w,p) assert(pending)
static int depth, lock, missing, no_qos, mode, seen, calls;
static struct net_device devs[32];
static struct qos_info qos;
#define rcu_read_lock() assert(++depth==1)
#define rcu_read_unlock() assert(--depth==0)
#define spin_lock_bh(l) assert(++lock==1)
#define spin_unlock_bh(l) assert(--lock==0)
static struct net_device *rmnet_get_rmnet_dev(void *p,u8 id){
    assert(depth==1 && !lock && id>0 && id<=16);
    devs[id].id=id;
    return id==missing ? NULL : devs+id;
}
#define rmnet_get_qos_pt(d) ((d)->id==no_qos ? NULL : &qos)
#define qmi_rmnet_ignore_grant(p) false
#define qmi_rmnet_set_dl_msg_active(p)
static void record(struct net_device *d,int m,int id){
    assert(depth==1 && lock==1 && mode==m && d->id==id && !(seen&(1<<id)));
    seen|=1<<id;
    calls++;
}
#define dfc_update_fc_map(d,q,a,r,f,b) record(d,b,(f)->mux_id)
#define dfc_all_bearer_flow_ctl(d,q,a,r,f) record(d,0,(f)->mux_id)
#define dfc_update_tx_link_status(d,q,t,b) record(d,2+(t),(b)->mux_id)
static struct dfc_get_flow_status_resp_msg_v01 response;
#define dfc_get_flow_status_req(h,s,r) (*(r)=response,0)
'''
body = ''.join(extract(sig) for sig in ('void dfc_do_burst_flow_control(', 'void dfc_handle_tx_link_status_ind(', 'static void dfc_qmi_ind_work(', 'static void dfc_clnt_ind_cb(', 'static void dfc_tx_link_status_ind_cb(', 'void dfc_qmi_query_flow('))
main = r'''
int main(void){
    struct dfc_qmi_data dfc={0};
    int bad=0;
    for(mode=0;mode<4;mode++){
        int hits=0, controls=0, fp=0, faults=0;
        for(int n=1;n<=DFC_MAX_BEARERS_V01;n++)
        for(int k=-n;k<=n;k++){
            struct dfc_flow_status_ind_msg_v01 f={.flow_status_valid=1,.flow_status_len=n};
            struct dfc_tx_link_status_ind_msg_v01 t={.bearer_info_valid=1,.bearer_info_len=n,.tx_status=mode==3};
            int want=0;
            seen=calls=missing=no_qos=0;
            for(int i=1;i<=n;i++){
                f.flow_status[i-1].mux_id=t.bearer_info[i-1].mux_id=i;
                f.flow_status[i-1].num_bytes=1024;
                f.flow_status[i-1].bearer_id=(mode==0 && i%2==0)?255:1;
                if(i!=abs(k)) want|=1<<i;
            }
            if(mode==0) dfc_clnt_ind_cb(&dfc.handle,NULL,NULL,&f);
            if(mode>=2) dfc_tx_link_status_ind_cb(&dfc.handle,NULL,NULL,&t);
            /* Endpoint disappears after indication but before worker lookup. */
            if(k>0) missing=k;
            if(k<0) no_qos=-k;
            if(mode==1){
                response.flow_status_valid=1;
                response.flow_status_len=n;
                memcpy(response.flow_status,f.flow_status,sizeof(f.flow_status));
                dfc_qmi_query_flow(&dfc);
            } else {
                assert(pending);
                dfc_qmi_ind_work(&dfc.qmi_ind_work);
            }
            assert(!pending && !lock && !depth);
            int err=seen!=want || calls!=n-(k!=0);
            if(k>0 && k<n){faults++;hits+=err;}
            else {controls++;fp+=err;}
            if(k==1 && n==2) printf("mode=%d first missing: dispatched=%d expected=1\n",mode,calls);
            bad+=err;
        }
        printf("mode=%d dropped=%d/%d controls_failed=%d/%d\n",mode,hits,faults,fp,controls);
    }
    printf("failures=%d\n",bad);
    return !!bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    exe = Path(d)/'mux'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-','-o',exe],input=pre+body+main,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
