#!/usr/bin/env python3
"""Compile the live IPA vote, notifier and handshake functions. Usage: proxy-test.py IPA_V3"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HEAD = r'''
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#define DEFINE_MUTEX(n) int n
static bool during, restart;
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
static bool napi_on;
#define ipa3_wwan_napi_off() do {assert(napi_on); napi_on=false;} while(0)
#define unregister_netdev(dev) assert((dev) && !napi_on)
struct notifier_block;
struct qcom_ssr_notify_data {bool crashed;};
static struct {bool ipa_rmnet_ssr; int metered_mux_id;} ipa3_rmnet_ctx={true};
static struct {atomic_t is_initialized,is_ssr; bool ipa_config_is_apq,pipes_closing; int pipe_handle_guard;
 void *wwan_priv;} wan, *rmnet_ipa3_ctx=&wan;
static struct {bool ipa_mhi_proxy,ipa_config_is_mhi,ipa_wdi_opt_dpath,
 q6_proxy_clk_vote_valid; int q6_proxy_clk_vote_cnt, q6_proxy_clk_vote_mutex;} ctx,*ipa3_ctx=&ctx;
static int active,failures,ready,stats,foreign;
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
#define wwan_register_driver() do {wan.is_initialized=1;wan.is_ssr=0;wan.wwan_priv=&wan;napi_on=true;} while(0)
#define ipa3_set_modem_up(x) (up=(x))
#define rmnet_ipa_send_ssr_notification(x) (ready+=(x))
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
 if(restart){
  event(QCOM_SSR_AFTER_SHUTDOWN);
  event(QCOM_SSR_BEFORE_POWERUP);
  event(QCOM_SSR_AFTER_POWERUP);
 }
 return rc_stats;
}
#define ipa3_qmi_get_network_stats(req,resp) answer()
static int deliver(void *ptr) {stats++; kfree(ptr); return 0;}
#define ipa_send_msg(meta,ptr,fn) deliver(ptr)
'''
STUBS = '''IPAWANINFO IPAWANERR IPAWANERR_RL IPAWANDBG IPAWANDBG_LOW IPADBG
mutex_lock mutex_unlock ipa3_handle_modem_minidump ipa3_q6_pre_shutdown_cleanup
netif_device_detach ipa3_qmi_stop_workqueues ipa3_wan_ioctl_stop_qmi_messages
ipa_stop_polling_stats imp_handle_modem_shutdown ipa3_q6_post_shutdown_cleanup
ipa3_odl_pipe_cleanup_from_ssr ipa3_wwan_deregister_netdev_pm_client
free_netdev ipa3_client_prod_post_shutdown_cleanup ipa3_qmi_service_exit
ipa3_q6_pre_powerup_cleanup ipa3_reset_freeze_vote ipa3_odl_pipe_open_from_ssr
imp_handle_modem_ready ipa_send_mhi_endp_ind_to_modem ipa3_setup_wlan_ctrl_ready_req'''
TEST = r'''
static void event(unsigned long code) {
 struct qcom_ssr_notify_data data={true};
 ipa3_lcl_mdm_ssr_notifier_cb(NULL,code,&data);
}
static void check(const char *phase,int expected,int callbacks) {
 expected+=foreign;
 if(active!=expected || ctx.q6_proxy_clk_vote_cnt!=expected ||
    ctx.q6_proxy_clk_vote_valid!=(expected>0) || up!=(callbacks>0) ||
    ready!=callbacks || stats!=callbacks) {
  printf("FAIL %s expected=%d votes=%d active=%d valid=%d up=%d ready=%d stats=%d\n",
    phase,expected,ctx.q6_proxy_clk_vote_cnt,active,ctx.q6_proxy_clk_vote_valid,up,ready,stats);
  failures++;
 }
}
static void run(int missed,bool abort_start,bool late) {
 int before=failures;
 ctx=(typeof(ctx)){0};
 active=ready=stats=0;
 wwan_register_driver();
 if(foreign) ipa3_proxy_clk_vote(false);
 up=true;
 for(int i=0;i<=missed;i++){
  event(QCOM_SSR_BEFORE_SHUTDOWN);
  check("shutting down",1,0);
  if(late && i==missed){
   ipa3_q6_handshake_complete(true);
   check("late callback",1,0);
  }
  event(QCOM_SSR_AFTER_SHUTDOWN);
  check("down",0,0);
  if(abort_start && i==missed){
   event(QCOM_SSR_BEFORE_POWERUP);
   check("starting",1,0);
   event(QCOM_SSR_AFTER_SHUTDOWN);
   check("aborted",0,0);
  }
  event(QCOM_SSR_BEFORE_POWERUP);
  check("powerup",1,0);
  event(QCOM_SSR_AFTER_POWERUP);
  if(!wan.is_initialized || wan.is_ssr || !IPA_NETDEV()) failures++;
  check("awaiting INIT",1,0);
  /* An unconfirmed INIT never calls handshake_complete. */
 }
 ipa3_q6_handshake_complete(true);
 check("recovered",0,1);
 if(foreign) ipa3_proxy_clk_unvote();
 if(active || ctx.q6_proxy_clk_vote_cnt || ctx.q6_proxy_clk_vote_valid) failures++;
 printf("%s warm missed=%d abort=%d late=%d foreign=%d final_votes=%d\n",
        failures==before?"PASS":"FAIL",missed,abort_start,late,foreign,active);
}
int main(void) {
 for(foreign=0;foreign<=1;foreign++){
  run(0,false,false); run(0,true,false); run(1,false,false);
  run(3,false,false); run(2,true,false); run(1,false,true);
 }
 for(rc_stats=0;rc_stats>=-1;rc_stats--){
 int before=failures;
 active=ready=stats=foreign=waits=0;
 ctx=(typeof(ctx)){0};
 wwan_register_driver();
 during=true;
 ipa3_q6_handshake_complete(true);
 if(up || active!=1 || ready!=1 || stats || waits!=1 || owned) failures++;
 printf("%s shutdown during stats up=%d ready=%d stats=%d\n",before==failures?"PASS":"FAIL",up,ready,stats);
 event(QCOM_SSR_AFTER_SHUTDOWN);
 event(QCOM_SSR_BEFORE_POWERUP);
 event(QCOM_SSR_AFTER_POWERUP);
 during=false;
 ipa3_q6_handshake_complete(true);
 assert(!owned && up && !active);
 }
 for(int pipe=0;pipe<2;pipe++)for(int boot=0;boot<2;boot++){
  int before=failures;
  active=stats=ready=waits=rc_stats=0;
  during=true;restart=boot;
  if(pipe) rmnet_ipa_get_stats_and_update();
  else rmnet_ipa_get_network_stats_and_update();
  if(owned || stats || waits!=1 || up) failures++;
  printf("%s stale stats pipe=%d reboot=%d posted=%d\n",before==failures?"PASS":"FAIL",pipe,boot,stats);
  if(!boot) {
   event(QCOM_SSR_AFTER_SHUTDOWN);
   event(QCOM_SSR_BEFORE_POWERUP);
   event(QCOM_SSR_AFTER_POWERUP);
  }
  during=restart=false;
  ipa3_q6_handshake_complete(true);
  rmnet_ipa_get_stats_and_update();
  assert(up && !owned && stats>=2 && !active);
 }
 return failures!=0;
}
'''

def function(src, name):
    hits = re.findall(r'^(?:static )?(?:int|void) ' + name +
                      r'\([^;{}]*\)\s*\{.*?^\}', src, re.M | re.S)
    if len(hits) != 1:
        raise ValueError(f'{name}: expected one definition, got {len(hits)}')
    return hits[0]

def main(path):
    rmnet = (Path(sys.argv[2]) if len(sys.argv)>2 else path/'rmnet_ipa.c').read_text()
    utils = (path/'ipa_utils.c').read_text()
    code = [HEAD, *(f'#define {stub}(...) ((void)0)' for stub in STUBS.split())]
    code += re.findall(r'^static atomic_t ipa3_ssr_powerup_vote\b[^;]*;', rmnet, re.M)
    if 'static DEFINE_MUTEX(ipa3_publish_lock);' in rmnet:
        code += ['static bool ipa3_mpss_down;', 'static DEFINE_MUTEX(ipa3_publish_lock);',
                 '#undef mutex_lock', '#undef mutex_unlock',
                 '#define mutex_lock(x) assert(!(*(x))++)',
                 '#define mutex_unlock(x) assert((*(x))--==1)']
    if 'static bool ipa3_recovery_pending;' in rmnet:
        code.append('static bool ipa3_recovery_pending;')
    if 'static unsigned int ipa3_mpss_generation;' in rmnet:
        code.append('static unsigned int ipa3_mpss_generation;')
    code += [function(utils,'ipa3_proxy_clk_vote'), function(utils,'ipa3_proxy_clk_unvote'),
             function(rmnet,'ipa3_lcl_mdm_ssr_notifier_cb'),
             function(rmnet,'rmnet_ipa_get_network_stats_and_update'),
             function(rmnet,'rmnet_ipa_get_stats_and_update'),
             function(rmnet,'ipa3_q6_handshake_complete'), TEST]
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        exe = Path(tmp)/'proxy'
        subprocess.run(['cc','-std=gnu11','-Wall','-Werror','-x','c','-','-o',exe],
                       input='\n'.join(code), text=True, check=True, env=dict(os.environ,TMPDIR=tmp))
        return subprocess.run([exe],check=False).returncode

if __name__ == '__main__':
    sys.exit(main(Path(sys.argv[1])))
