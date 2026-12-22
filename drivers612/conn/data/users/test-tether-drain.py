#!/usr/bin/env python3
"""Replay tether polling against modem stop, driver remove and final cleanup.
Usage: test-tether-drain.py IPA_V3. Return 1 on mismatches, 2 if incomplete.
Compiles the actual worker, poll ioctl and stop helper, and the ordered lock,
admission and cancel statements of each teardown path. Models the workqueue
(a cancelled sync work cannot requeue itself), usercopy and QMI.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

STUB = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static pthread_mutex_t ipa3_publish_lock=PTHREAD_MUTEX_INITIALIZER;
static _Thread_local int locked,in_worker,in_stopper,pause_enqueue;
static pthread_barrier_t arrived,resume,racing;
static void waitpoint(void) {pthread_barrier_wait(&arrived);pthread_barrier_wait(&resume);}
/* The stopper has cancelled, or cannot proceed without the paused side. */
static void contend(void) {if(in_stopper) {in_stopper=0;pthread_barrier_wait(&racing);}}
static void lock(pthread_mutex_t *l) {
 assert(!locked);
 if(pthread_mutex_trylock(l)) {contend();assert(!pthread_mutex_lock(l));}
 locked=1;
}
#define mutex_lock lock
#define mutex_unlock(l) do {assert(locked);locked=0;assert(!pthread_mutex_unlock(l));} while(0)
#define lockdep_assert_held(l) assert(locked)
#define smp_load_acquire(p) __atomic_load_n(p,__ATOMIC_ACQUIRE)
#define smp_store_release(p,x) __atomic_store_n(p,x,__ATOMIC_RELEASE)
#define IPAWANERR_RL(...)
#define IPAWANDBG(...)
#define IPAWANDBG_LOW(...)
#define WAN_IOC_POLL_TETHERING_STATS 1
#define WAN_IOC_SET_LAN_CLIENT_INFO 2
#define WAN_IOC_CLEAR_LAN_CLIENT_INFO 3
#define __user
#define IS_ERR(x) 0
#define PTR_ERR(x) (-1)
#define copy_to_user(...) 0
#define msecs_to_jiffies(x) (x)
typedef unsigned char u8;
typedef unsigned int u32;
struct file;
struct work_struct;
struct ipa_remove_offload_connection_req_msg_v01 {int pad;};
struct ipa_stop_data_usage_quota_req_msg_v01 {int pad;};
struct wan_ioctl_poll_tethering_stats {unsigned long polling_interval_secs;};
static struct {_Atomic unsigned long polling_interval;} ipa3_rmnet_ctx;
static bool ipa3_mpss_down;
static unsigned int ipa3_mpss_generation;
static int ipa_tether_stats_poll_wakequeue_work,quota;
static atomic_int pending,disabled,running,dirty;
static int hold_copy,hold_qmi,hold_rearm;
static u8 *vmemdup_user(const void *p,size_t n) {if(hold_copy) waitpoint();return (u8 *)p;}
static void schedule_delayed_work(int *w,unsigned long delay) {
 if(pause_enqueue || (in_worker && hold_rearm)) waitpoint();
 if(!disabled) pending=1;
}
static void cancel_delayed_work(int *w) {pending=0;contend();}
static void cancel_delayed_work_sync(int *w) {
 assert(!in_worker && !locked); /* the worker needs the publication lock */
 disabled++;pending=0;
 if(running) {contend();while(running) sched_yield();}
 disabled--;contend();
}
#define ipa3_qmi_stop_data_quota(x) (++quota)
#define rmnet_ipa_get_network_stats_and_update() ((void)0)
static void rmnet_ipa_get_stats_and_update(void) {
 lock(&ipa3_publish_lock);mutex_unlock(&ipa3_publish_lock);
 if(in_worker && hold_qmi) waitpoint();
}
static void teardown(void) {dirty=running||pending;}
"""
MAIN = r"""
static void *worker(void *p) {in_worker=1;tethering_stats_poll_queue(NULL);running=0;return NULL;}
static long request(unsigned long secs) {
 struct wan_ioctl_poll_tethering_stats arg={secs};
 return ipa3_wan_ioctl(NULL,1,(unsigned long)&arg);
}
static long result;
static void *call(void *p) {result=request(*(unsigned long *)p);return NULL;}
static void *start(void *p) {pause_enqueue=1;request(8);return NULL;}
static void stop_poll(void) {assert(!request(0));}
static void *stopper(void *p) {in_stopper=1;(*(void (**)(void))p)();contend();return NULL;}
static void open_again(void) {ipa3_mpss_down=false;probe();}
static int idle(void) {return !pending && !running && !ipa3_rmnet_ctx.polling_interval && !dirty;}
int main(int argc,char **argv) {
 int mode=atoi(argv[1]);
 void (*stops[])(void)={ssr,remove_driver,final,stop_poll};
 void (*stop)(void)=stops[mode%3];
 pthread_t t,s;
 pthread_barrier_init(&arrived,NULL,2);
 pthread_barrier_init(&resume,NULL,2);
 pthread_barrier_init(&racing,NULL,2);
 assert(request(1));
 open_again();
 assert(!request(2) && pending);
 if(mode<6 || mode==14) { /* worker held before rearm, or inside QMI */
  hold_rearm=mode<3;hold_qmi=!hold_rearm;
  pending=0;running=1;
  pthread_create(&t,NULL,worker,NULL);
  pthread_barrier_wait(&arrived);
  if(mode==3 || mode==4) {
   stop(); /* must return while the modem never answers */
   if(pending || !running) return 1;
   pthread_barrier_wait(&resume);
  } else {
   if(mode==14) stop=stop_poll;
   pthread_create(&s,NULL,stopper,&stop);
   pthread_barrier_wait(&racing);
   pthread_barrier_wait(&resume);
   pthread_join(s,NULL);
  }
  pthread_join(t,NULL);
  if(!idle()) return 1;
  if(mode==14) return quota!=1;
  if(!request(1) || pending) return 1;
  hold_rearm=hold_qmi=0;open_again();
  return !!request(3) || !pending;
 }
 if(mode<13) { /* request admitted, then held in usercopy across the stop */
  unsigned long secs=mode<9||mode==12?4:0;
  hold_copy=1;
  pthread_create(&t,NULL,call,&secs);
  pthread_barrier_wait(&arrived);
  stop();
  if(mode==12) open_again(); /* control: same as a request after reopen */
  pthread_barrier_wait(&resume);
  pthread_join(t,NULL);
  if(mode==12) return result || !pending || ipa3_rmnet_ctx.polling_interval!=4;
  return !result || quota || !idle();
 }
 if(mode==13) { /* ordinary rearm, replacement and stop */
  for(int i=0;i<32;i++) {
   pending=0;running=1;in_worker=1;tethering_stats_poll_queue(NULL);in_worker=running=0;
   assert(pending && !request(5+i) && pending && ipa3_rmnet_ctx.polling_interval==5+i);
   if(i&1) {assert(!request(0) && idle() && !request(2));continue;}
   ssr();remove_driver();assert(request(2) && idle());open_again();assert(!request(2));
  }
  return quota!=16;
 }
 /* start held just before its first enqueue, against a stop and SSR */
 stop=mode==15?stop_poll:ssr;
 pthread_create(&t,NULL,start,NULL);
 pthread_barrier_wait(&arrived);
 pthread_create(&s,NULL,stopper,&stop);
 pthread_barrier_wait(&racing);
 pthread_barrier_wait(&resume);
 pthread_join(t,NULL);pthread_join(s,NULL);
 return !idle();
}
"""


def main():
    ipa = Path(sys.argv[1])
    r = (ipa/'rmnet_ipa.c').read_text()
    f = (ipa/'rmnet_ipa_fd_ioctl.c').read_text()

    def func(text, name):
        found = re.findall(r'^(?:static )?(?:void|int|long) '+name+r'\([^;{]*?\)\s*\{.*?^\}', text, re.M | re.S)
        assert len(found) == 1, name
        return found[0]

    def span(text, a, b):
        i = text.index(a)
        return text[i:text.index(b, i)]

    def steps(name, text, *need):
        got = re.findall(r'^\s*((?:mutex_(?:un)?lock\(&ipa3_publish_lock\)|ipa3_wan_ioctl_(?:stop|enable)_qmi_messages\(\)|'
                         r'ipa_stop_polling_stats\(\)|cancel_delayed_work(?:_sync)?\(&ipa_tether_stats_poll_wakequeue_work\)|'
                         r'ipa3_mpss_down = true|ipa3_mpss_generation\+\+|ipa3_tether_poll_open = \w+|'
                         r'wwan_unregister_driver\(\)|ipa3_qmi_service_exit\(\));)', text, re.M)
        for n in need:
            assert sum(n in g for g in got) == 1, (name, n, got)
        body = '\n'.join(got).replace('wwan_unregister_driver', 'remove_driver').replace('ipa3_qmi_service_exit', 'teardown')
        return f'static void {name}(void) {{\n{body}\n}}'

    cleanup = func(r, 'ipa3_wwan_cleanup').split('goto out;', 1)[1]
    probe = span(r, 'atomic_set(&rmnet_ipa3_ctx->is_ssr, 0);\n\tipa3_update_ssr_state(false);', 'return 0;')
    code = [STUB, *re.findall(r'^static bool ipa3_tether_poll_open;', r, re.M),
            span(f, 'static unsigned int ipa3_process_ioctl', 'static struct class *class;'),
            func(f, 'ipa3_wan_ioctl_stop_qmi_messages'), func(f, 'ipa3_wan_ioctl_enable_qmi_messages'),
            *(func(r, n) for n in ('ipa_stop_polling_stats', 'tethering_stats_poll_queue', 'rmnet_ipa3_poll_tethering_stats')),
            span(f, 'static long ipa3_wan_ioctl(', 'case WAN_IOC_ADD_FLT_RULE_EX:')
            + span(f, 'case WAN_IOC_POLL_TETHERING_STATS:', 'case WAN_IOC_SET_DATA_QUOTA:') + '}\nreturn retval;\n}',
            steps('probe', 'mutex_lock(&ipa3_publish_lock);\n'+probe, 'enable_qmi', 'mutex_unlock'),
            steps('ssr', span(r, 'IPAWANINFO("IPA received MPSS BEFORE_SHUTDOWN', 'wwan_unregister_driver();'), 'stop_qmi', 'mpss_down = true'),
            steps('remove_driver',
                  span(r, 'IPAWANINFO("rmnet_ipa started deinitialization', 'IPAWANINFO("rmnet_ipa completed deinit'), 'stop_qmi'),
            steps('final', cleanup, 'wwan_unregister_driver', 'ipa3_qmi_service_exit'), MAIN]
    failed = []
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        subprocess.run(['cc', '-std=gnu11', '-pthread', '-fsanitize=undefined', '-fno-sanitize-recover=all', '-Wall', '-Werror',
                        '-Wno-unused-variable', '-Wno-unused-but-set-variable', '-x', 'c', '-', '-o', 'run'],
                       cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input='\n'.join(code), text=True, check=True)
        for mode in range(17):
            try:
                rc = subprocess.run(['./run', str(mode)], cwd=tmp, timeout=10).returncode
            except subprocess.TimeoutExpired:
                rc = 1
                print('mode', mode, 'blocked')
            if rc not in (0, 1):
                raise RuntimeError((mode, rc))
            if rc:
                failed.append(mode)
    print(f'{len(failed)}/17 failed', failed)
    return int(bool(failed))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('INCOMPLETE', repr(exc), file=sys.stderr)
        sys.exit(2)
