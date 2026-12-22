#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay STM power and lifecycle code with counted consumer votes on the host."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("src")
common = (root / "sec_common_fn.c").read_text()
core = (root / "stm/stm_core.c").read_text()
power = common[common.index("EXPORT_SYMBOL(sec_input_pinctrl_configure);") +
               len("EXPORT_SYMBOL(sec_input_pinctrl_configure);"):common.index("EXPORT_SYMBOL(sec_input_power);")]
start_stop = core[core.index("int stm_ts_stop_device("):core.index("static int stm_ts_hw_init(")]
probe = core[core.index("static int stm_ts_hw_init("):]
probe = probe[:probe.index("#if IS_ENABLED(CONFIG_TOUCHSCREEN_STM_SPI)")]
unwind = core.split("ret = stm_ts_hw_init(ts);", 1)[1].split("stm_ts_get_custom_library(ts);", 1)[0]
assert unwind.index("stm_ts_release(ts);") < unwind.index("return ret;")
release = core.split("void stm_ts_release(struct stm_ts_data *ts)", 1)[1].split("\n}", 1)[0]
assert release.index("->power(&ts->client->dev, false)") < release.index("regulator_put(")
start = start_stop.split("int stm_ts_start_device(", 1)[1]
opened = core[core.index("int stm_ts_input_open("):]
opened = opened[opened.index("ret = ts->plat_data->start_device(ts);"):opened.index("if (ts->fix_active_mode)")]

src = r"""
#include <errno.h>
#include <stdio.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char u8;
struct mutex { int held; };
#define mutex_init(m) ((m)->held=0)
#define mutex_destroy(m) ((void)(m))
#define mutex_lock(m) do { if ((m)->held++) abort(); } while(0)
#define mutex_unlock(m) do { if (--(m)->held) abort(); } while(0)
struct device { struct sec_ts_plat_data *platform_data; void *res; };
static int oom;
#define devres_find(d,fn,m,p) ((d)->res)
#define devres_alloc(fn,n,g) ((void)(fn), oom ? NULL : calloc(1,n))
#define devres_get(d,r,m,p) ((d)->res=(r))
struct sec_ts_plat_data {
    int avdd, dvdd, power_state, touch_noise_status;
    bool power_enabled, not_support_io_ldo, regulator_boot_on, unuse_dvdd_power, enabled;
    int (*power)(struct device *,bool), (*start_device)(void *);
};
struct client { struct device dev; };
struct stm_ts_data {
    struct client *client;
    struct sec_ts_plat_data *plat_data;
    struct mutex device_mutex, charger_mutex, switching_mutex, modechange;
};
enum { SEC_INPUT_STATE_POWER_OFF, SEC_INPUT_STATE_POWER_ON, SEC_INPUT_STATE_LPM,
       STM_TS_CMD_SENSE_ON, TOUCH_POWER_ON_DWORK_TIME=30 };
static int votes[2], fault, errors, checks, pins, irq, inits, writes, wake, n;
static char events[128];
static void event(char c) { events[n++]=c; events[n]=0; }
#define CHECK(x) do { checks++; if (!(x)) { errors++; printf("line %d %s trace=%s votes=%d/%d\n",__LINE__,#x,events,votes[0],votes[1]); } } while(0)
#define input_info(...) ((void)0)
#define input_err(...) ((void)0)
#define sec_delay(t) event((t)==1?'1':(t)==4?'4':'T')
#define disable_irq(x) (irq--)
#define enable_irq(x) (irq++)
#define disable_irq_wake(x) (wake--)
#define device_may_wakeup(d) 1
#define stm_ts_locked_release_all_finger(ts) ((void)0)
#define stm_ts_read_chip_id(ts) ((void)0)
enum { FAIL_A=1, FAIL_D=2, DROP_A=4, DROP_D=8 };
static int regulator_enable(int r) {
    event(r?'D':'A');
    if (fault & (1<<r)) return -EIO;
    CHECK(++votes[r]==1);
    return 0;
}
static int regulator_disable(int r) {
    event(r?'d':'a');
    if (fault & (4<<r)) return -EBUSY;
    CHECK(--votes[r]==0);
    return 0;
}
""" + power + start_stop + probe + r"""
    (void)retry;
    return ret;
}
static int open_path(struct stm_ts_data *ts) {
    int ret;
    mutex_lock(&ts->modechange);
    mutex_lock(&ts->switching_mutex);
    ts->plat_data->enabled=true;
    {
""" + opened + r"""
    mutex_unlock(&ts->modechange);
    return 0;
}
int main(void) {
    for (int skip=0; skip<2; skip++) {
        struct sec_ts_plat_data p={.dvdd=1,.not_support_io_ldo=skip,
            .power=sec_input_power,.start_device=stm_ts_start_device};
        struct client c={.dev.platform_data=&p};
        struct device *d=&c.dev;
        struct stm_ts_data ts={.client=&c,.plat_data=&p};
        votes[0]=votes[1]=0;
        oom=1;
        CHECK(sec_input_power(d,true)==-ENOMEM);
        oom=0;
        sec_input_power(d,false);
        for(int boot=0;boot<2;boot++) {
            n=0;
            p.regulator_boot_on=boot;
            fault=FAIL_A;
            CHECK(stm_ts_hw_init(&ts)==-EIO && !pins && !p.power_state);
            CHECK(!votes[0] && !votes[1]);
            fault=0;
            n=0;
            CHECK(stm_ts_hw_init(&ts)==0 && pins && p.power_state);
            CHECK(sec_input_power(d,true)==0);
            CHECK(sec_input_power(d,false)==0);
            CHECK(sec_input_power(d,false)==0);
            CHECK(!strcmp(events, skip?(boot?"Aa":"ATa"):(boot?"D1Aa4d":"D1ATa4d")));
            p.power_state=0;
            votes[0]=votes[1]=0; /* Isolate old-driver failures. */
        }
        for(int f=1;f<=8;f*=2) for(int next=0;next<2;next++) {
            if(skip && (f==FAIL_D || f==DROP_D)) continue;
            n=0;
            if(f>=DROP_A) CHECK(!sec_input_power(d,true));
            fault=f;
            CHECK(sec_input_power(d,f<DROP_A)==(f>=DROP_A?-EBUSY:-EIO));
            CHECK(p.power_enabled==(f==DROP_A));
            CHECK(votes[0]==(f==DROP_A) && votes[1]==(!skip && f>=DROP_A));
            fault=0;
            CHECK(!sec_input_power(d,next));
            CHECK(!sec_input_power(d,false));
            CHECK(!votes[0] && !votes[1]);
            votes[0]=votes[1]=0;
        }
        if(!skip) for(int next=0;next<2;next++) {
            n=0;
            fault=FAIL_A|DROP_D;
            CHECK(sec_input_power(d,true)==-EIO && !p.power_enabled);
            CHECK(!votes[0] && votes[1]==1);
            fault=0;
            CHECK(!sec_input_power(d,next));
            CHECK(!sec_input_power(d,false));
            CHECK(!votes[0] && !votes[1]);
            votes[0]=votes[1]=0;
        }
        if (!skip) {
            /* Probe unwinds through release after an unsuccessful rollback. */
            fault=FAIL_A|DROP_D;
            CHECK(stm_ts_hw_init(&ts)==-EIO && !pins && !p.power_state);
            fault=0;
            CHECK(!sec_input_power(d,false) && !votes[0] && !votes[1]);
            votes[0]=votes[1]=0;
        }
        n=irq=writes=inits=0;
        fault=FAIL_A;
        CHECK(open_path(&ts)==-EIO && !p.enabled && !p.power_state);
        CHECK(!irq && !pins && !inits && !writes);
        fault=0;
        CHECK(!open_path(&ts) && irq==1 && inits==1 && writes==1);
        p.power_state=SEC_INPUT_STATE_LPM;
        wake=1;
        fault=DROP_A;
        CHECK(stm_ts_stop_device(&ts)==-EBUSY && !p.power_state && !irq && !wake);
        fault=0;
        CHECK(!stm_ts_stop_device(&ts) && !irq && !wake && !votes[0] && !votes[1]);
        CHECK(!ts.device_mutex.held && !ts.modechange.held && !ts.switching_mutex.held);
        free(d->res);
    }
    printf("%d checks, %d failures\n",checks,errors);
    return !!errors;
}
"""
# Replace unrelated bus and pin callbacks while keeping the power calls intact.
if src.count("ts->plat_data->pinctrl_configure(&ts->client->dev, ") != (5 if "sec_input_rails" in power else 3):
    sys.exit("Unexpected callback count for ts->plat_data->pinctrl_configure(&ts->client->dev, ")
src = src.replace("ts->plat_data->pinctrl_configure(&ts->client->dev, ", "pins = (")
if src.count("ts->plat_data->init(ts)") != 1:
    sys.exit("Unexpected callback count for ts->plat_data->init(ts)")
src = src.replace("ts->plat_data->init(ts)", "inits++")
if src.count("ts->stm_ts_command(ts, STM_TS_CMD_SENSE_OFF, false)") != 1:
    sys.exit("Unexpected callback count for ts->stm_ts_command(ts, STM_TS_CMD_SENSE_OFF, false)")
src = src.replace("ts->stm_ts_command(ts, STM_TS_CMD_SENSE_OFF, false)", "(void)0")
if src.count("ts->stm_ts_write(ts, &address, 1, NULL, 0)") != 1:
    sys.exit("Unexpected callback count for ts->stm_ts_write(ts, &address, 1, NULL, 0)")
src = src.replace("ts->stm_ts_write(ts, &address, 1, NULL, 0)", "(writes++, (void)address, 0)")
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "rails"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c",
                    "-", "-o", exe], input=src, text=True, check=True)
    result = subprocess.run([exe])
    if start.index("mutex_lock(&ts->device_mutex);") > start.index("->pinctrl_configure("):
        print("start changes pins outside the device mutex")
        sys.exit(1)
    sys.exit(result.returncode)
