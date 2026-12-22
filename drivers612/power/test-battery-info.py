# SPDX-License-Identifier: GPL-2.0
"""#10578: charge_counter follows the SOC read of the same pass, and the CISD check
does not ask SM5714 for aged-cell capacity or RC0, which it does not implement."""
from pathlib import Path
import subprocess
import sys
import tempfile

common = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent/'src/battery/common'
bat = (common/'sec_battery.c').read_text()
cisd = (common/'sec_cisd.c').read_text()

start = bat.index('battery->current_max = value.intval;', bat.index('void sec_bat_get_battery_info('))
start = bat.index('\n', start) + 1
block = bat[start:bat.index('/* voltage information */', start)]

start = cisd.index('pcisd->data[CISD_DATA_CAP_MIN_PER_DAY] = val.intval;')
start = cisd.index('\n', start) + 1
aged = cisd[start:cisd.index('if (battery->temperature > pcisd->data[CISD_DATA_BATT_TEMP_MAX])', start)]
aged = aged[:aged.rindex('\n\t}')]	# closes the enclosing branch

code = r'''
#include <assert.h>
#include <string.h>
#define IS_ENABLED(x) 0
#define dev_info(...)
#define SEC_BAT_CURRENT_EVENT_SKIP_HEATING_CONTROL 1
#define is_wireless_type(x) 0
#define POWER_SUPPLY_STATUS_FULL 4
#define sec_bat_get_temperature_info(b) ((void)0)
enum { POWER_SUPPLY_PROP_ENERGY_NOW, POWER_SUPPLY_PROP_CHARGE_COUNTER, POWER_SUPPLY_PROP_CAPACITY };
enum { SEC_BATTERY_CAPACITY_AGEDCELL = 4, SEC_BATTERY_CAPACITY_RC0 = 7 };
enum { CISD_DATA_CAP_NOM, CISD_DATA_RC0 };
struct value { int intval; };
struct pdata { const char *fuelgauge_name; };
struct bat { struct pdata *pdata; void *dev; int capacity, charge_counter, current_event,
	     cable_type, wc_tx_enable, status; };
struct stats { int data[2]; };

/* SM5714: CAPACITY refreshes the cached raw value that CHARGE_COUNTER is computed from. */
static int cache = 500, fresh = 600, queries;
#define psy_do_property(name, op, prop, v) do {					\
	if ((prop) == POWER_SUPPLY_PROP_CAPACITY) { cache = fresh; (v).intval = cache / 10; } \
	else if ((prop) == POWER_SUPPLY_PROP_CHARGE_COUNTER) (v).intval = 4500 * cache;	\
	else { queries++; if ((v).intval == SEC_BATTERY_CAPACITY_RC0) (v).intval = -1; }	\
} while (0)
static void sec_bat_update_capacity(struct bat *battery)
{
	struct value v = {0};
	psy_do_property(0, get, POWER_SUPPLY_PROP_CAPACITY, v);
	battery->capacity = v.intval;
}
static void info(struct bat *battery)
{
	struct value value = {0};
''' + block + r'''
}
static int check(struct bat *battery, struct stats *pcisd)
{
	struct value val = {0};
	int ret = 0;
''' + aged + r'''
	return 1;
}
int main(void)
{
	struct pdata sm = { "sm5714-fuelgauge" }, other = { "other-fuelgauge" };
	struct bat b = { .pdata = &sm };
	struct stats s = {{ -2, -2 }};

	info(&b);
	assert(b.capacity == 60);
	assert(b.charge_counter == 4500 * 600);		/* not the previous sample */

	assert(check(&b, &s) == 1);			/* the rest of the CISD check still runs */
	assert(queries == 0 && s.data[0] == -2 && s.data[1] == -2);
	b.pdata = &other;				/* other gauges keep stock behaviour */
	assert(check(&b, &s) == 0 && queries == 2);
	return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp)/'t')
    subprocess.run(['cc', '-w', '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
print('PASS battery info: charge_counter order and SM5714 CISD queries')
