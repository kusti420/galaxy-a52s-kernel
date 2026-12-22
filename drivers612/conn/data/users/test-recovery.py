#!/usr/bin/env python3
"""Replay cold INIT failures, duplicates and repeat MPSS restarts against IPA C.
Usage: fair-run 1 1 python3 -B test-recovery.py IPA_V3 [--rmnet OTHER_C] [--fd FD_C]
Return 1 for mismatches, 2 for incomplete tests. No kernel build required.
Harness stubs adapted from test-q6.py and users/proxy-test.py. Compile
the actual handlers separately and connect them through the production ABI.
Transport, probe, allocation, clocks and message delivery are simulated.
Modes 0..6: success, timeout, reject, allocation failure, missing result,
shutdown while waiting for reply, no discovery. Mode 7 carries warm,
probe step (0 success, 1 SMEM, 2 ioctl, 3 alloc, 4 Q6 PM, 5 netdev PM,
6 registration, 7 concurrent shutdown, 8 TETH PM failure,
9 shutdown during cdev_add, 10 shutdown during netdev PM failure), platform and 0. Warm means an earlier
successful cold INIT. Interrupt triggers a shutdown during stats recovery.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

QMI = r'''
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
void ipa3_q6_handshake_complete(bool);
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
void stop_now(void);
int late;
static int mock_wait(struct reply *r) {
 assert(!ipa3_ind_tx_lock);
 if(late)stop_now();
 if(transport>=0 && explicit_reject!=2)r->resp.result=explicit_reject;
 return transport;
}

#define cancel_delayed_work(...) ((void)0)
'''
INIT = r'''
static int ipa3_qmi_init_modem_send_sync_msg(void){
 int rc;
 struct reply resp={0}; int req=0; struct ipa_msg_desc req_desc={0x21},resp_desc={0};
'''
RMNET = r'''
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#define DEFINE_MUTEX(n) int n
static bool during;
static void event(unsigned long code);
#include <stdatomic.h>
#define atomic_t atomic_int
#define ATOMIC_INIT(x) (x)
#define atomic_set atomic_store
#define atomic_read atomic_load
#define atomic_xchg atomic_exchange
#define LINUX_VERSION_CODE 612
#define KERNEL_VERSION(a,b,c) 514
enum {QCOM_SSR_BEFORE_SHUTDOWN, QCOM_SSR_AFTER_SHUTDOWN,
      QCOM_SSR_BEFORE_POWERUP, QCOM_SSR_AFTER_POWERUP, NOTIFY_DONE};
struct notifier_block;
struct qcom_ssr_notify_data {bool crashed;};
static struct {bool ipa_rmnet_ssr; int metered_mux_id;} ipa3_rmnet_ctx={true};
struct ipa3_wwan_private {void *net; atomic_t outstanding_pkts; int napi;};
static struct ipa3_wwan_private priv;
static struct { bool ipa_rmnet_ssr,ipa_advertise_sg_support,ipa_napi_enable; }
 ipa3_rmnet_res={.ipa_rmnet_ssr=true,.ipa_napi_enable=true};
#define napi_enable(p) assert((p)==&priv.napi && (*p)++==0)
#define napi_disable(p) assert((p)==&priv.napi && (*p)--==1)
#define unregister_netdev(dev) assert(!priv.napi)
struct ipa3_rmnet_mux_val {int dummy;};
struct ipa_sys_connect_params {int dummy;};
static struct {bool wan_resources;unsigned q6_pm_hdl,q6_teth_pm_hdl;atomic_t is_initialized,is_ssr,ap_suspend; bool ipa_config_is_apq,pipes_closing; int pipe_handle_guard;
 struct ipa3_wwan_private *wwan_priv;
 struct ipa_sys_connect_params apps_to_ipa_ep_cfg,ipa_to_apps_ep_cfg;
 int num_q6_rules,old_num_q6_rules,rmnet_index,egress_set,a7_ul_flt_set;
 int ipa_mhi_aggr_formet_set,ingress_eps_mask,wan_rt_table_setup;
 struct ipa3_rmnet_mux_val mux_channel[1];} wan,*rmnet_ipa3_ctx=&wan;
static struct {bool ipa_mhi_proxy,ipa_config_is_mhi,ipa_wdi_opt_dpath,
 q6_proxy_clk_vote_valid; int q6_proxy_clk_vote_cnt, q6_proxy_clk_vote_mutex;} ctx,*ipa3_ctx=&ctx;
static int active,ready,stats;
static bool up,loaded=true;
#define IPA_ACTIVE_CLIENTS_INC_SPECIAL(x) (++active)
#define IPA_ACTIVE_CLIENTS_DEC_SPECIAL(x) (--active)
#define ipa3_uc_loaded_check() loaded
#define IPA_NETDEV() wan.wwan_priv
#define ipa3_ctx_get_type(x) 4
#define IPA_HW_v4_0 4
#define ipa3_ctx_get_flag(x) 0
#define ipa_wdi_opt_dpath_ctrl_enabled(x) 0
#define platform_driver_register(d) wwan_register_driver()
#define platform_driver_unregister(d) wwan_unregister_driver()
#define wwan_unregister_driver() (wan.is_initialized=0)
/* Model successful probe clearing is_ssr before the async QMI reply. */
#define wwan_register_driver() do {wan.is_initialized=1;wan.is_ssr=0;wan.wwan_priv=&priv;priv.napi=1;} while(0)
#define ipa3_set_modem_up(x) (up=(x))
int down;
#include <string.h>
#include <stdlib.h>
struct ipa_get_apn_data_stats_req_msg_v01 {int mux_id_list_valid, mux_id_list_len, mux_id_list[1];};
struct ipa_get_apn_data_stats_resp_msg_v01 {int dummy;};
struct ipa_msg_meta {int msg_type, msg_len;};
#define IPA_TETHERING_STATS_UPDATE_NETWORK_STATS 1
#define IPA_TETHERING_STATS_UPDATE_STATS 2
#define QMI_IPA_STATS_TYPE_PIPE_V01 3
struct ipa_get_data_stats_req_msg_v01 {int ipa_stats_type;};
struct ipa_get_data_stats_resp_msg_v01 {int dummy;};
#define ipa3_qmi_get_data_stats(req,resp) answer()
static int owned, waits, rc_stats;
#define kzalloc(size,flag) (owned++,calloc(1,size))
#define kfree(ptr) do {assert(owned--==1);free(ptr);}while(0)
static int answer(void) {
 waits++;
 if(during) event(QCOM_SSR_BEFORE_SHUTDOWN);
 return rc_stats;
}
#define ipa3_qmi_get_network_stats(req,resp) answer()
static int deliver(void *ptr) {stats++; kfree(ptr); return 0;}
enum {IPA_SSR_AFTER_POWERUP=8, IPA_SSR_BEFORE_SHUTDOWN};
#define ipa_send_msg(meta,ptr,fn) ((meta)->msg_type==8? (++ready,0):(meta)->msg_type==9?(++down,0):deliver(ptr))

void ipa3_qmi_stop_workqueues(void);
#define mutex_lock(x) assert(!(*(x))++)
#define mutex_unlock(x) assert((*(x))--==1)
'''
STUBS = """IPAWANINFO IPAWANERR IPAWANERR_RL IPAWANDBG IPAWANDBG_LOW IPADBG
ipa3_handle_modem_minidump ipa3_q6_pre_shutdown_cleanup
netif_device_detach
ipa_stop_polling_stats imp_handle_modem_shutdown ipa3_q6_post_shutdown_cleanup
ipa3_odl_pipe_cleanup_from_ssr ipa3_wwan_deregister_netdev_pm_client
free_netdev ipa3_client_prod_post_shutdown_cleanup ipa3_qmi_service_exit
ipa3_q6_pre_powerup_cleanup ipa3_reset_freeze_vote ipa3_odl_pipe_open_from_ssr
imp_handle_modem_ready ipa_send_mhi_endp_ind_to_modem ipa3_setup_wlan_ctrl_ready_req"""

QMI_TRIAL = r'''
void attempt(int mode) {
 ipa3_svc_handle=ipa_q6_clnt=&client;
 ipa3_qmi_service_init(0);
 struct sockaddr_qrtr sq={.sq_port=20};
 mutex_lock(&ipa3_ind_tx_lock);
 ipa3_master_complete(&client,&sq);
 mutex_unlock(&ipa3_ind_tx_lock);
 indicated=attempts=0;
 transport=mode==1?-ETIMEDOUT:mode==3?-ENOMEM:0;
 explicit_reject=mode==2?1:mode==4?2:0;
 late=mode==5;
 if(mode==6) return;
 ipa3_q6_clnt_svc_arrive(NULL);
 assert(!locked && !panic && ipa3_qmi_modem_init_fin==!mode && attempts==1);
 /* Duplicate discovery must neither repeat success nor replay ambiguous INIT.
  * Allocation failure before send is safely retryable. */
 if(!mode || mode==1 || mode==2 || mode==4) {
  transport=explicit_reject=0;
  ipa3_q6_clnt_svc_arrive(NULL);
  assert(!locked && !panic && ipa3_qmi_modem_init_fin==!mode && attempts==1);
 }
 assert(indicated==(!mode && !workqueues_stopped));
}
void retry(void) {
 transport=0;
 ipa3_q6_clnt_svc_arrive(NULL);
 assert(!locked && !panic && ipa3_qmi_modem_init_fin && attempts==2 && indicated==1);
}
'''

RESOURCES = r'''
#include <errno.h>
#define smp_store_release(ptr,val) (*(ptr)=(val))
#define IPAERR_BOOTUP(...) ((void)0)
#define IPADBG_BOOTUP(...) ((void)0)
static int stage,platform,reg,ioctl_live,started,early,queued;
static int clients,detaches,partial;
static unsigned int device;
static struct device {int n;} *class;
#define MKDEV(...) 1
#define MAJOR(...) 1
#define alloc_chrdev_region(...) (stage==2?-EIO:0)
#define class_create(...) ((void*)1)
#define IS_ERR(x) (!(x))
#define device_create(...) ((void*)1)
#define cdev_init(...) ((void)0)
#define cdev_add(...) create_fd()
#define cdev_del(...) do{assert(ioctl_live);ioctl_live=0;}while(0)
#define device_destroy(...) ((void)0)
#define class_destroy(...) ((void)0)
#define unregister_chrdev_region(...) ((void)0)
#define enabled ipa3_process_ioctl
void stop_now(void);
void ipa3_wan_ioctl_stop_qmi_messages(void);
static int create_fd(void);
#define IPA_PM_GROUP_MODEM 1
struct ipa_pm_register_params { const char *name; int group,skip_clk_vote; };
static int ipa_pm_register(struct ipa_pm_register_params *p,unsigned *h) {
 int id = !strcmp(p->name,"EMB MODEM")?1:2;
 if(stage==(id==1?4:8))return -EIO;
 assert(!(clients&id));
 *h=id;
 clients|=id;
 return 0;
}
#define ipa_pm_deactivate_sync(h) assert(clients&(h))
#define ipa_pm_deregister(h) do{assert(clients&(h));clients&=~(h);}while(0)
#undef netif_device_detach
#define netif_device_detach(dev) do{detaches++;partial+=!reg;}while(0)
'''
RESOURCE_CHECK = r'''
static int create_fd(void) {
 assert(!ioctl_live);
 if(stage==9) stop_now();
 ioctl_live=1;
 early+=!!enabled;
 return 0;
}
#undef ipa3_wwan_register_netdev_pm_client
static int ipa3_wwan_register_netdev_pm_client(struct net_device *dev) {
 early+=!!enabled;
 if(stage==10)stop_now();
 return (stage==5 || stage==10)?-EIO:0;
}
#define rmnet_ipa_debugfs_remove() ((void)0)
#define ipa3_qmi_cleanup() ((void)0)
#define mutex_destroy(...) ((void)0)
#undef kfree
#define kfree(...) ((void)0)
'''

PROBE = r'''
#include <errno.h>
struct platform_device;
struct net_device { int hw_features,gso_max_size; } net;
static struct { int ep_type,status; } ingress_pipe_status[1],egress_pipe_status[1];
void attempt(int);
#define IPAERR_BOOTUP(...) ((void)0)
#define IPADBG_BOOTUP(...) ((void)0)
#define pr_info(...) ((void)0)
#define ipa_is_ready() 1
#define ipa_register_ipa_ready_cb(...) (-EEXIST)
#define ipa_get_ep_mapping(...) 0
#define get_ipa_rmnet_dts_configuration(...) 0
#define ipa3_is_apq() 0
#define ipa3_init_q6_smem() (stage==1?-EIO:0)
#define IPA_AP_INGRESS_NONE 0
#define MAX_NUM_OF_MUX_CHANNEL 1
#define IPA_PLAT_TYPE_MSM 1
#define IPA_PLAT_TYPE_APQ 2
#define PLATFORM_TYPE 1
#define IPA_HW_TYPE 2
#undef ipa3_ctx_get_type
#define ipa3_ctx_get_type(x) ((x)==PLATFORM_TYPE?platform:4)
#define IPA_MHI_EN 1
#undef ipa3_ctx_get_flag
#define ipa3_ctx_get_flag(x) (platform==3)
#define QMI_IPA_PLATFORM_TYPE_MSM_ANDROID_V01 1
#define QMI_IPA_PLATFORM_TYPE_LE_MHI_V01 3
#define QMI_IPA_PLATFORM_TYPE_LE_V01 4
#define alloc_netdev_mqs(...) (stage==3?NULL:&net)
#define netdev_priv(...) (&priv)
#define spin_lock_init(...) ((void)0)
#define init_completion(...) ((void)0)
#define NETIF_F_SG 1
#define ipa3_is_ulso_supported() 0
#define NETIF_F_GSO_UDP_L4 2
#define NETIF_F_ALL_TSO 4
#define RMNET_IPA_ULSO_SIZE_LIMIT 10
#define netif_napi_add(...) ((void)0)
#define netif_napi_del(...) ((void)0)
#define IPA_HW_v4_5 5
#define NETIF_F_GRO_HW 4
#define NETIF_F_RXCSUM 8
#define NETIF_F_IP_CSUM 16
#define NETIF_F_IPV6_CSUM 32
#define ipa3_update_ssr_state(...) ((void)0)
#define RMNET_INGRESS_MAX 1
#define RMNET_EGRESS_MAX 1
static int register_netdev(struct net_device *dev) {
 assert(priv.napi==1);
 if(stage==6)return -EIO;
 reg=1;
 if(stage==7) {
  /* Shutdown wins the publication lock just before probe commits. */
  ipa3_qmi_stop_workqueues();
  ipa3_mpss_down=true;
  ipa3_mpss_generation++;
  wan.is_ssr=1;
  enabled=0;
 }
 return 0;
}
static void ipa3_qmi_service_init(int type) {
 assert(type==(platform==2?1:platform));
 started++;
 early+=!reg || !wan.is_initialized || wan.is_ssr || ipa3_mpss_down;
 if(ipa3_publish_lock) queued++;
 else attempt(0);
}
'''
PROBE_RUN = r'''
static int probe_run(int warm,int step,int plat) {
 stage=step;
 platform=plat;
 if(warm) {
  wwan_register_driver();
  reg=1;
  attempt(0);
  stop_now();
  restart(false);
  reg=detaches=partial=0;
  /* Discard the synthetic netdev before the real probe. */
  priv.napi=0;wan.wwan_priv=NULL;
  wan.is_initialized=0;
  wan.is_ssr=1;
  ioctl_live=1;
  clients=3;wan.q6_pm_hdl=1;wan.q6_teth_pm_hdl=2;wan.wan_resources=true;
 }
 int err=ipa3_wwan_probe(NULL);
 assert(queued<=1 && !ipa3_publish_lock);
 if(queued)attempt(0);
 int success=stage==0;
 int failed=stage!=7&&stage!=9&&!success;
 int mismatch=priv.napi!=!failed || early || (stage==10 && detaches) || partial || clients!=((warm||!failed)?3:0) || started!=success || failed!=(err!=0) ||
  ready!=(warm&&success) || stats!=ready || up!=success ||
  ioctl_live!=(warm||!failed) || enabled!=success ||
  wan.is_initialized!=!failed || wan.is_ssr!=(stage==7||stage==9||stage==10||(warm&&failed));
 /* Follow each failed cold probe through a real SSR and reprobe. */
 if(!mismatch && failed && !warm) {
  if(stage!=10)stop_now();
  restart(false);
  /* Discard the synthetic netdev before the real probe. */
  priv.napi=0;wan.wwan_priv=NULL;wan.is_initialized=0;wan.is_ssr=1;
  stage=0;
  err=ipa3_wwan_probe(NULL);
  if(queued)attempt(0);
  mismatch=err || !enabled || !ioctl_live || clients!=3 || !up || !ready || !wan.is_initialized;
 }
 if(!mismatch && wan.is_initialized) {
  wan.is_ssr=1;
  remove_start();
  mismatch=detaches!=1 || enabled;
 }
 if(!mismatch) {
  wwan_free_context();
  mismatch=ioctl_live || clients;
 }

 if(mismatch)
  printf("probe stage=%d warm=%d platform=%d rc=%d started=%d early=%d up=%d ready=%d stats=%d ioctl=%d enabled=%d ssr=%d clients=%d detach=%d partial=%d\n",
   step,warm,platform,err,started,early,up,ready,stats,ioctl_live,enabled,wan.is_ssr,clients,detaches,partial);
 return mismatch;
}
'''

TRIAL = r'''
static void event(unsigned long code) {
 struct qcom_ssr_notify_data data={true};
 ipa3_lcl_mdm_ssr_notifier_cb(NULL,code,&data);
}
void stop_now(void) {event(QCOM_SSR_BEFORE_SHUTDOWN);}
void attempt(int);
void retry(void);
static int bad;
static void check(int shutdowns, int recoveries, int queries, int published, bool modem) {
 if (down!=shutdowns || ready!=recoveries || stats!=published || waits!=queries ||
     up!=modem || owned || ipa3_publish_lock || (modem && active)) {
  printf("expected DOWN=%d UP=%d stats=%d modem=%d got DOWN=%d UP=%d stats=%d waits=%d modem=%d active=%d\n",
         shutdowns,recoveries,published,modem,down,ready,stats,waits,up,active);
  bad=1;
 }
}
static void abort_boot(void) {
 event(QCOM_SSR_BEFORE_POWERUP);
 event(QCOM_SSR_AFTER_SHUTDOWN); /* no BEFORE_SHUTDOWN on aborted powerup */
 assert(!active);
}
static void restart(bool abort) {
 event(QCOM_SSR_AFTER_SHUTDOWN);
 assert(!active);
 if(abort) abort_boot();
 event(QCOM_SSR_BEFORE_POWERUP);
 event(QCOM_SSR_AFTER_POWERUP);
 assert(wan.is_initialized);
}
''' + PROBE_RUN + r'''
int main(int argc,char **argv) {
 assert(argc==6);
 int mode=atoi(argv[1]),warm=atoi(argv[2]),repeat=atoi(argv[3]);
 int abort=atoi(argv[4]),interrupt=atoi(argv[5]);
 if(mode==7)return probe_run(warm,repeat,abort);
 wwan_register_driver();
 if(abort) abort_boot();
 if(!repeat){
  attempt(mode);
  if(mode==3) retry();
  check(0,0,0,0,true);
  return bad;
 }
 int d=0;
 if(warm) {
  attempt(0);
  check(0,0,0,0,true);
  stop_now();
  d++;
  restart(abort);
 }
 for(int i=0;i<repeat;i++) {
  attempt(mode);
  if(!mode) check(d,d,d,d,true);
  else check(d+(mode==5),0,0,0,false);
  if(mode!=5) stop_now();
  d++;
  /* A handshake arriving after the shutdown publication must be ignored. */
  ipa3_q6_handshake_complete(true);
  check(d,mode?0:d-1,mode?0:d-1,mode?0:d-1,false);
  restart(abort);
 }
 int expected=mode?1:d;
 int queries=expected-(!warm && mode!=0);
 during=interrupt;
 attempt(0);
 if(interrupt && queries) {
  check(d+1,expected,queries,queries-1,false);
  if(bad) return bad;
  restart(abort);
  during=false;
  attempt(0);
  check(d+1,expected+1,queries+1,queries,true);
 } else {
  check(d,expected,queries,queries,true);
  if(bad) return bad;
  if(!warm && mode) {
   ipa3_q6_handshake_complete(false);
   check(d,expected,queries,queries,true);
   /* First real warm handshake must still restore APN usage. */
   stop_now();
   restart(abort);
   during=false;
   attempt(0);
   check(d+1,expected+1,1,1,true);
  }
 }
 return bad;
}
'''


def one(text, pattern):
    hits = re.findall(pattern, text, re.M | re.S)
    if len(hits) != 1:
        raise ValueError(f'{pattern}: expected one match, got {len(hits)}')
    return hits[0]


def function(text, name):
    return one(text, r'^(?:static )?(?:int|void) ' + name + r'\([^;{}]*\)\s*\{.*?^\}')


def read(path):
    data = path.read_bytes()
    print(path, hashlib.sha256(data).hexdigest(), flush=True)
    return data.decode()


def cases():
    for warm in range(2):
        for step in range(11):
            if warm and step in (2, 4, 8, 9):
                continue
            for platform in range(1, 5):
                yield 7, warm, step, platform, 0
    for abort in range(2):
        for mode in (0, 3):
            yield mode, 0, 0, abort, 0
        for mode in range(7):
            for warm in range(2):
                for repeat in (1, 3):
                    for interrupt in range(2):
                        yield mode, warm, repeat, abort, interrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ipa', type=Path)
    parser.add_argument('--rmnet', type=Path)
    parser.add_argument('--fd', type=Path)
    args = parser.parse_args()
    fd = read(args.fd or args.ipa/'rmnet_ipa_fd_ioctl.c')
    q = read(args.ipa/'ipa_qmi_service.c')
    r = read(args.rmnet or args.ipa/'rmnet_ipa.c')
    u = read(args.ipa/'ipa_utils.c')
    tail = function(q, 'ipa3_qmi_init_modem_send_sync_msg').split(
        'resp_desc.ei_array = ipa3_init_modem_driver_resp_msg_data_v01_ei;', 1)[1]
    qc = [QMI, one(q, r'^#define QMI_SEND_REQ_TIMEOUT_MS\s+\d+'),
          *(function(q, name) for name in ('ipa3_qmi_stop_workqueues', 'ipa3_master_complete',
              'ipa3_qmi_service_init', 'ipa3_check_qmi_response', 'ipa3_qmi_send_req_wait')),
          INIT, tail, function(q, 'ipa3_q6_clnt_svc_arrive'), QMI_TRIAL]
    # Exercise unbind through the detach point before actual pipe teardown.
    remove = r.split('static void ipa3_wwan_remove(struct platform_device *pdev)', 1)[1]
    remove = 'static void remove_start(void) {\n' + remove.split('\n{', 1)[1].split('ipa_teardown_pipes();', 1)[0] + '}'
    rc = [RMNET, function(r, 'ipa3_wwan_napi_off'), *(f'#define {stub}(...) ((void)0)' for stub in STUBS.split()),
          one(r, r'^static atomic_t ipa3_ssr_powerup_vote[^;]*;'),
          one(r, r'^static DEFINE_MUTEX\(ipa3_publish_lock\);.*?^static unsigned int ipa3_mpss_generation;'),
          function(u, 'ipa3_proxy_clk_vote'), function(u, 'ipa3_proxy_clk_unvote'),
          RESOURCES, one(fd, r'^static unsigned int ipa3_process_ioctl[^;]*;'),
          *(function(fd, name) for name in ('ipa3_wan_ioctl_init', 'ipa3_wan_ioctl_stop_qmi_messages',
              'ipa3_wan_ioctl_enable_qmi_messages', 'ipa3_wan_ioctl_deinit')),
          *(function(r, name) for name in ('rmnet_ipa_send_ssr_notification',
              'ipa3_lcl_mdm_ssr_notifier_cb', 'rmnet_ipa_get_network_stats_and_update',
              'ipa3_q6_handshake_complete')), PROBE, RESOURCE_CHECK,
          *(function(r, name) for name in ('ipa3_q6_register_pm', 'ipa3_q6_deregister_pm',
              'ipa3_wwan_probe', 'wwan_free_context')), remove, TRIAL]
    schedules = list(cases())
    if len(set(schedules)) != 188:
        raise RuntimeError('missing scenarios')
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        for name, code in [('qmi.c', qc), ('rmnet.c', rc)]:
            (Path(tmp)/name).write_text('\n'.join(code))
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-Wno-unused-but-set-variable', 'qmi.c', 'rmnet.c', '-o', 'run'],
                       cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True)
        failed = 0
        print('mode warm repeat abort interrupt')
        for case in schedules:
            result = subprocess.run(['./run', *map(str, case)], cwd=tmp,
                                    capture_output=True, text=True, timeout=5)
            if result.returncode not in (0, 1) or bool(result.stdout) != bool(result.returncode):
                raise RuntimeError((case, result.returncode, result.stdout, result.stderr))
            failed += result.returncode
            print('FAIL' if result.returncode else 'PASS', *case, result.stdout.rstrip())
        print('TOTAL', len(schedules), 'failed', failed)
        return int(bool(failed))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('INCOMPLETE', repr(exc), file=sys.stderr)
        sys.exit(2)
