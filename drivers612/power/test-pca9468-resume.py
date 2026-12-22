#!/usr/bin/env python3
"""Exercise the actual PCA9468 PM callbacks against a simulated delayed work timer."""
from pathlib import Path
import subprocess, sys, tempfile
source = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent / 'src/battery/charger/pca9468_charger/pca9468_charger.c'
s = source.read_text()
a = s.rindex('#if defined(CONFIG_PM)', 0, s.index('static int pca9468_charger_suspend('))
callbacks = s[a:s.index('#else\n#define pca9468_charger_suspend',a)]+'#endif\n'
if 'static void pca9468_arm_timer(' in s:
    assert s.count('schedule_delayed_work(&pca9468->timer_work') == 2
    assert s.count('cancel_delayed_work(&pca9468->timer_work') == 2
    assert 'rtc_read_time(' not in s
    callbacks = s[s.index('static void pca9468_arm_timer('):s.index('/* Stop Charging */')] + callbacks
    callbacks += '#define GUARDED 1\n'
stub = r"""
#include <stdio.h>
#include <stdbool.h>
#include <limits.h>
#include <assert.h>
typedef unsigned long long u64;
#define CONFIG_PM 1
#define CONFIG_RTC_HCTOSYS 1
#define TIMER_ID_NONE 0
#define jiffies_to_nsecs(t) ((t)*TICK_NSEC)
#define spin_lock_irqsave(l,f) do { f=0; mutex_lock(l); } while(0)
#define spin_unlock_irqrestore(l,f) mutex_unlock(l)
#define TICK_NSEC 4000000ULL
#define DIV_ROUND_UP_ULL(n,d) (((n)+(d)-1)/(d))
#define READ_ONCE(v) (v)
#define time_after(a,b) ((long)((b)-(a))<0)
#define pr_info(...)
#define dev_get_drvdata(d) ((d)->p)
struct timer_list { unsigned long expires; bool pending; };
struct delayed_work { struct timer_list timer; bool queued; };
struct pca9468_charger {
    struct delayed_work timer_work;
    int lock,timer_id;
    unsigned long last_update_time,timer_period;
    int timer_lock; u64 timer_deadline_ns;
    bool resume_timer, timer_suspended;
};
struct device { struct pca9468_charger *p; };
static u64 now;
static unsigned long jiffies, rtc, delay;
static int arms;
static u64 ktime_get_boottime_ns(void) { return now; }
static int get_current_time(unsigned long *t) { if (!rtc) return -5; *t=rtc; return 0; }
static unsigned long msecs_to_jiffies(unsigned int n) { return (n+3UL)/4; }
static bool timer_pending(struct timer_list *t) { return t->pending; }
static void mutex_lock(int *l) { assert(!(*l)++); }
static void mutex_unlock(int *l) { assert(!--*l); }
static bool cancel_delayed_work(struct delayed_work *w) {
    bool active=w->timer.pending || w->queued;
    w->timer.pending=w->queued=false;
    return active;
}
static bool schedule_delayed_work(struct delayed_work *w, unsigned long ticks) {
    if (w->timer.pending || w->queued) return false;
    delay=ticks; arms++; w->timer.expires=jiffies+ticks;
    w->timer.pending=!!ticks; w->queued=!ticks;
    return true;
}
"""
cases = r"""
#ifndef GUARDED
static void pca9468_arm_timer(struct pca9468_charger *p) {
    schedule_delayed_work(&p->timer_work,msecs_to_jiffies(p->timer_period));
}
static void pca9468_cancel_timer(struct pca9468_charger *p) {
    cancel_delayed_work(&p->timer_work);
}
#endif
static int checks, bad;
static void check(const char *label, bool ok) {
    checks++;
    if (!ok) { bad++; printf("FAIL %s arms=%d ticks=%lu\n",label,arms,delay); }
}
static void run(const char *label, unsigned long clock, int ticks, unsigned sleep,
                bool stop, bool replace, int expect) {
    struct pca9468_charger p={.timer_id=1,.last_update_time=1700000000,.timer_period=1000};
    struct device dev={&p};
    jiffies=ULONG_MAX-13; rtc=clock; now=10000000000ULL;
    if (ticks>=0) { p.timer_period=ticks*4; pca9468_arm_timer(&p); }
    arms=0; delay=ULONG_MAX;
    pca9468_charger_suspend(&dev);
    check("cancel",!p.timer_work.timer.pending && !p.timer_work.queued && !p.lock);
    now+=sleep*1000000ULL;
    if (stop) p.timer_id=TIMER_ID_NONE;
    if (replace) { pca9468_cancel_timer(&p); p.timer_period=68; pca9468_arm_timer(&p); }
    pca9468_charger_resume(&dev);
    check(label,!p.lock && (expect<0 ? !arms : arms==1 && delay==expect));
    if (ticks==250 && expect==200) {
        pca9468_charger_suspend(&dev);
        now+=300000000ULL;
        pca9468_charger_resume(&dev);
        check("second resume",arms==2 && delay==125);
    }
}
int main(void) {
    run("rollback",1699996400,250,200,false,false,200);
    run("read failure",0,250,200,false,false,200);
    run("forward",1700004000,125,200,false,false,75);
    run("expired",1700000002,250,2000,false,false,0);
    run("sub-tick",1700000000,2,7,false,false,1);
    run("idle",1700000000,-1,20,false,false,-1);
    run("queued",1700000000,0,20,false,false,0);
    run("cancelled",1700000000,125,200,true,false,-1);
    run("replacement",1700000000,125,200,false,true,17);
    struct pca9468_charger p={.timer_id=1,.timer_period=1000};
    struct device dev={&p};
    pca9468_arm_timer(&p);
    p.timer_period=8;
    pca9468_arm_timer(&p);
    pca9468_charger_suspend(&dev);
    now+=100000000ULL;
    arms=0;
    pca9468_charger_resume(&dev);
    check("failed requeue preserves deadline", arms==1 && delay==225);
    pca9468_charger_suspend(&dev);
    pca9468_cancel_timer(&p);
    arms=0;
    pca9468_charger_resume(&dev);
    check("cancel after suspend", !arms && !p.timer_lock);
    pca9468_charger_suspend(&dev);
    p.timer_period=1000;
    pca9468_arm_timer(&p);
    check("running worker parked", !arms);
    now+=2000000000ULL;
    pca9468_charger_resume(&dev);
    check("running worker expired", arms==1 && delay==0);
    pca9468_charger_suspend(&dev);
    pca9468_cancel_timer(&p);
    arms=0;
    p.timer_period=5000000;
    pca9468_arm_timer(&p);
    p.timer_period=68;
    pca9468_arm_timer(&p);
    now+=2000000000ULL;
    pca9468_charger_resume(&dev);
    check("parked duplicate preserves long deadline",arms==1 && delay==1249500);
    printf("%d checks, %d failures\n",checks,bad);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'pm'
    subprocess.run(['cc','-Werror','-x','c','-','-o',exe],input=stub+callbacks+cases,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
