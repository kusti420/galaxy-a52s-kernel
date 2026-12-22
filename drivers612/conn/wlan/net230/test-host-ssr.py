"""Host SSR request without an answer: production icnss2 code against a clock,
a work queue and a remoteproc that restarts the way qcom_q6v5 does."""
import pathlib, re, subprocess, sys, tempfile
exec(pathlib.Path(__file__).with_name('test-down.py').read_text().split("src+=r'''\n#include <stdlib.h>")[0])
down = pathlib.Path(__file__).with_name('test-down.py').read_text()
down = down[down.index("#include <stdlib.h>"):down.index("''' +fn(")]
have = 'icnss_host_ssr_work' in c
assert src.count(wait_model) == 1
src = src.replace(wait_model, r'''
#include <string.h>
struct delayed_work { bool pending, disabled; long due; };
static long now;
static int held;
#define module_param(a,b,c)
#define MODULE_PARM_DESC(a,b)
#define READ_ONCE(x) (x)
#define msecs_to_jiffies(x) (x)
#define schedule_delayed_work(w,t) (assert(locked), (w)->pending || (w)->disabled ? false : ((w)->due = now+(t), (w)->pending = true))
#define cancel_delayed_work(w) ((w)->pending = false)
#define disable_delayed_work_sync(w) (assert(!locked), (w)->pending = false, (w)->disabled = true)
#define delayed_work_pending(w) ((w)->pending)
#define icnss_pm_stay_awake(p) (assert(locked), held++)
#define icnss_pm_relax(p) (assert(locked && held > 0), held--)
''' + (c[c.index('static unsigned int host_ssr_timeout_ms'):c.index('static struct icnss_priv *penv;')]
       if have else 'static unsigned int host_ssr_timeout_ms = 10000;\nstatic bool host_ssr_test_drop;\n'))
src = src.replace('struct icnss_priv {', 'struct platform_device { struct { void *of_node; } dev; };\nstruct icnss_priv { struct platform_device *pdev; int is_shutdown;', 1)
src += down + fn('static int icnss_driver_event_pd_service_down(') + '\n' + fn('static int icnss_wpss_notifier_nb(') + r'''
struct work_struct { struct icnss_priv *p; };
struct rproc { bool recovery_disabled; int refs; };
typedef unsigned phandle;
enum { RPROC_FATAL_ERROR };
static struct rproc wpss;
static bool absent, crash_queued;
static int restarts, reports;
static void (*race)(void);	/* runs between the expiry and the lock */
static void (*stopping)(void);	/* runs between BEFORE_SHUTDOWN and the stop */
#define to_delayed_work(w) (w)
#define of_property_read_u32(n,s,v) (assert(!strcmp(s,"qcom,rproc-handle")), *(v)=1, 0)
#define atomic_read(p) (*(p))
static struct rproc *rproc_get_by_phandle(phandle ph)
{
 void (*f)(void)=race;
 assert(!locked);
 race=NULL;
 if(f) f();
 if(absent) return NULL;
 wpss.refs++;
 return &wpss;
}
#define rproc_put(r) (assert(!locked && (r)->refs > 0), (r)->refs--)
static void rproc_report_crash(struct rproc *r, int type) { reports++; crash_queued=true; }
''' + (fn('static void icnss_host_ssr_work(') + '\n' + fn('static void icnss_host_ssr_disable(') if have else
'static void icnss_host_ssr_work(struct work_struct *w) {}\nstatic void icnss_host_ssr_disable(struct icnss_priv *p) {}\n') + r'''
static unsigned slot, ep, soc;
static struct platform_device pdev;
static struct icnss_priv p;
static int bad, checks;
#define check(x) do { checks++; if(!(x)) { bad++; printf("  FAIL line %d: %s\n", __LINE__, #x); } } while(0)
#define UP (ICNSS_FW_READY|ICNSS_WLFW_EXISTS)
#define trigger() send(ICNSS_TRIGGER_SSR)

/* rproc_crash_handler_work: one restart, a report queued before the stop is dropped. */
static void crash_handler(void)
{
 struct notifier_block nb={&p};
 struct qcom_ssr_notify_data notif={true};
 void (*f)(void)=stopping;
 if(!crash_queued) return;
 crash_queued=false;
 restarts++;
 icnss_wpss_notifier_nb(&nb,QCOM_SSR_BEFORE_SHUTDOWN,&notif);
 stopping=NULL;
 if(f) f();
 crash_queued=false;
 icnss_wpss_notifier_nb(&nb,QCOM_SSR_AFTER_SHUTDOWN,&notif);
 p.state=UP;
}
static void fatal_irq(void) { crash_queued=true; }
static void whole_restart(void) { fatal_irq(); crash_handler(); }
static void restart_and_new_request(void) { whole_restart(); assert(!trigger()); }
/* The timer counts only while the phone is awake. */
static void pass(long ms, bool handle)
{
 long end=now+ms;
 if(p.host_ssr_work.pending && !held) return;
 if(p.host_ssr_work.pending && p.host_ssr_work.due<=end) {
  struct work_struct w={&p};
  now=p.host_ssr_work.due;
  p.host_ssr_work.pending=false;
  icnss_host_ssr_work(&w);
  if(handle) crash_handler();
 }
 now=end;
}
static void boot(const char *name)
{
 puts(name);
 slot=ep=soc=0; held=restarts=reports=0; crash_queued=absent=false; race=stopping=NULL;
 wpss=(struct rproc){0};
 host_ssr_timeout_ms=10000; host_ssr_test_drop=false;
 p=(struct icnss_priv){.pdev=&pdev,.smp2p_info={{0,&slot},{0,&ep},{0,&soc}},.state=UP,.wpss_supported=true,.device_id=WCN6750_DEVICE_ID};
}
/* Nothing outstanding, everything released, and the next request works. */
static void settled(int n)
{
 pass(60000,true);
 crash_handler();
 check(restarts==n);
 check(!p.power_slot_ssr && !p.host_ssr_work.pending && !held && !wpss.refs && !locked);
 check(!trigger());
 whole_restart();
 check(restarts==n+1 && !held);
}
int main(void)
{
 boot("lost reply");
 check(!trigger());
 pass(9999,true); check(!restarts);
 pass(1,true); check(restarts==1);
 check(!trigger()); pass(10000,true); check(restarts==2);
 settled(2);

 boot("normal reply");
 check(!trigger()); pass(500,true); whole_restart(); check(restarts==1 && !reports && !held);
 settled(1);

 boot("late reply, before the restart began");
 check(!trigger()); pass(10000,false); fatal_irq(); crash_handler();
 settled(1);

 boot("late reply, while the WPSS is being stopped");
 check(!trigger()); pass(10000,false); stopping=fatal_irq; crash_handler();
 settled(1);

 boot("real crash during the wait");
 check(!trigger()); pass(5000,true); whole_restart(); check(restarts==1 && !held);
 settled(1);

 boot("real crash whose handler runs only after the timeout");
 check(!trigger()); pass(9000,true); fatal_irq(); pass(2000,false); crash_handler();
 settled(1);

 boot("restart completes while the work waits for the lock");
 check(!trigger()); race=whole_restart; pass(10000,true); if(race) whole_restart();
 check(!reports);
 settled(1);

 boot("and a new request is out by then");
 check(!trigger()); race=restart_and_new_request; pass(10000,true);
 check(restarts==1 && !reports && held==1 && p.host_ssr_work.pending);
 pass(9999,true); check(restarts==1); pass(1,true); check(restarts==2);
 settled(2);

 boot("two triggers");
 check(!trigger()); pass(6000,true); check(trigger()==-EBUSY); check(held==1);
 pass(4000,true); check(restarts==1);
 settled(1);

 boot("early crash indication without a crash");
 check(!trigger()); p.early_crash_ind=true; p.state|=ICNSS_FW_DOWN; pass(10000,true);
 settled(1);

 boot("write failed or firmware down");
 fail=1; check(trigger()==-EIO); fail=0; p.state=ICNSS_FW_DOWN; check(trigger()==-EINVAL);
 check(!held && !p.host_ssr_work.pending && !p.power_slot_ssr); p.state=UP;
 settled(0);

 boot("recovery disabled, shutdown and missing remoteproc leave the WPSS alone");
 for(int i=0;i<3;i++) {
  boot(i==0?" recovery disabled":i==1?" shutdown":" no remoteproc");
  wpss.recovery_disabled=i==0; p.is_shutdown=i==1; absent=i==2;
  check(!trigger()); pass(10000,true);
  check(!reports && !restarts && !held && !wpss.refs && !locked);
  check(trigger()==-EBUSY);
 }

 boot("timeout 0 is the behaviour without the bound");
 host_ssr_timeout_ms=0; check(!trigger()); pass(3600000,true); check(!restarts && !held);
 whole_restart(); settled(1);

 boot("test drop loses one request");
 host_ssr_test_drop=true; p.state=ICNSS_FW_DOWN; check(trigger()==-EINVAL && host_ssr_test_drop); p.state=UP;
 check(!trigger() && !slot && !host_ssr_test_drop); pass(10000,true); check(restarts==1);
 check(!trigger() && slot==ICNSS_TRIGGER_SSR); whole_restart();
 settled(2);

 boot("driver removal during the wait");
 check(!trigger()); icnss_host_ssr_disable(&p); check(!held && !p.host_ssr_work.pending);
 whole_restart(); check(!trigger() && !held && !p.host_ssr_work.pending); pass(60000,true); check(!reports);

 printf("host SSR: %d of %d checks failed\n",bad,checks);
 return bad!=0;
}
'''
if have:
    probe = c[c.index('static int icnss_probe('):]
    init = probe.index('INIT_DELAYED_WORK(&priv->host_ssr_work, icnss_host_ssr_work);')
    assert init < probe.index('icnss_register_fw_service('), 'work initialised after the firmware can come up'
    remove = fn('static void icnss_remove(')
    assert remove.count('icnss_host_ssr_disable(priv);') == 1
else:
    print('no bounded wait in this source')
with tempfile.TemporaryDirectory(dir='.') as tmp:
    exe = str(pathlib.Path(tmp)/'hostssr')
    subprocess.run(['cc','-Wall','-Wno-unused','-Werror','-x','c','-o',exe,'-'],input=src,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
