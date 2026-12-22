"""Replay USB supply, attribute creation and PDIC ordering with real driver callbacks."""
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).with_name('a52sxq_usb_moisture.c').read_text()
state = src[src.index('static struct power_supply *usb_psy'):src.index('static int water_now(')]
callbacks = src[src.index('static void water_uevent_fn'):src.index('static int __init')]
stub = r'''
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
struct power_supply { struct { int kobj; } dev; } usb;
struct notifier_block { int dummy; };
struct work_struct { void (*fn)(struct work_struct *); bool queued; };
typedef struct { int id, attach; } PD_NOTI_ATTACH_TYPEDEF;
#define PDIC_NOTIFY_ID_WATER 1
#define NOTIFY_DONE 0
#define PDIC_NOTIFY_DEV_INITIAL 0
#define DECLARE_WORK(n,f) struct work_struct n = { f, false }
#define DECLARE_DELAYED_WORK DECLARE_WORK
#define DEFINE_SPINLOCK(n) int n
#define spin_lock_irqsave(l,f) do { (f)=0; if ((*(l))++) abort(); } while(0)
#define spin_unlock_irqrestore(l,f) do { if ((f) || --(*(l))) abort(); } while(0)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define schedule_work(w) ((w)->queued=true)
#define schedule_delayed_work(w,d) schedule_work(w)
#define KOBJ_CHANGE 0
#define pr_info(...)
#define pr_warn(...)
static int available, pdic=1, wet=1, replay=-1, fail, events, last=-1, during=-1;
static int dev_attr_moisture_detected, dev_attr_moisture_detection_enabled;
static struct power_supply *power_supply_get_by_name(const char *s) { return available ? &usb : NULL; }
static int device_create_file(void *d, int *a) { return fail && a==&dev_attr_moisture_detection_enabled; }
static void device_remove_file(void *d,int *a) {}
static int get_pdic_device(void) { return pdic; }
static int (*notify)(struct notifier_block *,unsigned long,void *);
static void edge(int v) {
    PD_NOTI_ATTACH_TYPEDEF n={1,v};
    wet=v;
    if (notify) notify(NULL,0,&n);
}
static int pdic_notifier_register(struct notifier_block *n,typeof(notify) fn,int id) {
    notify=fn;
    if (replay>=0) { int saved=wet; edge(replay); wet=saved; }
    return 0;
}
static int water_now(void) {
    int v=wet;
    if (during>=0) { edge(during); during=-1; }
    return v;
}
static int kobject_uevent_env(int *k,int action,char **env) {
    if (sscanf(env[0],"POWER_SUPPLY_MOISTURE_DETECTED=%d",&last)!=1) abort();
    events++;
    return 0;
}
'''
cases = r'''
static void drain(void) {
    if (water_uevent_work.queued) {
        water_uevent_work.queued=false;
        water_uevent_fn(NULL);
    }
}
#define CASE(x) (!strcmp(argv[1],x))
#define EXPECT(n,v) do { if (events!=(n) || last!=(v)) { printf("%s expected %d/%d got %d/%d\n",argv[1],n,v,events,last); return 1; } } while(0)
int main(int argc,char **argv) {
    available=CASE("files") || CASE("ready") || CASE("usb-first");
    fail=CASE("files");
    pdic=!CASE("usb-first");
    if (CASE("replay") || CASE("ready")) replay=1;
    bind_fn(NULL);
    if (!CASE("ready")) {
        edge(1);
        if (CASE("dry")) edge(0);
        if (!CASE("queued") && !CASE("stale")) drain();
        EXPECT(0,-1);
        if (CASE("stale")) wet=0;
        if (CASE("disabled")) detection_enabled=false;
        if (CASE("race-dry")) during=0;
        if (CASE("race-wet")) { wet=0; during=1; }
        available=pdic=1; fail=0;
        if (CASE("exhaust")) {
            wet=-EIO; bind_tries=299; bind_work.queued=false;
            bind_fn(NULL); drain(); EXPECT(0,-1);
            if (bind_work.queued) return 3;
            edge(1); drain(); EXPECT(1,1); return 0;
        }
        if (CASE("retry")) {
            wet=-EIO;
            bind_work.queued=false;
            bind_fn(NULL); drain();
            EXPECT(0,-1);
            if (!bind_work.queued) return 2;
            wet=1;
        }
        bind_fn(NULL);
    }
    drain();
    if (CASE("disabled") || CASE("dry") || CASE("stale") || CASE("race-dry")) {
        EXPECT(0,-1);
    } else {
        EXPECT(1,1);
        edge(1); drain(); EXPECT(1,1);
        edge(0); drain(); EXPECT(2,0);
        edge(1); drain(); EXPECT(3,1);
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'bind'
    subprocess.run(['clang','-std=gnu11','-Wall','-Werror','-x','c','-','-o',exe],
                   input=stub+state+callbacks+cases, text=True, check=True)
    names = 'early replay ready usb-first files dry queued stale disabled race-dry race-wet retry exhaust'.split()
    failed = [name for name in names if subprocess.run([exe,name]).returncode]
    print(f'{len(failed)}/{len(names)} failed', failed)
    raise SystemExit(bool(failed))
