"""Host regression for F086. Compile the actual worker and sysfs store with a fake clock."""
import re
import subprocess
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parent / "src/stm"
core, fn, cmd = [(src / f"stm_{name}.c").read_text() for name in ("core", "fn", "cmd")]


def function(text, name):
    return re.search(r"^(?:static )?(?:void|ssize_t) " + name + r"\([^;{}]*\)\s*\{.*?^\}",
                     text, re.M | re.S)[0]


def section(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


lock = "mutex_lock(&ts->modechange);"
unlock = "mutex_unlock(&ts->modechange);"
cancel = "cancel_delayed_work(&ts->work_print_info);"
opened = section(core, cancel, "mutex_lock(&ts->switching_mutex);")
if unlock in opened:
    start = core.rindex(lock, 0, core.index(cancel))
    opened = section(core[start:], lock, "mutex_lock(&ts->switching_mutex);")
activate = section(core[core.index("int stm_ts_input_open("):], lock, "ts->plat_data->enabled = true;")
activate += "ts->plat_data->enabled = true; " + unlock
closed = section(core[core.index("void stm_ts_input_close("):], lock, "sec_input_print_info(")
assert unlock not in closed and cancel in closed
boot = section(fn[fn.index("/* reinit */", fn.index("void stm_ts_read_info_work")):],
               "if (ts->plat_data->shutdown_called)", "if (ts->change_flip_status)")
assert "cancel_delayed_work_sync(&ts->work_print_info);" in core
period, = set(re.findall(r"#define TOUCH_PRINT_INFO_DWORK_TIME\s+(\d+)", (src / "stm_reg.h").read_text()))
code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <pthread.h>
struct device {int unused;};
struct device_attribute {int unused;};
struct sec_cmd_data {bool cmd_is_running;};
struct work_struct {int unused;};
struct delayed_work {struct work_struct work;};
struct pdata {bool shutdown_called, enabled; int power_state, print_info_cnt_open, print_info_cnt_release;};
struct stm_ts_data {
    struct pdata *plat_data;
    struct sec_cmd_data sec;
    pthread_mutex_t modechange;
    struct delayed_work work_print_info;
    int sensitivity_mode;
    int (*stm_ts_write)(struct stm_ts_data *, unsigned char *, int, unsigned char *, int);
};
static struct pdata pd = {.enabled=true, .power_state=1};
static struct stm_ts_data obj = {.plat_data=&pd, .modechange=PTHREAD_MUTEX_INITIALIZER};
static struct stm_ts_data *ts = &obj;
static int now, due=-1, reads, failures, fail_write;
static bool block;
static pthread_barrier_t gate;
static void temperature(void) {
    reads++;
    if (block) { pthread_barrier_wait(&gate); pthread_barrier_wait(&gate); }
}
static int write_mock(struct stm_ts_data *t, unsigned char *a, int b, unsigned char *c, int d) {
    return fail_write;
}
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define dev_get_drvdata(d) (&obj.sec)
#define mutex_lock pthread_mutex_lock
#define mutex_unlock pthread_mutex_unlock
#define lockdep_assert_held(m) assert(pthread_mutex_trylock(m)==EBUSY)
#define input_info(...)
#define input_err(...) ((void)0)
#define sec_input_print_info(...)
#define sec_input_set_temperature(...) temperature()
#define SEC_INPUT_STATE_POWER_OFF 0
#define STM_TS_CMD_SENSITIVITY_MODE 1
#define sec_delay(x)
#define kstrtoul(s,b,p) (*(p)=strtoul(s,NULL,b),0)
#define msecs_to_jiffies(x) (x)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define cancel_delayed_work(w) (due=-1)
#define schedule_delayed_work(w,d) do { if (due<0) due=now+(d); } while(0)
#define schedule_work(w) schedule_delayed_work(w,0)
"""
code += f"#define TOUCH_PRINT_INFO_DWORK_TIME {period}\n"
if "void stm_ts_queue_print_info_locked(" in fn:
    code += function(fn, "stm_ts_queue_print_info_locked") + "\n"
code += function(fn, "stm_ts_print_info_work") + "\n" + function(cmd, "sensitivity_mode_store")
code += "\nstatic void boot(void) {\n" + boot + "}\n"
code += "static void reopen(void) {" + activate + "\n" + opened + "}\n"
code += "static void stop(void) {\n" + closed + "mutex_unlock(&ts->modechange); }\n"
code += r"""
static void *dispatch(void *arg) {
    assert(due==now);
    due=-1;
    stm_ts_print_info_work(&obj.work_print_info.work);
    return NULL;
}
static void advance(int ms) {
    int end=now+ms;
    while (due>=0 && due<=end) { now=due; dispatch(NULL); }
    now=end;
}
static void expect(const char *test, int delta, bool pending) {
    int start=reads;
    advance(60000);
    bool ok=reads-start==delta && (pending ? due==now+30000 : due==-1);
    printf("%s %s reads=%d pending=%d\n",ok?"PASS":"FAIL",test,reads-start,due>=0);
    failures+=!ok;
}
static void store(const char *s) {
    assert(sensitivity_mode_store(NULL,NULL,s,1)==(fail_write?fail_write:1));
}
static void overlap(const char *mode) {
    pthread_t thread;
    reopen();
    block=true;
    assert(!pthread_create(&thread,NULL,dispatch,NULL));
    pthread_barrier_wait(&gate);
    if (!mode) stop();
    else if (*mode=='R') { stop(); reopen(); }
    else if (*mode=='S') {
        mutex_lock(&ts->modechange);
        pd.shutdown_called=true;
        mutex_unlock(&ts->modechange);
    } else store(mode);
    pthread_barrier_wait(&gate);
    assert(!pthread_join(thread,NULL));
    block=false;
}
int main(void) {
    pthread_barrier_init(&gate,NULL,2);
    obj.stm_ts_write=write_mock;
    boot(); expect("boot",3,true);
    stop(); expect("pending close",0,false);
    overlap(NULL); expect("close during temperature",0,false);
    reopen(); expect("resume",3,true);
    overlap("R"); expect("reopen before callback exits",3,true);
    for (int i=1;i<=2;i++) {
        overlap(i==1?"1":"2"); expect("sensitivity during temperature",0,false);
        stop(); reopen(); boot(); expect("sensitivity remains active",0,false);
        fail_write=-EIO; store("0"); expect("failed disable",0,false);
        fail_write=0; store("0"); expect("disable",2,true);
    }
    fail_write=-EIO; store("1"); expect("failed enable",2,true);
    stop(); store("1"); expect("closed write failure",0,false);
    fail_write=0; store("0"); expect("closed disable",0,false);
    boot(); expect("closed boot callback",0,false);
    reopen(); obj.sec.cmd_is_running=true; expect("busy",0,true);
    obj.sec.cmd_is_running=false; overlap("S"); expect("shutdown",0,false);
    return !!failures;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "test"
    subprocess.run(["cc", "-pthread", "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    raise SystemExit(subprocess.run([exe], timeout=10).returncode)
