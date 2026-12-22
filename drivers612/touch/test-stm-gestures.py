"""Exercise STM gesture command results, including deferred and retry cases."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/stm'

def function(file, signature):
    src = (root/file).read_text()
    i = src.index(signature)
    return src[i:src.index('\n}',i)+2]

names = ['spay', 'aot', 'singletap', 'aod', 'fod']
code = r'''
#include <stdio.h>
#include <errno.h>
#include <string.h>
#define IS_ENABLED(x) 1
#define input_info(...)
#define SEC_CMD_STR_LEN 16
#define SEC_CMD_STATUS_OK 1
#define SEC_CMD_STATUS_FAIL 2
#define SEC_CMD_STATUS_NOT_APPLICABLE 3
#define SEC_INPUT_STATE_POWER_OFF 0
/* The original FOD stop path owns IRQ wake. These enabled cases must never enter it. */
#define SEC_INPUT_STATE_LPM 1
#define SEC_INPUT_STATE_POWER_ON 2
#define device_may_wakeup(dev) 1
#define disable_irq_wake(irq) (++errors)
#define SEC_TS_MODE_SPONGE_SWIPE 1
#define SEC_TS_MODE_SPONGE_DOUBLETAP_TO_WAKEUP 2
#define SEC_TS_MODE_SPONGE_SINGLE_TAP 4
#define SEC_TS_MODE_SPONGE_AOD 8
#define SEC_TS_MODE_SPONGE_PRESS 16
struct sec_cmd_data { int cmd_param[3], cmd_state; };
struct platform {
 int lowpower_mode, support_fod, enabled, pocket_mode, ed_enable, fod_lp_mode, power_state;
 struct {int press_prop;} fod_data;
 void (*stop_device)(void *);
};
struct stm_ts_data {
 struct sec_cmd_data sec;
 struct platform *plat_data;
 int probe_done, trusted_touch_enabled;
};
#define container_of(s,t,m) ((t *)(s))
#define atomic_read(x) (*(x))
static int fault, lock, exits, writes, results, errors;
#define mutex_lock(x) (++lock)
#define mutex_unlock(x) (--lock)
#define sec_cmd_set_default_result(s)
#define sec_cmd_set_cmd_exit(s) (++exits)
#define sec_cmd_set_cmd_result(s,b,n) (results += strcmp(b,"OK")==0 ? 1 : strcmp(b,"NG")==0 ? 2 : 3)
#define stm_ts_set_custom_library(t) (writes++, fault==1 ? -5 : 1)
#define stm_ts_set_press_property(t) (fault==2 ? -5 : 1)
#define stm_ts_set_fod_finger_merge(t)
'''
for name in names:
    code += function('stm_cmd.c', 'static void '+name+'_enable(void *device_data)\n{')+'\n'
code += 'static void (*cmd[])(void *) = {'+', '.join(n+'_enable' for n in names)+'};'
code += r'''
int main(void) {
 for (int i=0;i<5;i++) {
  struct platform p = {.enabled=1,.support_fod=1,.power_state=SEC_INPUT_STATE_POWER_ON};
  struct stm_ts_data t = {.plat_data=&p, .probe_done=1};
  for (int step=0;step<7;step++) {
   t.sec.cmd_param[0]=step==3 ? 2 : 1;
   p.power_state=step==4 ? SEC_INPUT_STATE_POWER_OFF : SEC_INPUT_STATE_POWER_ON;
   t.probe_done=step!=5;
   t.trusted_touch_enabled=step==6;
   fault=step==1 ? 2 : step==2 ? 0 : 1;
   exits=results=writes=0;
   cmd[i](&t.sec);
   int defer=step==4 || (step==5 && i>0 && i<4) || (step==6 && i==4);
   int expected=step==3 || (!defer && (fault==1 || (fault==2 && i==4))) ? 2 : 1;
   if (results!=expected || t.sec.cmd_state!=expected || exits!=1 || lock ||
       writes!=(!defer && step!=3) || p.lowpower_mode!=(1<<i)) {
    printf("cmd %d step %d state %d writes %d\n",i,step,results,writes);
    errors++;
   }
  }
 }
 printf("%d failures in 35 STM command checks\n",errors);
 return !!errors;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'gestures'
    subprocess.run(['cc','-x','c','-','-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
