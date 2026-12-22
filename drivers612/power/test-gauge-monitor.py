# SPDX-License-Identifier: GPL-2.0
"""Replay monitor cache publication with fresh zeros and unavailable samples."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent
k4 = (root/'drivers').exists()
src = (root/('drivers' if k4 else 'src')/'battery/common/sec_battery.c').read_text()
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

#define SEC_BATTERY_VOLTAGE_MV 0
#define SEC_BATTERY_CURRENT_MA 1
enum { POWER_SUPPLY_PROP_VOLTAGE_NOW, POWER_SUPPLY_PROP_VOLTAGE_AVG,
       POWER_SUPPLY_PROP_CURRENT_NOW, POWER_SUPPLY_PROP_CURRENT_AVG };
struct pdata { char *fuelgauge_name; };
struct sec_battery_info { struct pdata *pdata; int voltage_now, voltage_avg, current_now, current_avg; };
"""
start = hdr.index('#define psy_do_property(')
code += hdr[start:hdr.index('\n})',start)+3]+'\n'

import re
sites = list(re.finditer(r'battery->((?:current|voltage)_(?:now|avg)) = value.intval;',src))
assert len(sites)==(6 if k4 else 7)
code += r"""
int main(void)
{
    struct sec_battery_info data={0}, *battery=&data;
    int bad=0, cases=0;
    union power_supply_propval value;
    for (rc=-4095;rc<=0;rc++)
        for (missing=0;missing<=1;missing++)
            for (measured=-1;measured<=1;measured++) {
"""
for site in sites:
    start = src.rindex('value.intval = SEC_BATTERY_',0,site.start())
    field = site.group(1)
    body = src[start:site.end()]
    assert body.count('psy_do_property')==1 and 'fuelgauge_name' in body
    code += f'data.{field}=42;\n{body}\ncases++; bad+=data.{field}!=((rc || missing) ? 42 : measured);\n'
code += r"""
            }
    printf("monitor %d/%d failures\n",bad,cases);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'test'
    subprocess.run(['cc', '-DK4' if k4 else '-DSMOOTH', '-x','c','-', '-o',exe],
                   input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
