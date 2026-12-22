#!/usr/bin/env python3
"""Replay ipanetm retry during MPSS restart using the test-recovery.py stubs.

Usage: fair-run 1 1 python3 -B test-retry.py IPA_V3 [--rmnet OTHER_C] [--fd FD_C]
Return 1 on a reproduced mismatch and 2 for incomplete tests.
Compile the actual entry, registration, notifier, probe, PM, ioctl and
handshake handlers. Model platform core registration and QMI responses.
"""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
h = runpy.run_path(str(root/'test-recovery.py'))
function, one, read = (h[k] for k in ('function', 'one', 'read'))

REG = r'''
#undef platform_driver_register
#undef platform_driver_unregister
#undef wwan_unregister_driver
#undef wwan_register_driver
static int rmnet_ipa_driver, regs, unregs, bound, fault, probes;
static bool ipa_net_initialized;
static int ipa3_wwan_probe(struct platform_device *);
static void remove_start(void);
static int platform_driver_register(int *p) {
 assert(p==&rmnet_ipa_driver && wwan_driver_lock && !ipa3_publish_lock && !bound);
 regs++;
 if(fault)return -EIO;
 probes++;
 bound=!ipa3_wwan_probe(NULL);
 assert(priv.napi==bound);
 return 0; /* A failed probe leaves the driver registered. */
}
static void platform_driver_unregister(int *p) {
 assert(p==&rmnet_ipa_driver && wwan_driver_lock && !ipa3_publish_lock);
 unregs++;
 if(bound) {
  remove_start();
  wan.is_initialized=bound=0;
 }
}
void ipa3_qmi_stop_workqueues(void) { queued=0; }
static void attempt(int mode);
'''

MAIN = r'''
static void event(unsigned long code) {
 struct qcom_ssr_notify_data data={true};
 ipa3_lcl_mdm_ssr_notifier_cb(NULL,code,&data);
 assert(!wwan_driver_lock && !ipa3_publish_lock && !wwan_lifecycle_lock);
}
void stop_now(void) {event(QCOM_SSR_BEFORE_SHUTDOWN);}
static int handshakes;
static void attempt(int mode) {
 assert(!mode && !ipa3_publish_lock);
 ipa3_q6_handshake_complete(handshakes++!=0);
}
static void drain(void) {
 assert(queued<=1);
 if(queued) { queued--;attempt(0); }
}
static void retry(unsigned count) {
 while(count--) {
  assert(!ipa3_wwan_platform_driver_register());
  drain();
 }
}
#define VOTES(n) do { if(active!=(n)) { \
 printf("line=%d expected=%d votes=%d loaded=%d ssr=%d\n",__LINE__,(n),active,loaded,wan.is_ssr); \
 return 1; } } while(0)
static int initial(int phase,int fail,int rounds) {
 hw=20; /* a52sxq IPA 4.11 */
 loaded=phase==7;
 ipa3_proxy_clk_vote(false); /* unrelated owner: catch extra unvotes */
 ipa3_proxy_clk_vote(false); /* ipa3_post_init */
 ipa3_rmnet_ctx.ipa_rmnet_ssr=false; /* BSS until first probe reads DT */
 stop_now();
 event(QCOM_SSR_AFTER_SHUTDOWN);
 event(QCOM_SSR_BEFORE_POWERUP);
 event(QCOM_SSR_AFTER_POWERUP);
 VOTES(2);
 assert(!wan.is_ssr && !regs);
 stage=fail;
 retry(1);
 assert(bound==!fail && wan.wan_resources==!fail);
 VOTES(1+!!fail);
 if(!loaded){
  event(QCOM_SSR_BEFORE_POWERUP);
  event(QCOM_SSR_AFTER_POWERUP);
  VOTES(2+!!fail); /* cold vote until uC notification */
 }
 for(int i=0;i<rounds;i++){
  int base=1+!wan.wan_resources+!loaded;
  int shutdown=!wan.is_ssr || loaded;
  stop_now();
  VOTES(base+shutdown);
  event(QCOM_SSR_AFTER_SHUTDOWN);
  VOTES(base);
  event(QCOM_SSR_BEFORE_POWERUP);
  VOTES(base+loaded);
  if(phase==9 && !loaded){
   loaded=true;
   ipa3_proxy_clk_unvote(); /* uC IRQ during aborted powerup */
   base--;
  }
  event(QCOM_SSR_AFTER_SHUTDOWN);
  VOTES(base);
  event(QCOM_SSR_BEFORE_POWERUP);
  VOTES(base+loaded);
  if(i==rounds-1)stage=0;
  event(QCOM_SSR_AFTER_POWERUP);
  assert(bound==!stage && wan.wan_resources==!stage);
  VOTES(2+!!stage); /* either cold uC or warm handshake owns a vote */
  drain();
  VOTES(1+!!stage+!loaded+(!!stage && loaded));
 }
 assert(bound && up && wan.wan_resources);
 if(!loaded){
  loaded=true;
  ipa3_proxy_clk_unvote();
 }
 VOTES(1);
 ipa3_proxy_clk_unvote();
 VOTES(0);
 return 0;
}
int main(int argc,char **argv) {
 assert(argc==4);
 int when=atoi(argv[1]),aborts=atoi(argv[2]),count=atoi(argv[3]);
 platform=1;
 if(when>=7)return initial(when,aborts,count);
 if(when==6) {
  fault=1;
  assert(ipa3_wwan_platform_driver_register()==-EIO && !wwan_registered);
  fault=0; regs=0;
 }
 retry(1);
 assert(ipa_net_initialized && bound && up && started==1 && enabled && clients==3);
 retry(count);
 assert(regs==1 && started==1);
 if(when==6)return 0;
 stop_now();
 assert(!wwan_registered && !bound && !enabled && !wan.is_initialized);
 if(when==1)retry(count);
 event(QCOM_SSR_AFTER_SHUTDOWN);
 assert(!priv.napi);
 if(when==2)retry(count);
 if(when==5){
  wwan_free_context();
  memset(&wan,0,sizeof(wan));
  rmnet_ipa3_ctx=&wan;
  handshakes=0;
  retry(count);
  if(!up || !enabled || !bound || ready || regs!=2) {
   printf("fresh registration UP=%d enabled=%d bound=%d recovery=%d regs=%d\n",
          up,enabled,bound,ready,regs);
   return 1;
  }
  return 0;
 }
 for(int i=0;i<aborts;i++) {
  event(QCOM_SSR_BEFORE_POWERUP);
  if(when==3)retry(count);
  event(QCOM_SSR_AFTER_SHUTDOWN);
  if(when==4)retry(count);
 }
 event(QCOM_SSR_BEFORE_POWERUP);
 if(when==3)retry(count);
 int premature=regs!=1 || bound || enabled || up || wan.is_initialized || started!=1;
 event(QCOM_SSR_AFTER_POWERUP);
 drain();
 int bad=premature || !bound || !wwan_registered || !wan.is_initialized ||
  !enabled || !up || !wan.wwan_priv || wan.is_ssr || ready!=1 || stats!=1 ||
  active || started!=2 || regs!=2 || unregs!=1 || probes!=2 || handshakes!=2;
 if(bad)
  printf("premature=%d bound=%d initialized=%d UP=%d enabled=%d ready=%d starts=%d regs=%d votes=%d\n",
         premature,bound,wan.is_initialized,up,enabled,ready,started,regs,active);
 return !!bad;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ipa', type=Path)
    parser.add_argument('--rmnet', type=Path)
    parser.add_argument('--fd', type=Path)
    args = parser.parse_args()
    r = read(args.rmnet or args.ipa/'rmnet_ipa.c')
    fd = read(args.fd or args.ipa/'rmnet_ipa_fd_ioctl.c')
    u = read(args.ipa/'ipa_utils.c')
    remove = r.split('static void ipa3_wwan_remove(struct platform_device *pdev)', 1)[1]
    remove = 'static void remove_start(void) {\n' + remove.split('\n{', 1)[1].split('ipa_teardown_pipes();', 1)[0] + '}'
    code = [h['RMNET'], function(r, 'ipa3_wwan_napi_off'), *(f'#define {k}(...) ((void)0)' for k in h['STUBS'].split()),
            one(r, r'^static atomic_t ipa3_ssr_powerup_vote[^;]*;'),
            one(r, r'^static DEFINE_MUTEX\(ipa3_publish_lock\);.*?^static unsigned int ipa3_mpss_generation;'),
            one(r, r'^static DEFINE_MUTEX\(wwan_lifecycle_lock\);.*?^static bool wwan_registered;'),
            function(u,'ipa3_proxy_clk_vote'), function(u,'ipa3_proxy_clk_unvote'),
            h['RESOURCES'], one(fd,r'^static unsigned int ipa3_process_ioctl[^;]*;'),
            *(function(fd,k) for k in ('ipa3_wan_ioctl_init','ipa3_wan_ioctl_stop_qmi_messages',
              'ipa3_wan_ioctl_enable_qmi_messages','ipa3_wan_ioctl_deinit')),
            'struct platform_device;', REG, function(r,'wwan_register_driver'),
            function(r,'wwan_unregister_driver'),function(r,'ipa3_wwan_platform_driver_register'),
            *(function(r,k) for k in ('rmnet_ipa_send_ssr_notification','ipa3_lcl_mdm_ssr_notifier_cb',
              'rmnet_ipa_get_network_stats_and_update','ipa3_q6_handshake_complete')),
            h['PROBE'], 'static int hw=4;\n#undef ipa3_ctx_get_type\n#define ipa3_ctx_get_type(x) ((x)==PLATFORM_TYPE?platform:hw)',h['RESOURCE_CHECK'],*(function(r,k) for k in ('ipa3_q6_register_pm',
              'ipa3_q6_deregister_pm','ipa3_wwan_probe','wwan_free_context')),remove,MAIN]
    labels = ['control','before_shutdown','after_shutdown','before_powerup','aborted','fresh','reg_error']
    cases = [(w,a,n) for w in range(7) for a in ((0,) if w>=5 else (1,3) if w==4 else (0,1,3))
             for n in (1,4)]
    labels.extend(['loaded','waiting_uc','uc_during_abort'])
    cases.extend((w,f,n) for w in range(7,10) for f in (0,1,2,3,4,5,6,8)
                 for n in ((1,3) if f else (0,1,3)))
    failed = 0
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        subprocess.run(['cc','-std=gnu11','-Wall','-Werror','-Wno-unused-but-set-variable',
                        '-x','c','-','-o','run'], cwd=tmp, env=dict(os.environ,TMPDIR=tmp),
                       input='\n'.join(code), text=True, check=True)
        for w,a,n in cases:
            result = subprocess.run(['./run',str(w),str(a),str(n)], cwd=tmp,
                                    capture_output=True,text=True,timeout=5)
            if result.returncode not in (0,1) or bool(result.stdout)!=bool(result.returncode):
                raise RuntimeError((w,a,n,result.returncode,result.stdout,result.stderr))
            failed += result.returncode
            print('FAIL' if result.returncode else 'PASS',labels[w],a,n,result.stdout.rstrip())
    print('TOTAL',len(cases),'failed',failed)
    return int(bool(failed))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('INCOMPLETE',repr(exc),file=sys.stderr)
        sys.exit(2)
