#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Replay real SX9360 register setup, enable, zero recovery and IRQ delivery."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
s = (root / 'sx9360.c').read_text()


def block(start, end):
    return s[s.index(start):s.index(end, s.index(start))]


def func(name):
    start = s.rindex('\n', 0, s.index(' sx9360_' + name + '(')) + 1
    return s[start:s.index('\n}', start) + 2] + '\n'


code = r"""
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>
#include "sx9360_reg.h"
#define pr_info(...)
#define pr_err(...)
#define I2C_M_WR 0
#define I2C_M_RD 1
#define ST_CAL_MODE 0
#define REL_MISC 1
#define REL_X 2
#define WRITE_ONCE(x,v) ((x)=(v))
#define atomic_read(x) (*(x))
#define atomic_set(x,v) (*(x)=(v))
#define mutex_lock pthread_mutex_lock
#define mutex_unlock pthread_mutex_unlock
#define ktime_get_boottime() 1
#define ktime_to_ns(x) (x)
#define ktime_sub(x,y) ((x)-(y))
#define dev_get_drvdata(d) ((d)->data)
#define container_of(w,t,f) ((t *)((char *)(w)-offsetof(t,f)))
#define input_sync(i)
#define sx9360_st_event(...)
#define sx9360_read_register(d)
typedef unsigned char u8;
typedef unsigned short u16;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;
#define usleep_range(a,b)
#define READ_ONCE(v) (v)
struct i2c_msg { int addr,flags,len; void *buf; };
struct client { int addr,adapter; };
struct work_struct { int n; };
struct delayed_work { struct work_struct work; };
struct sx9360_p {
    struct client *client;
    struct delayed_work init_work,irq_work;
    pthread_mutex_t mode_mutex,read_mutex;
    int again_m,dgain_m,offset,capMain,avg,useful,rearm_pending;
    int enable_requested,enable,irq,input,init_done,state,detect_threshold,diff,diff_avg,diff_cnt,useful_avg;
    int touch_pending,skip_data,is_unknown_mode,debug_zero_count,abnormal_mode,max_diff,irq_count,motion,first_working;
    struct { int cal[1],touch,release,comp,none,conv_only,nirq_high,en_on,en_off,en_since,en_ns,zero_reset; } st;
};
struct device { struct sx9360_p *data; };
struct device_attribute;
static int irq,wake,nreports,reports[256],err=1,failed;
static u8 regs[256],near;
static bool pause_init;
static int short_reg=-1;
static pthread_barrier_t entered,resume_init,cancel_entered;
static void msleep(int n) {
    if (pause_init && n==300) {
        pthread_barrier_wait(&entered);
        pthread_barrier_wait(&resume_init);
    }
}
static void input_report_rel(int i,int event,int value) {
    if (event==REL_MISC) reports[nreports++]=value;
}
static void enable_irq(int x) { irq++; }
static void enable_irq_wake(int x) { wake++; }
static void disable_irq(int x) { irq--; }
static void disable_irq_wake(int x) { wake--; }
static int kstrtou8(const char *s,int base,u8 *v) { *v=*s-'0'; return 0; }
static int sample=25600,short_result=1;
static int sx9360_get_nirq_state(struct sx9360_p *d) { return !regs[SX9360_IRQSTAT_REG]; }
static int i2c_transfer(int a,struct i2c_msg *msg,int n) {
    u8 *p=msg[0].buf,reg=p[0];
    if (n==2) {
        if(reg==short_reg) return short_result;
        if(reg==SX9360_REGDIFFMSBPHM) regs[reg]=sample>>8;
        if(reg==SX9360_REGDIFFLSBPHM) regs[reg]=sample;
        *(u8*)msg[1].buf=reg==SX9360_STAT_REG?near:regs[reg];
        if(reg==SX9360_IRQSTAT_REG) regs[reg]=0;
    } else {
        if(reg==SX9360_IRQ_ENABLE_REG && p[1] && err!=1) return err;
        if(reg==SX9360_SOFTRESET_REG) memset(regs,0,sizeof(regs));
        regs[reg]=p[1];
    }
    return n;
}
"""
code += block('#define IDLE ', '#define TYPE_USB')
for name in ['i2c_write','i2c_read','read_irqstate','initialize_register','initialize_chip',
             'set_offset_calibration','send_event']:
    code += func(name)
code += block('static void sx9360_get_gain', 'static int sx9360_set_mode')
code += block('static int sx9360_set_mode', 'static void sx9360_set_debug_work')
code += func('enable_store')
code += block('static void sx9360_touch_process', 'static void sx9360_check_first_working')
code += func('resync_touch')
code += 'static void zero(struct sx9360_p *data) { int ret; u8 value=0;\n'
code += block('/* Zero Detect Defence code', 'schedule_delayed_work(&data->debug_work')
code += r"""
}
static struct client c;
static struct sx9360_p d={.client=&c,.read_mutex=PTHREAD_MUTEX_INITIALIZER,.mode_mutex=PTHREAD_MUTEX_INITIALIZER};
static struct device dev={.data=&d};
static int set(int on) { return sx9360_enable_store(&dev,NULL,on?"1":"0",1); }
static void check(bool ok,const char *what) {
    printf("%s %s\n",ok?"PASS":"FAIL",what);
    failed+=!ok;
}
static bool enabled(int on) {
    return d.enable==on && irq==on && wake==on && regs[SX9360_IRQ_ENABLE_REG]==14*on;
}
static void edge(bool touched) {
    near=touched?SX9360_STAT_PROXSTAT_FLAG:0;
    regs[SX9360_IRQSTAT_REG]=touched?SX9360_IRQSTAT_TOUCH_FLAG:SX9360_IRQSTAT_RELEASE_FLAG;
    if(irq && (regs[SX9360_IRQ_ENABLE_REG]&regs[SX9360_IRQSTAT_REG]))
        sx9360_irq_work_func(&d.irq_work.work);
}
static void *reset(void *p) {
    regs[SX9360_GNRLCTRL0_REG]=0;
    d.debug_zero_count=ZERO_DETECT_TIME;
    zero(&d);
    return NULL;
}
static void *disable(void *p) { pthread_barrier_wait(&cancel_entered); set(0); return NULL; }
int main(void) {
    sx9360_init_work_func(&d.init_work.work);
    check(enabled(0),"disabled startup");
    check(set(1)==1 && enabled(1),"enable");
    near=SX9360_STAT_PROXSTAT_FLAG;
    reset(NULL);
    check(enabled(1) && d.st.zero_reset==1 && d.st.en_on==1 && d.st.en_off==0,"reset restores mask without host re-enable");
    check(d.state==ACTIVE,"resample after reset");
    int n=nreports;
    edge(false); edge(true); edge(false);
    check(nreports==n+3 && reports[n]==2 && reports[n+1]==1 && reports[n+2]==2,"release touch release");
    set(1);
    check(enabled(1) && d.st.en_on==1,"idempotent enable");
    set(0); reset(NULL);
    check(enabled(0),"disabled recovery");
    set(1);
    sx9360_init_work_func(&d.init_work.work);
    check(enabled(1),"enable preceding delayed initialization");
    pthread_t t,u;
    pthread_barrier_init(&entered,NULL,2);
    pthread_barrier_init(&resume_init,NULL,2);
    pthread_barrier_init(&cancel_entered,NULL,2);
    pause_init=true;
    pthread_create(&t,NULL,reset,NULL);
    pthread_barrier_wait(&entered);
    int locked=pthread_mutex_trylock(&d.mode_mutex);
    if(!locked) pthread_mutex_unlock(&d.mode_mutex);
    pthread_create(&u,NULL,disable,NULL);
    pthread_barrier_wait(&cancel_entered);
    pthread_barrier_wait(&resume_init);
    pthread_join(t,NULL);
    pthread_join(u,NULL);
    pause_init=false;
    check(locked==EBUSY && enabled(0),"disable racing reset stays disabled");
    for(int i=0;i<2;i++) {
        err=i?-EREMOTEIO:0;
        n=nreports;
        check(set(1)==(i?-EREMOTEIO:-EIO) && enabled(0) && nreports==n,"mask write failed or short");
        d.debug_zero_count=0;
        zero(&d);
        check(enabled(0),"still failing, no host irq");
        err=1;
        zero(&d);
        check(enabled(1),"first healthy tick retries failed initial mask write");
        set(0);
    }
    err=1;
    set(1);
    err=-EIO;
    reset(NULL);
    check(enabled(0),"failed rearm does not advertise enabled");
    err=1;
    d.debug_zero_count=ZERO_DETECT_TIME;
    zero(&d);
    check(enabled(1),"next healthy check honors requested enable");
    int count=d.st.zero_reset;
    short_reg=SX9360_GNRLCTRL0_REG;
    d.debug_zero_count=ZERO_DETECT_TIME;
    zero(&d);
    check(d.st.zero_reset==count,"short control read cannot trigger reset");
    short_reg=SX9360_STAT_REG;
    n=nreports;
    reset(NULL);
    check(nreports==n,"short status read does not fabricate a release");
    short_reg=-1;
    err=-EIO; reset(NULL);
    set(0); err=1;
    d.debug_zero_count=ZERO_DETECT_TIME; zero(&d);
    check(enabled(0),"disable cancels pending rearm");
    short_reg=SX9360_IRQSTAT_REG;
    check(set(1)==-EIO && enabled(0),"failed pending clear cannot arm");
    short_reg=-1;
    d.debug_zero_count=0;
    zero(&d);
    check(enabled(1),"first healthy tick retries failed initial status read");
    check(set(1)==1 && enabled(1),"enable after failed rearm");
    set(0);
    err=-EIO;
    check(set(1)==-EIO && enabled(0),"fail before cancellation");
    set(0);
    err=1;
    for (int tick=0;tick<10;tick++) zero(&d);
    check(enabled(0),"disable cancels failed initial enable");
    set(0);
    d.detect_threshold=7938;
    set(1);
    int regs_to_fail[]={SX9360_REGDIFFMSBPHM,SX9360_REGDIFFLSBPHM,SX9360_STAT_REG};
    for(int k=0;k<3;k++) for(int rc=-1;rc<2;rc++) {
        sample=8000; near=SX9360_STAT_PROXSTAT_FLAG;
        d.state=ACTIVE; short_reg=regs_to_fail[k]; short_result=rc;
        n=nreports; reset(NULL); sx9360_resync_touch(&d);
        check(nreports==n && d.state==ACTIVE,"incomplete rearm preserves held grip");
        short_reg=-1; sample=7938; sx9360_resync_touch(&d);
        check(d.state==IDLE,"healthy retry respects exact threshold");
        short_reg=regs_to_fail[k]; sample=25600; reset(NULL);
        short_reg=-1; sx9360_resync_touch(&d);
        check(d.state==ACTIVE,"near recovers without second edge");
    }
    sample=7937; reset(NULL);
    check(d.state==IDLE,"healthy rearm below threshold");
    short_reg=SX9360_STAT_REG; reset(NULL);
    short_reg=-1; edge(true); n=nreports; sx9360_resync_touch(&d);
    check(d.state==ACTIVE && nreports==n,"new IRQ supersedes rearm");
    short_reg=SX9360_STAT_REG; reset(NULL); set(0);
    short_reg=-1; n=nreports; sx9360_resync_touch(&d);
    check(nreports==n,"no pending report after disable");
    set(1); n=nreports; sx9360_resync_touch(&d);
    check(nreports==n && d.state==IDLE,"healthy enable supersedes old sample");
    set(0);
    return !!failed;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run(['cc','-std=gnu11','-pthread','-fsanitize=undefined','-fno-sanitize-recover=all',
                    '-I',root,'-x','c','-','-o',exe],input=code,text=True,check=True)
    subprocess.run([exe],check=True,timeout=10)

probe = func("probe")
assert probe.index("mutex_init(&data->mode_mutex)") < probe.index("disable_irq(data->irq)") < probe.index("sysfs_create_group")
assert probe.index("free_irq(") < probe.index("cancel_delayed_work_sync(&data->irq_work)") < probe.index("mutex_destroy(")
assert "mode_mutex" not in func("interrupt_thread")
print("PASS probe publication and IRQ drain ordering")
