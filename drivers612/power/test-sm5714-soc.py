#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Replay SM5714 SOC failures with actual gauge code and battery property macro."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parent
bat = root / 'src/battery'
fg = (bat / 'fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c').read_text()
common = (bat / 'common/sec_battery.c').read_text()
sysfs = (bat / 'common/sec_battery_sysfs.c').read_text()
header = (root / 'include/linux/battery/sec_battery_common.h').read_text()


def section(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def function(text, name):
    start = text.rindex('\n', 0, text.index(' ' + name + '(')) + 1
    return text[start:text.index('\n}', start) + 2] + '\n'


code = r"""
#include <errno.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#define pr_info(...)
#define pr_err(...)
#define SM5714_FG_ADDR_SRAM_SOC 0
#define SM5714_FG_REG_SYSTEM_STATUS 1
struct sm5714_fuelgauge_data {
    struct { int batt_soc, batt_ocv, batt_avgcurrent, top_off, volt_alert_flag, temperature; } info;
    int raw_capacity, capacity_max;
    char d_buf[64];
};
static int reads, word[2], factory, reset, resets, ocvs, failures, cases;
static int sm5714_fg_read_sram(struct sm5714_fuelgauge_data *fg, int addr)
{
    if (reads>=2) abort();
    return word[reads++];
}
#define sm5714_get_facmode() factory
#define sm5714_read_word(i, r) 0
#define sm5714_abnormal_reset_check(f) (resets++, reset)
#define sm5714_get_ocv(f) (ocvs++)
"""
code += function(fg, 'sm5714_get_soc')
code += function(fg, 'sm5714_fg_bd_log')
code += 'static void factory_init(struct sm5714_fuelgauge_data *fuelgauge) { int ret;\n'
code += section(fg, '// factory mode initial SOC make;', '// curr_cal setup') + '}\n'
code += r"""
enum power_supply_property { POWER_SUPPLY_PROP_CAPACITY };
union power_supply_propval { int intval; };
struct power_supply;
struct ops { int (*get_property)(struct power_supply *, enum power_supply_property,
                                 union power_supply_propval *); };
struct power_supply { struct ops *desc; };
struct platform { char *fuelgauge_name; };
struct sec_battery_info { struct platform *pdata; int capacity; };
static int rc, measured, missing;
static int get(struct power_supply *p, enum power_supply_property id, union power_supply_propval *v)
{
    v->intval=measured;
    return rc;
}
static struct ops ops = {get};
static struct power_supply provider = {&ops};
#define get_power_supply_by_name(n) (missing ? NULL : &provider)
#define power_supply_put(p)
"""
code += section(header, '#define psy_do_property(', '\n\n')
code += '\n'
if 'void sec_bat_update_capacity(' in common:
    code += function(common, 'sec_bat_update_capacity')
    assert common.count('sec_bat_update_capacity(battery);') == 4
    assert sysfs.count('sec_bat_update_capacity(battery);') == 2
else:
    code += 'static void sec_bat_update_capacity(struct sec_battery_info *battery) { union power_supply_propval value;\n'
    code += section(common, '/* initialize battery level*/', 'sec_bat_check_spsn_open') + '}\n'

# Include the raw diagnostic and the full-to-recharge threshold from the
# real switch bodies. The board conditions are mocked at the decision point.
code += r"""
#define SEC_FUELGAUGE_CAPACITY_TYPE_RAW 1
#define SEC_FUELGAUGE_CAPACITY_TYPE_DYNAMIC_SCALE 4
#define PAGE_SIZE 16
#define scnprintf snprintf
static int diagnostic(struct sec_battery_info *battery)
{
    char buf[PAGE_SIZE];
    int i=0;
    union power_supply_propval value={0};
    switch (0) { case 0:
"""
code += section(sysfs, 'case BATT_READ_RAW_SOC:', 'case BATT_READ_ADJ_SOC:').split(':',1)[1]
code += r"""
    }
    return atoi(buf);
}
static bool recharge(struct sec_battery_info *battery)
{
    bool have_soc;
    int soc_ref=98, voltage_now=3900, voltage_ref=4050;
    union power_supply_propval value={0};
"""
check = section(common, 'static bool sec_bat_voltage_check(', '/* Re-Charging check */')
start = check.rindex('value.intval = 0;', 0, check.rindex('voltage_now < voltage_ref'))
code += check[start:check.index('voltage_now < voltage_ref)',start)+len('voltage_now < voltage_ref)')]
code += r"""
        return true;
    return false;
}
static int raw(struct sm5714_fuelgauge_data *fuelgauge, union power_supply_propval *val)
{
    switch (0) { case 0:
"""
prop = section(fg, 'case POWER_SUPPLY_PROP_CAPACITY:', '#if defined(CONFIG_UI_SOC_PROLONGING)')
start = prop.index('/* SM5714 F/G unit')
guard = prop.rfind('if (fuelgauge->info.batt_soc < 0)', 0, start)
code += prop[guard if guard >= 0 else start:]
code += r"""
    }
    return 0;
}
static void check(const char *test, int actual, int expected)
{
    cases++;
    if (actual != expected) {
        printf("%s: got %d expected %d\n",test,actual,expected);
        failures++;
    }
}
static void sample(const char *test, int prev, int first, int second, int expected, bool cold)
{
    struct sm5714_fuelgauge_data fg={.info.batt_soc=prev};
    fg.info.volt_alert_flag = fg.info.temperature = 0;
    if (cold) { fg.info.volt_alert_flag=1; fg.info.temperature=-101; }
    word[0]=first; word[1]=second;
    reads=resets=ocvs=0;
    int result=sm5714_get_soc(&fg);
    check(test,result,expected);
    check(test,fg.info.batt_soc,expected);
    check("reset check",resets,!factory);
    check("OCV",ocvs,!reset && !factory);
    union power_supply_propval val={SEC_FUELGAUGE_CAPACITY_TYPE_RAW};
    int status=raw(&fg,&val);
    check(test,status ? status : val.intval,expected<0 ? -ENODATA : expected*10);
    sm5714_fg_bd_log(&fg);
    char expected_csv[64];
    snprintf(expected_csv,sizeof(expected_csv),"0,%d,0",expected<0 ? -1 : expected*10);
    check("CSV",strcmp(expected_csv,fg.d_buf),0);
}
int main(void)
{
    struct sm5714_fuelgauge_data initial={0}, *fuelgauge=&initial;
"""
seed = re.search(r'fuelgauge->info.batt_soc = -ENODATA;', fg)
if seed:
    code += seed.group()
code += r"""
    sample("unknown", initial.info.batt_soc, -1, -EIO, -ENODATA,false);
    sample("first valid zero", -ENODATA, 0, 0, 0,false);
    sample("prior 53",530,-1,-EIO,530,false);
    sample("prior 90",900,-EIO,-1,900,false);
    sample("real 50",900,50*256,50*256,500,false);
    sample("real zero",530,0,0,0,false);
    sample("prior zero",0,-EIO,-EIO,0,false);
    sample("valid 90",900,90*256,-1,900,false);
    sample("recover",530,-EIO,54*256,540,false);
    sample("unconfirmed jump",900,50*256,-1,900,false);
    sample("cold alert",700,-1,-1,0,true);
    sample("unconfirmed first jump",-ENODATA,90*256,-EIO,-ENODATA,false);
    sample("threshold",850,90*256,0,900,false);
    check("delta 50 reads",reads,1);
    sample("above threshold",849,90*256,89*256,890,false);
    check("delta 51 reads",reads,2);
    sample("high SOC adjustment",999,100*256,-1,999,false);
    reset=-1;
    sample("reset",900,50*256,50*256,900,false);
    sample("reset error",530,-1,-1,530,false);
    sample("reset first reading",-ENODATA,90*256,90*256,-ENODATA,false);
    reset=0; factory=1; word[0]=-EIO;
    initial.info.batt_soc=530; reads=0;
    factory_init(&initial);
    check("factory init preserves prior",initial.info.batt_soc,530);
    initial.info.batt_soc=-ENODATA; reads=0;
    factory_init(&initial);
    check("factory init unknown",initial.info.batt_soc,-ENODATA);
    word[0]=50*256; reads=0;
    factory_init(&initial);
    check("factory init valid",initial.info.batt_soc,500);
    sample("factory hold",900,80*256,-EIO,900,false);
    sample("factory unknown recovery",-ENODATA,80*256,80*256,800,false);
    struct sec_battery_info battery={.capacity=50};
    rc=-ENODATA; sec_bat_update_capacity(&battery);
    check("bootstrap",battery.capacity,50);
    check("diagnostic missing",diagnostic(&battery),-ENODATA);
    check("recharge missing",recharge(&battery),0);
    rc=0; measured=90; sec_bat_update_capacity(&battery);
    check("known",battery.capacity,90);
    rc=-EIO; sec_bat_update_capacity(&battery);
    check("provider error",battery.capacity,90);
    missing=1; sec_bat_update_capacity(&battery);
    check("provider missing",battery.capacity,90);
    missing=0; ops.get_property=NULL; sec_bat_update_capacity(&battery);
    check("getter missing",battery.capacity,90);
    ops.get_property=get; rc=1; measured=53; sec_bat_update_capacity(&battery);
    check("positive success",battery.capacity,53);
    rc=0; measured=0; sec_bat_update_capacity(&battery);
    check("empty",battery.capacity,0);
    check("diagnostic zero",diagnostic(&battery),0);
    check("recharge empty",recharge(&battery),1);
    measured=98; check("recharge boundary",recharge(&battery),0);
    measured=5000; check("diagnostic valid",diagnostic(&battery),5000);
    printf("%d/%d failed\n",failures,cases);
    return failures!=0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run(['cc', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                    '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
