# SPDX-License-Identifier: GPL-2.0
"""Verify voltage recovery, jig selection and reset decisions."""
from pathlib import Path
import tempfile
import subprocess
import sys

fg = (Path(sys.argv[1]) if len(sys.argv)>1 else
      Path(__file__).parent/'src/battery/fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c').read_text()

def function(name):
    start = fg.rindex('\n',0,fg.index(' '+name+'('))+1
    return fg[start:fg.index('\n}',start)+2]+'\n'


code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdbool.h>
#define pr_err(...)
#define pr_info(...)
enum { SM5714_FG_ADDR_SRAM_VBAT, SM5714_FG_ADDR_SRAM_VBAT_AVG, SM5714_FG_ADDR_SRAM_VSYS };
enum { VEMPTY_MODE_SW_VALERT, VEMPTY_MODE_SW_RECOVERY };
#define INIT_CHECK_MASK 0x1000
#define DISABLE_RE_INIT 0x1000
struct battery_data { int sw_v_empty_recover_vol; };
struct sm5714_fuelgauge_data {
    struct { int batt_voltage, batt_avgvoltage; } info;
    bool isjigmoderealvbat;
    struct battery_data *battery_data;
    int vempty_mode;
};
static int sys, factory, rearm, reg[3], first;
#define sm5714_read_word(f,r) (first ? (first=0,4096) : sys)
#define sm5714_fg_read_sram(f,r) reg[r]
#define sm5714_get_facmode() factory
#define sm5714_fg_fuelalert_init(f,r) rearm++
"""
for name in ['sm5714_fg_check_reg_init_need','sm5714_get_vbat','sm5714_fg_set_jig_mode_real_vbat']:
    code += function(name)
code += r"""
int main(void)
{
    struct battery_data b={3480};
    struct sm5714_fuelgauge_data fg={.battery_data=&b};
    int bad=0, cases=0;
    for (sys=-4095;sys<=65535;sys++) {
        int need=sm5714_fg_check_reg_init_need(&fg);
        cases++;
        bad+=sys<0 ? need>=0 : need!=!(sys&4096);
        first=1;
        int rc=sm5714_fg_set_jig_mode_real_vbat(&fg,0);
        cases++;
        bad+=sys<0 ? rc>=0 || fg.isjigmoderealvbat :
            rc || fg.isjigmoderealvbat!=!!(sys&32768);
        for (factory=0;factory<=1;factory++)
            for (int jig=0;jig<=1;jig++)
                for (int err=0;err<=1;err++) {
                    fg.isjigmoderealvbat=jig;
                    fg.info.batt_voltage=3380;
                    fg.vempty_mode=VEMPTY_MODE_SW_VALERT;
                    reg[0]=err ? -EIO : 6540;
                    reg[2]=err ? -EIO : 8720;
                    rearm=0;
                    int mv=sm5714_get_vbat(&fg);
                    int vsys=(sys&32768) ? jig : factory;
                    cases++;
                    if (err || sys<0)
                        bad+=mv>=0 || rearm || fg.vempty_mode || fg.info.batt_voltage!=3380;
                    else
                        bad+=mv!=(vsys?3500:3300) || rearm!=vsys || fg.vempty_mode!=vsys;
                }
    }
    printf("voltage %d/%d failures\n",bad,cases);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'test'
    subprocess.run(['cc','-x','c','-', '-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
