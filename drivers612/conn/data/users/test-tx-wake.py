"""Replay activation tails crossing PM deregistration and late WWAN TX grants.
Usage: test-tx-wake.py IPA_V3"""
from pathlib import Path
import tempfile,subprocess,re,sys,os
here=Path(__file__).resolve().parent
pm,ww=[(Path(sys.argv[1])/p).read_text() for p in ('ipa_pm.c','rmnet_ipa.c')]
def fn(src,name):
    f,=re.findall(r'^(?:static )?(?:void|int) '+name+r'\([^;]*?\)\s*\{.*?^\}',src,re.M|re.S)
    return f+'\n'
c=r"""
#include <assert.h>
#include <pthread.h>
#include <stdbool.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned u32;
struct work_struct { int queued; };
enum ipa_pm_cb_event {IPA_PM_CLIENT_ACTIVATED};
enum {WWAN_DEVICE_ACTIVE,WWAN_DEVICE_INACTIVE};
struct ipa3_wwan_private {int device_status,resource_granted_completion;};
struct net_device {struct ipa3_wwan_private priv;} dev;
struct {u32 pm_hdl,q6_pm_hdl;} wan={1,2},*rmnet_ipa3_ctx=&wan;
#define netdev_priv(d) (&(d)->priv)
#define IPAWANDBG_LOW(...)
#define pr_err(...) abort()
#define complete_all(c) (*(c)=1)
static struct work_struct ipa3_tx_wakequeue_work;
static int grants,freed,late,hold;
#define schedule_work(w) do { ++grants; (w)->queued=1; } while(0)
#define cancel_work_sync(w) ((w)->queued=0)
#define IPA_PM_MAX_CLIENTS 3
#define IPA_PM_GROUP_APPS 1
#define IPA_PM_DBG_STATE(...)
#define IPA_PM_DBG(...)
#define IPA_PM_ERR(...) abort()
#define IPA_ACTIVE_CLIENTS_INC_SPECIAL(...)
#define __pm_stay_awake(...)
#define activate_client(...)
#define WARN_ON(x) assert(!(x))
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
#define do_clk_scaling() ((void)0)
#define ipa3_get_max_num_pipes() 1
#define wakeup_source_unregister(...)
#define remove_client_from_exception_list(...)
#define wait_for_completion(c) assert(*(c))
#define kfree(p) do {assert(!freed);freed=1;} while(0)
#define spin_lock_irqsave(l,f) do {(f)=0;assert(!(*(l))++);} while(0)
#define spin_unlock_irqrestore(l,f) do {assert(!(f) && (*(l))--==1);} while(0)
struct ipa_pm_drop {int dummy;};
#define ipa_pm_finish_drop(d) ((void)(d))
#define ipa_pm_deactivate_locked(c,d) ((c)->state=IPA_PM_DEACTIVATED)
#define cancel_delayed_work_sync(d) ((void)0)
"""
c+=pm[pm.index('enum ipa_pm_state {'):pm.index('/*',pm.index('#define IPA_PM_STATE_IN_PROGRESS'))]
c+=r"""
struct ipa_pm_client {
 int state_lock,complete,group;
 enum ipa_pm_state state;
 unsigned long timer_seq;
 bool skip_clk_vote;
 struct work_struct activate_work;
 void (*callback)(void *,enum ipa_pm_cb_event);
 void *callback_params;
} app;
struct {int client_mutex; struct ipa_pm_client *clients[3],*clients_by_pipe[1];}
 ctx,*ipa_pm_ctx=&ctx;
static pthread_t worker;
static pthread_barrier_t reached,release;
static int joined,flushes; static _Thread_local int in_worker;
static void take(int *lock){
 if(hold && in_worker){
  pthread_barrier_wait(&reached);
  pthread_barrier_wait(&release);
  late=freed;
 }
 assert(!(*lock)++);
}
#define mutex_lock(l) take(l)
#define mutex_unlock(l) assert((*(l))--==1)
static inline void flush_work(struct work_struct *work){
 ++flushes;
 assert(work==&app.activate_work && !ctx.client_mutex && !app.state_lock);
 if(hold && !joined) {
  pthread_barrier_wait(&release);
  assert(!pthread_join(worker,NULL));
  joined=1;
 }
}
"""
for name in ['activate_work_func','ipa_pm_deactivate_sync','ipa_pm_deregister']:
    c+=fn(pm,name)
for name in ['ipa3_pm_resource_granted','ipa_pm_wwan_pm_cb','ipa3_wwan_deregister_netdev_pm_client']:
    c+=fn(ww,name)
c+=r"""
static void *run(void *data){
 in_worker=1; activate_work_func(&app.activate_work); in_worker=0;
 return NULL;
}
static int other_calls;
static void other_cb(void *p,enum ipa_pm_cb_event e){++other_calls;}
int main(int argc,char **argv){
 int mode=atoi(argv[1]);
 app.callback=ipa_pm_wwan_pm_cb;
 app.callback_params=&dev;
 ctx.clients[1]=&app;
 struct ipa_pm_client q6={0};
 ctx.clients[2]=&q6;
 if(mode==4) {
  /* Any other client has the same activation tail. */
  app.callback=other_cb;
 }else if(mode==5) {
  /* A client that never activated deregisters without waiting. */
  assert(!ipa_pm_deregister(1) && freed && !joined);
  puts("case 5: idle client");
  return 0;
 }
 app.state=IPA_PM_ACTIVATE_IN_PROGRESS;
 if(mode==0){
  run(NULL);
  assert(grants==1 && ipa_pm_deregister(1)==-EPERM && !freed);
 }
 /* remove can cancel before unregister_netdev closes the queue. */
 cancel_work_sync(&ipa3_tx_wakequeue_work);
 if(mode==1 || mode==2){
  if(mode==2) dev.priv.device_status=WWAN_DEVICE_INACTIVE;
  run(NULL);
 }else if(mode==3 || mode==4){
  hold=1;
  dev.priv.device_status=WWAN_DEVICE_INACTIVE;
  assert(!pthread_barrier_init(&reached,NULL,2));
  assert(!pthread_barrier_init(&release,NULL,2));
  assert(!pthread_create(&worker,NULL,run,NULL));
  pthread_barrier_wait(&reached);
  assert(app.complete && app.state==IPA_PM_ACTIVATED);
 }
 dev.priv.device_status=WWAN_DEVICE_INACTIVE;
 if(mode==4) {assert(!ipa_pm_deactivate_sync(1) && !ipa_pm_deregister(1));}
 else ipa3_wwan_deregister_netdev_pm_client();
 assert(!ctx.clients[1] && freed && !ctx.client_mutex && !app.state_lock);
 if(hold && !joined) flush_work(&app.activate_work);
 assert(grants==(mode<=1) && other_calls==(mode==4));
 int pending=ipa3_tx_wakequeue_work.queued;
 printf("case %d: PM callback after free=%d pending TX at free=%d\n",mode,late,pending);
 return late || pending;
}
"""
with tempfile.TemporaryDirectory(dir=here) as tmp:
    exe=tmp+'/wake'
    subprocess.run(['cc','-Wall','-Werror','-std=gnu11','-pthread','-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-o',exe,'-'],input=c,text=True,env=dict(os.environ,TMPDIR=tmp),check=True)
    failed=[]
    for mode in range(6):
        rc=subprocess.run([exe,str(mode)],timeout=5).returncode
        if rc not in (0,1): raise RuntimeError(rc)
        if rc: failed.append(mode)
    print(f'{len(failed)}/6 failed',failed)
    sys.exit(bool(failed))
