#!/usr/bin/env python3
"""Test warm MPSS SSR after unbound platform probe. Usage: probe-ssr.py IPA_V3"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HEAD = r'''
#include <stdbool.h>
#include <stdio.h>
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
static struct {bool ipa_rmnet_ssr;} ipa3_rmnet_ctx={true};
static struct {atomic_t is_initialized,is_ssr; bool ipa_config_is_apq;
 void *wwan_priv;} wan, *rmnet_ipa3_ctx=&wan;
static struct {bool ipa_mhi_proxy,ipa_config_is_mhi,ipa_wdi_opt_dpath,
 q6_proxy_clk_vote_valid; int q6_proxy_clk_vote_cnt;} ctx,*ipa3_ctx=&ctx;
static int active,failures,ready,stats;
static bool up,loaded=true;
#define IPA_ACTIVE_CLIENTS_INC_SPECIAL(x) (++active)
#define IPA_ACTIVE_CLIENTS_DEC_SPECIAL(x) (--active)
#define ipa3_uc_loaded_check() loaded
#define IPA_NETDEV() wan.wwan_priv
#define ipa3_ctx_get_type(x) 4
#define IPA_HW_v4_0 4
#define ipa3_ctx_get_flag(x) 0
#define ipa_wdi_opt_dpath_ctrl_enabled(x) 0
#define ipa3_set_modem_up(x) (up=(x))
#define rmnet_ipa_send_ssr_notification(x) (ready+=(x))
#define rmnet_ipa_get_network_stats_and_update() (++stats)
'''
STUBS = '''IPAWANINFO IPAWANERR IPAWANERR_RL IPAWANDBG IPAWANDBG_LOW IPADBG
mutex_lock mutex_unlock ipa3_handle_modem_minidump ipa3_q6_pre_shutdown_cleanup
netif_device_detach ipa3_qmi_stop_workqueues ipa3_wan_ioctl_stop_qmi_messages
ipa_stop_polling_stats imp_handle_modem_shutdown ipa3_q6_post_shutdown_cleanup
ipa3_odl_pipe_cleanup_from_ssr unregister_netdev ipa3_wwan_deregister_netdev_pm_client
free_netdev ipa3_client_prod_post_shutdown_cleanup ipa3_qmi_service_exit
ipa3_q6_pre_powerup_cleanup ipa3_reset_freeze_vote ipa3_odl_pipe_open_from_ssr
imp_handle_modem_ready ipa_send_mhi_endp_ind_to_modem ipa3_setup_wlan_ctrl_ready_req'''
TEST = r'''
static void event(unsigned long code) {
 struct qcom_ssr_notify_data data={true};
 ipa3_lcl_mdm_ssr_notifier_cb(NULL,code,&data);
}
static void restart(void) {
 event(QCOM_SSR_BEFORE_SHUTDOWN);
 event(QCOM_SSR_AFTER_SHUTDOWN);
 event(QCOM_SSR_BEFORE_POWERUP);
 event(QCOM_SSR_AFTER_POWERUP);
 if(wan.is_initialized) ipa3_q6_handshake_complete(true);
}
static void run(int fault,const char *label) {
 int before=failures;
 regs=unregs=probes=ready=stats=0;
 mode=OK;
 /* ipanetm module registration with device present, initial binding good. */
 if(ipa3_wwan_platform_driver_register() || !ipa_net_initialized ||
    !wan.is_initialized || !registered || !wwan_registered) abort();
 up=true;
 if(fault==ABORT_START) {
  event(QCOM_SSR_BEFORE_POWERUP);
  event(QCOM_SSR_AFTER_SHUTDOWN);
  if(!IPA_NETDEV() || !wan.is_initialized || unregs || !registered || active)
   failures++;
 }
 mode=fault;
 restart();
 bool fail=fault==NO_BIND || fault==REG_ERROR;
 if(registered!=(fault!=REG_ERROR) || registered!=wwan_registered ||
    wan.is_initialized==fail || up==fail || !!IPA_NETDEV()==fail ||
    regs!=2 || unregs!=1 || probes!=2-(fault==REG_ERROR)) failures++;
 printf("first %-12s registered=%d initialized=%d probes=%d ssr=%d\n",
        label,wwan_registered,wan.is_initialized,probes,wan.is_ssr);
 mode=OK;
 restart();
 if(!registered || !wwan_registered || !wan.is_initialized || !IPA_NETDEV() ||
    !up || wan.is_ssr || active || ready!=2-fail || stats!=ready ||
    probes!=3-(fault==REG_ERROR) || regs!=3 || unregs!=2-(fault==REG_ERROR))
  failures++;
 printf("%s %-12s recovery regs=%d unregs=%d probes=%d registered=%d initialized=%d ssr=%d up=%d votes=%d\n",
        before==failures?"PASS":"FAIL",label,regs,unregs,probes,wwan_registered,
        wan.is_initialized,wan.is_ssr,up,active);
 /* Tear down even a stranded test instance before the next case. */
 wwan_unregister_driver();
 if(registered || wwan_registered) abort();
 wan.wwan_priv=NULL;
}
int main(void) {
 run(OK,"healthy");
 run(ABORT_START,"aborted");
 run(REG_ERROR,"reg-error");
 run(NO_BIND,"probe-error");
 return failures!=0;
}
'''
MOCK = r'''
#include <stdlib.h>
static bool registered,ipa_net_initialized;
static int regs,unregs,probes;
static enum {OK,NO_BIND,REG_ERROR,ABORT_START} mode;
static int rmnet_ipa_driver;
static int platform_driver_register(int *driver) {
 if(driver!=&rmnet_ipa_driver || registered) abort();
 regs++;
 if(mode==REG_ERROR) return -12;
 registered=true;
 probes++;
 /* Linux keeps the driver registered on a per-device probe error. */
 if(mode!=NO_BIND) {
  wan.is_initialized=1;
  wan.is_ssr=0;
  wan.wwan_priv=&wan;
 }
 return 0;
}
static void platform_driver_unregister(int *driver) {
 if(driver!=&rmnet_ipa_driver || !registered) abort();
 unregs++;
 registered=false;
 wan.is_initialized=0;
}
'''
def function(src, name):
    hits = re.findall(r'^(?:static )?(?:int|void) ' + name +
                      r'\([^;{}]*\)\s*\{.*?^\}', src, re.M | re.S)
    if len(hits) != 1:
        raise ValueError(f'{name}: expected one definition, got {len(hits)}')
    return hits[0]

def main(path):
    rmnet = (path/'rmnet_ipa.c').read_text()
    utils = (path/'ipa_utils.c').read_text()
    code = [HEAD, *(f'#define {stub}(...) ((void)0)' for stub in STUBS.split())]
    code += [MOCK] + re.findall(r'^static (?:atomic_t ipa3_ssr_powerup_vote|unsigned int ipa3_mpss_generation|bool (?:ipa3_mpss_down|ipa3_recovery_pending|wwan_registered))[^;]*;', rmnet, re.M)
    code += [function(rmnet, name) for name in ('wwan_register_driver','wwan_unregister_driver','ipa3_wwan_platform_driver_register')]
    code += [function(utils,'ipa3_proxy_clk_vote'), function(utils,'ipa3_proxy_clk_unvote'),
             function(rmnet,'ipa3_lcl_mdm_ssr_notifier_cb'),
             function(rmnet,'ipa3_q6_handshake_complete'), TEST]
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        exe = Path(tmp)/'proxy'
        subprocess.run(['cc','-std=gnu11','-Wall','-Werror','-x','c','-','-o',exe],
                       input='\n'.join(code), text=True, check=True, env=dict(os.environ,TMPDIR=tmp))
        return subprocess.run([exe],check=False).returncode

if __name__ == '__main__':
    sys.exit(main(Path(sys.argv[1])))
