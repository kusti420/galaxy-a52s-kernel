"""Fault inject WPSS payload and event allocation using production notifier code."""
import pathlib, subprocess, sys, tempfile
exec(pathlib.Path(__file__).with_name('slot_test.py').read_text().split("with tempfile.TemporaryDirectory")[0])
def fn(heading):
 a=c.index(heading)
 return c[a:c.index('\n}',a)+2]
src=src.split('int main(void)')[0].replace('struct icnss_priv {','''struct icnss_priv {
 bool wpss_supported,notif_crashed,wpss_self_recovery_enabled,is_ssr,force_err_fatal,early_crash_ind,allow_recursive_recovery;
 struct {int wlan_en_gpio;} pinctrl_info;
 int recovery_timer, fw_ready_timeout_work;
''').replace('int pm_suspend_err,','struct {int root_pd_crash,root_pd_shutdown;} recovery; int pm_suspend_err,')
src+=r'''
#include <stdlib.h>
enum {ICNSS_WLFW_EXISTS=128, ICNSS_SMP2P_OUT_SOC_WAKE=SOC, QCOM_SSR_BEFORE_SHUTDOWN=1, QCOM_SSR_AFTER_SHUTDOWN, NOTIFY_OK};
struct notifier_block { struct icnss_priv *p; };
struct icnss_event_pd_service_down_data {bool crashed;};
struct icnss_uevent_fw_down_data {bool crashed;};
struct qcom_ssr_notify_data {bool crashed;};
#define container_of(n,t,f) ((n)->p)
#define icnss_ignore_fw_timeout(...)
#define icnss_send_hang_event_data(...)
#define icnss_pr_dbg(...)
#define icnss_fatal_err(...)
#define icnss_fw_crashed(...)
#define icnss_msa0_ramdump(...)
#define gpio_get_value(x) 0
#define icnss_select_pinctrl_state(...) 0
#define icnss_timer_delete(...)
#define icnss_update_shutdown_state_to_fw(...)
#define icnss_call_driver_uevent(p,t,d) ((void)(d))
#define notifier_from_errno(x) (x)
#define mod_timer(t,when) (*(t)=1)
/* both wait for a running handler, which may take the slot lock */
#define timer_delete_sync(t) (assert(!locked), *(t)=0)
#define cancel_work_sync(w) (assert(!locked), *(w)=0)
static int fault;
static void *live;
#define kzalloc(n,g) (live=fault==1?NULL:calloc(1,n))
#define kfree(p) do {free(p);live=NULL;} while(0)
#define icnss_driver_event_post(p,t,f,d) (fault==2?-ENOMEM:icnss_driver_event_pd_service_down(p,d))
''' +fn('static int icnss_driver_event_pd_service_down(')+'\n'+fn('static int icnss_wpss_notifier_nb(')+r'''
int main(void){
 int bad=0, leaks=0;
 for(fault=0;fault<=2;fault++)for(int early=0;early<2;early++)for(int opt=0;opt<2;opt++){
 unsigned slot=0,ep=0,soc=0;
 struct icnss_priv p={.smp2p_info={{0,&slot},{0,&ep},{0,&soc}},.state=ICNSS_FW_READY|ICNSS_WLFW_EXISTS,.wpss_supported=true,.device_id=WCN6750_DEVICE_ID,.early_crash_ind=early};
 struct notifier_block nb={&p};
 struct qcom_ssr_notify_data notif={true};
 assert(!send(ICNSS_TRIGGER_SSR));
 assert(send(ICNSS_POWER_SAVE_ENTER)==-EBUSY);
 p.recovery_timer=p.fw_ready_timeout_work=2;	/* left by the previous restart */
 icnss_wpss_notifier_nb(&nb,QCOM_SSR_BEFORE_SHUTDOWN,&notif);
 assert(p.state&ICNSS_FW_DOWN);
 assert(p.recovery_timer==(fault!=1) && !p.fw_ready_timeout_work);
 icnss_wpss_notifier_nb(&nb,QCOM_SSR_AFTER_SHUTDOWN,&notif);
 assert(send(ICNSS_POWER_SAVE_ENTER)<0);
 if(live){leaks++;printf("leaked event payload\n");free(live);live=NULL;}
 p.state=ICNSS_FW_READY|ICNSS_WLFW_EXISTS;
 int rc=send(opt?ICNSS_TRIGGER_SSR:ICNSS_POWER_SAVE_ENTER);
 printf("failure=%d early=%d new_ssr=%d rc=%d\n",fault,early,opt,rc);
 if(rc)bad++;
 }
 printf("blocked %d/12 leaked %d\n",bad,leaks);
 return bad || leaks;
}
'''
with tempfile.TemporaryDirectory(dir='.') as tmp:
    exe = str(pathlib.Path(tmp)/'down')
    subprocess.run(['cc','-Werror','-x','c','-o',exe,'-'],input=src,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
