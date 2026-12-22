"""Compile the actual icnss2 send path with a single-word delayed reader."""
import pathlib, subprocess, sys, tempfile
p = pathlib.Path(sys.argv[1])
c = (p/'main.c').read_text()
h = (p/'main.h').read_text()
if len(sys.argv) > 2:
    c = pathlib.Path(sys.argv[2]).read_text()
# The kernel source used to build the .81 modules. Compile rpm_callback
# and the relevant rpm_resume branches rather than approximating the latch.
core = pathlib.Path.home()/'git/a52sxq-mainline/bsp612/kernel-susfs'
rpm = (core/'drivers/base/power/runtime.c').read_text()
assert 'SUBLEVEL = 81\n' in (core/'Makefile').read_text()
qc = p.parents[1]/'qcacld-3.0/core'
hdd = (qc/'hdd/src/wlan_hdd_driver_ops.c').read_text()
pld = (qc/'pld/src/pld_ipci.c').read_text()

def function(source, signature):
    i = source.index(signature)
    return source[i:source.index('\n}', i)+2]+'\n'

resume = function(rpm[rpm.index('static int rpm_callback('):], 'static int rpm_resume(')
guard = resume[resume.index('if (dev->power.runtime_error)'):resume.index('} else if (dev->power.disable_depth')]
failure = resume[resume.index('retval = rpm_callback(callback, dev);'):resume.index('pm_runtime_mark_last_busy(dev);')]
start = c.index('static int ',c.index('static bool icnss_is_smp2p_valid'))
end = c.index('bool icnss_is_low_power(',start)
m = h.index('enum icnss_smp2p_msg_id {')
# The bounded wait for a host SSR reply. test-host-ssr.py replaces this block
# with a clock and a work queue; here only the wake reference is counted.
wait_model = r'''
struct delayed_work { bool pending; };
unsigned int host_ssr_timeout_ms = 10000;
bool host_ssr_test_drop;
int held;
#define READ_ONCE(x) (x)
#define msecs_to_jiffies(x) (x)
#define schedule_delayed_work(w,t) ((w)->pending ? false : ((w)->pending = true))
#define cancel_delayed_work(w) ((w)->pending = false)
#define icnss_pm_stay_awake(p) (assert(locked), held++)
#define icnss_pm_relax(p) (assert(locked && held > 0), held--)
'''
src = h[m:h.index('};',m)+2]+r'''
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <assert.h>
enum smp2p_out_entry { ICNSS_SMP2P_OUT_POWER_SAVE, EP, SOC };
enum { ICNSS_FW_DOWN=1, ICNSS_FW_READY=2, ICNSS_SOC_WAKE_DONE=4 };
struct slot { unsigned short seq; unsigned *smem_state; };
''' + wait_model + r'''
struct device;
struct ops { int (*pm_suspend)(struct device *); int (*runtime_suspend)(struct device *); int (*pm_resume)(struct device *); int (*runtime_resume)(struct device *); };
enum {ICNSS_MAGIC=1,WCN6750_DEVICE_ID,WCN7750_DEVICE_ID,WCN8750_DEVICE_ID,
 WCN6450_DEVICE_ID,ADRASTEA_DEVICE_ID,ICNSS_DRIVER_PROBED=8,
 ICNSS_PD_RESTART=16, ICNSS_MODE_ON=32, ICNSS_PM_SUSPEND=64};
struct icnss_priv { struct ops *ops; int magic,device_id; struct { int pm_suspend_err, pm_suspend, pm_resume_err, pm_resume; } stats; struct slot smp2p_info[3]; int state; bool legacy_ipc_transport, power_slot_ssr, power_slot_reported, host_ssr_awake; struct delayed_work host_ssr_work; };
static int locked, fail, suspended, undone;
struct device { struct icnss_priv *p; struct { int runtime_error, memalloc_noio, status; } power; };
#define ICNSS_SMP2P_OUT_EP_POWER_SAVE EP
#define dev_get_drvdata(d) ((d)->p)
#define set_bit(bit,p) (*(p)|=(bit))
#define icnss_pci_set_suspended(p,v) (suspended=(v))
#define icnss_pr_vdbg(...)
static int success(struct device *d) {return 0;}
static int undo(struct device *d) {assert(!locked); undone++; return 0;}
#define spin_lock_irqsave(l,f) do {(f)=0;assert(!locked);locked=1;}while(0)
#define spin_unlock_irqrestore(l,f) do {assert(locked && !(f)); locked=0;}while(0)
#define icnss_is_smp2p_valid(p,e) (!(p)->smp2p_info[e].smem_state)
#define test_bit(bit,p) (*(p)&(bit))
#define clear_bit(bit,p) (*(p)&=~(bit))
#define reinit_completion(p)
#define ICNSS_ASSERT(x) assert(x)
#define icnss_pr_err(...)
#define icnss_pr_info(...)
#define icnss_pr_smp2p(...)
#define pr_warn_ratelimited(...)
#define wait_for_completion_timeout(a,b) (assert(!locked),1)
#define ICNSS_SMEM_VALUE_MASK 0xffffffffu
#define ICNSS_SMEM_SEQ_NO_POS 16
static int qcom_smem_state_update_bits(unsigned *p, unsigned mask, unsigned value) {
 if(fail)return -EIO;
 *p=(*p&~mask)|value;
 return 0;
}
''' + c[start:end] + c[c.index("static int icnss_pm_suspend("):c.index("static int icnss_pm_suspend_noirq(")] + c[c.index("static int icnss_pm_runtime_suspend("):c.index("static int icnss_pm_runtime_resume(")] + r'''
#define send(msg) icnss_send_smp2p(&p,msg,ICNSS_SMP2P_OUT_POWER_SAVE)
// Runtime PM core owns runtime_error. The slot RESET only changes ICNSS.
// .81 drivers/base/power/runtime.c:428-453, 773-775, 914-921.
#define memalloc_noio_save() 0
#define memalloc_noio_restore(f) ((void)(f))
#define __rpm_callback(cb,dev) cb(dev)
enum { RPM_ACTIVE, RPM_SUSPENDED };
#define __update_runtime_status(dev,s) ((dev)->power.status=(s))
#define pm_runtime_cancel_pending(dev)
#define dev_pm_enable_wake_irq_check(dev,flag)
''' + function(rpm,'static int rpm_callback(') + r'''
static int resume_once(struct device *dev, int (*callback)(struct device *)) {
 int retval;
 ''' + guard + r'''
   return retval;
 }
 ''' + failure.replace("no_callback:", "") + r'''
 }
 return retval;
}

''' + function(c,'int icnss_prevent_l1(') + function(c,'int icnss_exit_power_save(') + function(c,'static int icnss_pm_runtime_resume(') + r'''
// Model PMO transport and error conversion only. The real HDD callback
// decides if recovery skips PMO and which result reaches the PM core.
typedef int QDF_STATUS;
typedef unsigned long qdf_time_t;
enum { DRIVER_MODULES_ENABLED=1, QDF_STATUS_SUCCESS=0 };
struct hdd_context {
 int driver_status;
 struct device *psoc;
 qdf_time_t runtime_resume_start_time_stamp, runtime_suspend_done_time_stamp;
};
static struct hdd_context ctx;
static int recovering, attempts, exit_rc, logged;
#define cds_get_context(x) (&ctx)
#define cds_is_driver_recovering() recovering
#define hdd_is_runtime_pm_enabled(ctx) 1
#define qdf_get_log_timestamp_usecs() 1
static void hdd_debug(const char *msg, ...) {}
#define cds_get_driver_state() 0
#define hdd_err(...) (++logged)
#define policy_mgr_get_connection_count(psoc) 0
#define hdd_bus_bw_compute_timer_try_start(ctx) ((void)0)
static int transport(struct device *dev) {
 attempts++;
 exit_rc=icnss_exit_power_save(dev);
 return exit_rc ? 1 : 0;
}
#define ucfg_pmo_psoc_bus_runtime_resume(psoc,cb) transport(psoc)
enum pld_bus_type { PLD_BUS_TYPE_IPCI };
struct pld_ops { int (*runtime_resume)(struct device *, enum pld_bus_type); };
struct pld_context { struct pld_ops *ops; };
static struct pld_context pld_ctx;
#define pld_get_global_context() (&pld_ctx)
''' + function(hdd,'static int wlan_hdd_runtime_resume(') + function(hdd,'static int wlan_hdd_pld_runtime_resume(') + function(pld,'static int pld_ipci_runtime_resume(') + r'''
static void check_resume(struct device *dev) {
 struct icnss_priv *priv=dev->p;
 struct pld_ops bridge={wlan_hdd_pld_runtime_resume};
 pld_ctx.ops=&bridge;
 ctx.driver_status=DRIVER_MODULES_ENABLED;
 ctx.psoc=dev;
 priv->ops->runtime_resume=pld_ipci_runtime_resume;
 assert(!icnss_send_smp2p(priv,ICNSS_TRIGGER_SSR,ICNSS_SMP2P_OUT_POWER_SAVE));
 recovering=1;
 dev->power.status=RPM_SUSPENDED;
 assert(!resume_once(dev,icnss_pm_runtime_resume));
 assert(!attempts && !dev->power.runtime_error && dev->power.status==RPM_ACTIVE);
 // Race after the recovery check. PMO sees a blocked exit.
 recovering=0;
 dev->power.status=RPM_SUSPENDED;
 assert(!resume_once(dev,icnss_pm_runtime_resume));
 assert(attempts==1 && !dev->power.runtime_error && dev->power.status==RPM_ACTIVE);
 assert(exit_rc==-EBUSY && logged==1);
 // Planted regression in a separate PM instance. Leak the exit errno
 // directly to rpm_callback instead of returning through HDD.
 struct device broken={.p=priv};
 assert(resume_once(&broken,icnss_exit_power_save)==-EBUSY);
 assert(broken.power.runtime_error==-EBUSY && broken.power.status==RPM_SUSPENDED);
 assert(!icnss_send_smp2p(priv,ICNSS_RESET_MSG,ICNSS_SMP2P_OUT_POWER_SAVE));
 assert(resume_once(&broken,icnss_pm_runtime_resume)==-EINVAL && attempts==1);
 dev->power.status=RPM_SUSPENDED;
 assert(!resume_once(dev,icnss_pm_runtime_resume));
 assert(attempts==2 && !exit_rc && !dev->power.runtime_error && dev->power.status==RPM_ACTIVE);
 puts("RPM direct -EBUSY latched across RESET, HDD skip, rejected exit and post-RESET resume passed");
}
int main(void) {
 unsigned slot=0,ep=0,soc=0;
 struct icnss_priv p={.smp2p_info={{0,&slot},{0,&ep},{0,&soc}},.state=ICNSS_FW_READY};
 int pm[]={ICNSS_POWER_SAVE_ENTER, ICNSS_POWER_SAVE_EXIT, ICNSS_PCI_EP_POWER_SAVE_ENTER, ICNSS_PCI_EP_POWER_SAVE_EXIT};
 int bad=0;
 for(unsigned i=0;i<4;i++){
   assert(!send(pm[i]));
   assert(!send(ICNSS_TRIGGER_SSR));
   unsigned published=slot;
   assert((published&0xffff)==ICNSS_TRIGGER_SSR);
   int rc=send(pm[i]);
   if(rc!=-EBUSY || slot!=published) {printf("lost SSR to msg %d rc %d\n",pm[i],rc); bad++;}
   assert(!icnss_send_smp2p(&p,pm[i],EP));
   assert(icnss_send_smp2p(&p,ICNSS_SOC_WAKE_REQ,SOC)==-ETIMEDOUT);
   p.state=ICNSS_FW_DOWN;
   assert(!send(ICNSS_RESET_MSG) && !slot);
   assert(send(pm[i])==-EINVAL);
   p.state=ICNSS_FW_READY;
   assert(!send(pm[i]) && slot==(unsigned)pm[i]);
 }
 fail=1;
 assert(send(ICNSS_TRIGGER_SSR)==-EIO);
 fail=0;
 assert(!send(ICNSS_POWER_SAVE_EXIT));
 struct ops ops={success,success,undo,undo};
 struct device d={&p};
 p.magic=ICNSS_MAGIC;p.device_id=WCN6750_DEVICE_ID;p.ops=&ops;
 p.state|=ICNSS_DRIVER_PROBED|ICNSS_MODE_ON;
 // Cross both PM paths with all five independent recovery and FW flags.
 // Repeat before RESET to catch permanent suspend vetoes and retry loops.
 int matrix=0;
 for(int mask=0;mask<32;mask++) for(int runtime=0;runtime<2;runtime++){
   p.state=ICNSS_DRIVER_PROBED|ICNSS_FW_READY;
   assert(!send(ICNSS_RESET_MSG));
   if(mask&1) assert(!send(ICNSS_TRIGGER_SSR));
   p.state=ICNSS_DRIVER_PROBED | ((mask&2)?ICNSS_PD_RESTART:0) |
     ((mask&4)?ICNSS_MODE_ON:0) | ((mask&8)?ICNSS_FW_DOWN:0) |
     ((mask&16)?ICNSS_FW_READY:0);
   int enter=mask==20;
   for(int i=0;i<3;i++){
     unsigned published=slot, seq=p.smp2p_info[0].seq;
     suspended=undone=0;
     int rc=runtime?rpm_callback(icnss_pm_runtime_suspend,&d):icnss_pm_suspend(&d);
     int wrong=rc || (runtime && d.power.runtime_error) || undone || suspended!=enter ||
       !!(p.state&ICNSS_PM_SUSPEND)!=(!runtime && enter) ||
       (enter ? ((slot&0xffff)!=ICNSS_POWER_SAVE_ENTER ||
          p.smp2p_info[0].seq!=seq+1) : (slot!=published || seq!=p.smp2p_info[0].seq));
     if(!rc) {
       int resume=runtime?icnss_pm_runtime_resume(&d):icnss_pm_resume(&d);
       wrong |= resume || suspended || undone!=1 || !!(p.state&ICNSS_PM_SUSPEND);
     }
     if(wrong) matrix++;
   }
 }
 printf("PM slot/restart/mode/down/ready x system/runtime x3: %d/192 failed\n",matrix);
 bad+=matrix;
 p.state=ICNSS_DRIVER_PROBED|ICNSS_MODE_ON|ICNSS_FW_READY;
 assert(!send(ICNSS_RESET_MSG));
 suspended=undone=0;
 fail=1;
 assert(icnss_pm_suspend(&d)==-EIO && !suspended && undone==1);
 if(icnss_pm_runtime_suspend(&d)!=-EAGAIN || suspended || undone!=2) ++bad;
 fail=0;
 if(!bad) {
   check_resume(&d);
   p.legacy_ipc_transport=true;
   assert(!send(ICNSS_TRIGGER_SSR));
   unsigned published=slot;
   for(int restart=0;restart<=1;restart++)
     for(int on=0;on<=1;on++){
       p.state=(restart ? ICNSS_PD_RESTART : ICNSS_FW_READY) | (on ? ICNSS_MODE_ON : 0);
       p.legacy_ipc_transport=true;
       if(icnss_prevent_l1(&d)!=-EBUSY || slot!=published) {
         printf("L1 false grant restart=%d mode=%d\n",restart,on);
         bad++;
       }
       p.legacy_ipc_transport=false;
       assert(!icnss_prevent_l1(&d) && slot==published);
     }
   p.legacy_ipc_transport=true;
   assert(!send(ICNSS_RESET_MSG));
   assert(!icnss_prevent_l1(&d) && !slot);
   p.state=ICNSS_FW_READY|ICNSS_MODE_ON;
   assert(!icnss_prevent_l1(&d) && slot==ICNSS_PCI_EP_POWER_SAVE_EXIT);
 }
 assert(!locked && !held);
 printf("4 PM writers + 2 suspend callbacks, %d failures, separate EP/SOC, FW_DOWN, reset, new boot and failed write checked\n",bad);
 return bad!=0;
}
'''
with tempfile.TemporaryDirectory(dir='.') as tmp:
    exe = str(pathlib.Path(tmp)/'slot')
    subprocess.run(['cc','-Wall','-Werror','-x','c','-o',exe,'-'],input=src,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
