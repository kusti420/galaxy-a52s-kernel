# SPDX-License-Identifier: GPL-2.0
"""Replay the charge estimate across missing SOC, real zero and charge limits."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent
k4 = (root/'drivers').exists()
src = (root/('drivers' if k4 else 'src')/'battery/common/sec_battery_ttf.c').read_text()
hdr = (root/'include/linux/battery/sec_battery_common.h').read_text()
code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define pr_info(...)
#define pr_err(...)
#define pr_debug(...)
#define SEC_FUELGAUGE_CAPACITY_TYPE_DYNAMIC_SCALE 3
enum power_supply_property { POWER_SUPPLY_PROP_CAPACITY };
union power_supply_propval { int intval; };
struct power_supply;
struct ops { int (*get_property)(struct power_supply *, enum power_supply_property,
                                 union power_supply_propval *); };
struct power_supply { struct ops *desc; };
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
struct sec_cv_slope { int fg_current, soc, time; };
struct sec_ttf_data { struct sec_cv_slope *cv_data;
    int cv_data_length, ttf_capacity, timetofull, old_timetofull; };
struct pdata { char *fuelgauge_name; };
struct sec_battery_info { struct sec_ttf_data *ttf_d; struct pdata *pdata; int fs, capacity; };
#define is_full_capacity(fs) (fs)
#define get_full_capacity(fs) (fs)
"""
start = hdr.index('#define psy_do_property(')
code += hdr[start:hdr.index('\n})',start)+3]+'\n'
if k4:
    code += src[src.index('int sec_calc_ttf('):src.index('void sec_bat_calc_time_to_full(')]
    code += 'static void update(struct sec_battery_info *battery) { int charge=2960;\n'
    end = src.index('dev_info(battery->dev', src.index('void sec_bat_calc_time_to_full('))
    code += src[src.rindex('if (is_full_capacity(',0,end):end] + '}\n'
else:
    code += src[src.index('static int get_cc_cv_time'):src.index('int sec_get_ttf_standard_curr')]
    code += src[src.index('static int check_ttf_valid'):src.index('static void init_ttf')]
    code += 'static void update(struct sec_battery_info *battery) { int charge=2960, ttf;\n'
    start = src.index('ttf = sec_calc_ttf(')
    code += src[start:src.index('dev_info(',start)] + '}\n'
code += r"""
int main(void)
{
    struct sec_cv_slope curve[]={{1903,719,2760},{1500,800,2080},{430,1000,0}};
    struct sec_ttf_data t={curve,3,3900,-1,-1};
    struct pdata p={"gauge"};
    struct sec_battery_info b={&t,&p,0,50};
    int bad=0, cases=0;
    for (b.fs=0;b.fs<=80;b.fs+=80) {
        int sub=b.fs ? 2080 : 0;
        #define sample(x) do {update(&b); cases++; bad+=(t.timetofull!=(x));} while (0)
        rc=-ENODATA;
        sample(-1);
        rc=0;
        sample(6229-sub);
        measured=500;
        sample(3856-sub);
        measured=800;
        sample(2140-sub);
        for (rc=-4095;rc<0;rc++)
            sample(-1);
        missing=1;
        sample(-1);
        missing=0; ops.get_property=NULL;
        sample(-1);
        ops.get_property=get;
        sample(2140-sub);
        measured=0;
#ifdef SMOOTH
        sample(2140-sub);
#endif
        sample(6229-sub);
    }
    printf("TTF %d/%d failures\n",bad,cases);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'test'
    subprocess.run(['cc', '-DK4' if k4 else '-DSMOOTH', '-x','c','-', '-o',exe],
                   input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
