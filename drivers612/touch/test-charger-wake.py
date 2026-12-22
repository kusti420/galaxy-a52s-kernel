"""Run the actual wired notifier and PM hooks against a recording STM bus."""
from pathlib import Path
import tempfile
import subprocess
import sys

root = Path(__file__).resolve().parent / "src/stm"
def source(name):
    if len(sys.argv) == 1:
        return (root/name).read_text()
    return subprocess.check_output(["git","show",sys.argv[1]+":drivers612/touch/src/stm/"+name],text=True)

fn, core = map(source, ("stm_fn.c", "stm_core.c"))
def extract(src, name):
    start = src.index(name+"(")
    return src[src.rindex("\n",0,start)+1:src.index("\n}",start)+2]

start = fn.rindex("\n", 0, fn.index("int stm_ts_set_wirecharger_mode(")) + 1
end = fn.index("\n#if IS_ENABLED(CONFIG_VBUS_NOTIFIER)",start)
op = extract(core,"stm_ts_input_open").split("== SEC_INPUT_STATE_LPM) {")[1].split("sec_input_set_grip_type")[0]
init = core.split("stm_ts_set_wirelesscharger_mode(ts);")[1].split("stm_ts_set_cover_type")[0]
code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
typedef unsigned char u8;
typedef int vbus_status_t;
enum {STATUS_VBUS_LOW, STATUS_VBUS_HIGH, SEC_INPUT_STATE_LPM, SEC_INPUT_STATE_POWER_ON};
#define TYPE_WIRE_CHARGER_NONE 0
#define TYPE_WIRE_CHARGER 1
#define STM_TS_BIT_CHARGER_MODE_NORMAL 0
#define STM_TS_BIT_CHARGER_MODE_WIRE_CHARGER 1
#define STM_TS_CMD_SET_GET_WIRECHARGER_MODE 49
#define SEC_INPUT_STATE_POWER_OFF 0
#define SEC_ERROR -1
#define input_err(...)
#define input_info(...)
#define container_of(n,t,m) ((t *)(n))
#define reinit_completion(p) (*(p)=0)
#define complete_all(p) (*(p)=1)
#define completion_done(p) (*(p))
#define mutex_lock(p) assert(!(*(p))++)
#define mutex_unlock(p) assert(--(*(p))==0)
#define TO_TOUCH_MODE 0
#define IS_ERR_OR_NULL(p) (!(p))
#define flush_work(w) ((void)(w))
static int irq_depth;
#define disable_irq(n) (irq_depth++)
#define enable_irq(n) (irq_depth--)
struct notifier_block {int unused;};
struct stm_ts_data {
 struct notifier_block vbus_nb;
 int charger_mutex,charger_mode,charger_pending;
 int modechange,irq; bool pm_irq_masked;
 struct sec_ts_plat_data {int power_state, shutdown_called, resume_done;
 void *irq_workqueue; int irq_work;
 void (*lpmode)(struct stm_ts_data *,int);} *plat_data;
 int (*stm_ts_write)(struct stm_ts_data *,u8 *,int,u8 *,int);
};
static int calls, applied, fail, expect, errors;
#define check(x) do { if(!(x)){printf("FAIL %s\n",#x); errors++;} }while(0)
static int record(struct stm_ts_data *t,u8 *a,int n,u8 *d,int m){
 assert(*a==49 && n==1 && m==1);
 calls++;
 if(fail || !t->plat_data->resume_done) return -5;
 applied=*d; return 0;
}
static void normal(struct stm_ts_data *t,int mode){
 check(applied==expect);
 t->plat_data->power_state=SEC_INPUT_STATE_POWER_ON;
}
""" + fn[start:end] + extract(fn,"stm_ts_vbus_notification") + extract(core,"stm_ts_pm_suspend") + extract(core,"stm_ts_pm_resume") + """
static void open_panel(struct stm_ts_data *ts){""" + op + """
}
static void reset_panel(struct stm_ts_data *ts){""" + init + """
}
""" + r"""
int main(void){
 struct stm_ts_data t={0};
 typeof(*t.plat_data) p={.resume_done=1,.lpmode=normal};
 t.plat_data=&p; t.stm_ts_write=record;
 #define notify(x) stm_ts_vbus_notification(&t.vbus_nb,0,&(int){x})
 for(int i=0;i<4;i++){
   expect=1-(i&1); applied=!expect; calls=0;
   p.power_state=SEC_INPUT_STATE_LPM;
   stm_ts_pm_suspend(&t);
   if(i>=2) notify(!expect);
   notify(expect); notify(42);
   check(calls==0);
   stm_ts_pm_resume(&t);
   check(applied==expect && calls==1);
   open_panel(&t); check(calls==1);
 }
 calls=0; notify(1); check(applied==1 && calls==1);
 stm_ts_pm_resume(&t); check(calls==1);
 fail=1; notify(0); stm_ts_pm_resume(&t);
 fail=0; expect=0; open_panel(&t); check(applied==0);
 p.power_state=0; calls=0; notify(1); stm_ts_pm_resume(&t); check(!calls);
 p.power_state=SEC_INPUT_STATE_POWER_ON;
 reset_panel(&t); check(calls==1 && applied==1);
 applied=0; reset_panel(&t); check(calls==2 && applied==1);
 fail=1; notify(0); fail=0; reset_panel(&t); check(applied==0);
 calls=0; reset_panel(&t); check(!calls);
 fail=1; notify(1); fail=0; p.shutdown_called=1;
 calls=0; notify(0); stm_ts_pm_resume(&t); check(!calls);
 printf("%d failures\n",errors); return errors!=0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = tmp+"/charger"
    subprocess.run(["cc","-Wall","-Werror","-x","c","-","-o",exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
