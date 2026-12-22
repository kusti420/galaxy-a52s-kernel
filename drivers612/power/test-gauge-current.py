# SPDX-License-Identifier: GPL-2.0
"""Exercise current refresh and both public properties against signed faults."""
from pathlib import Path
import tempfile
import subprocess
import sys

fg = (Path(sys.argv[1]) if len(sys.argv)>1 else
      Path(__file__).parent/'src/battery/fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c').read_text()
start = fg.index('static int sm5714_get_curr(')
code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdbool.h>
#define pr_err(...)
#define pr_info(...)
enum { SM5714_FG_ADDR_SRAM_CURRENT, SM5714_FG_ADDR_SRAM_CURRENT_AVG,
       SM5714_FG_REG_SYSTEM_STATUS, SM5714_FG_REG_AUX_STAT };
enum { POWER_SUPPLY_PROP_CURRENT_NOW, POWER_SUPPLY_PROP_CURRENT_AVG };
#define SEC_BATTERY_CURRENT_UA 1
struct sm5714_fuelgauge_data {
    struct { int flag_chg_status, batt_current, batt_avgcurrent; } info;
    bool current_valid;
};
struct value { int intval; };
static int reg[4];
#define sm5714_read_word(f,r) reg[r]
#define sm5714_fg_read_sram(f,r) reg[r]
"""
code += fg[start:fg.index('\n}',start)+2]
code += r"""
static int get(struct sm5714_fuelgauge_data *fuelgauge, int prop, struct value *val)
{
    switch(prop) {
"""
code += fg[fg.index('case POWER_SUPPLY_PROP_CURRENT_NOW:'):fg.index('/* Full Capacity */',fg.index('case POWER_SUPPLY_PROP_CURRENT_NOW:'))]
code += r"""
    }
    return 0;
}
int main(void)
{
    int bad=0, cases=0;
    for (int i=0;i<4;i++)
        for (int sample=-4095;sample<=65535;sample++)
            for (int ua=0;ua<=1;ua++) {
                struct sm5714_fuelgauge_data fg={{0, 77, -99},true};
                reg[0]=2044; reg[1]=0x8000+2044; reg[2]=4096; reg[3]=32;
                reg[i]=sample;
                for (int p=0;p<=1;p++) {
                    int raw=reg[p];
                    int expected=(raw&32767)*1000/2044;
                    if (raw&32768) expected=-expected;
                    else if (!(reg[3]&32)) expected=0;
                    if (reg[3]&1024) expected=expected*25/10;
                    if (reg[2]&32768) expected=0;
                    struct value val={ua};
                    int rc=get(&fg,p,&val);
                    cases++;
                    if (sample<0)
                        bad+=rc>=0 || fg.info.batt_current!=77 || fg.info.batt_avgcurrent!=-99;
                    else
                        bad+=rc!=0 || val.intval!=expected*(ua?1000:1);
                }
            }
    printf("current %d/%d failures\n",bad,cases);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'test'
    subprocess.run(['cc','-x','c','-', '-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
