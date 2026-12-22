# SPDX-License-Identifier: GPL-2.0
"""Verify initial OCV history provenance and measurement fallback."""
from pathlib import Path
import tempfile
import subprocess
import sys

fg = (Path(sys.argv[1]) if len(sys.argv)>1 else
      Path(__file__).parent/'src/battery/fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c').read_text()
start = fg.find('static int sm5714_voltage_iocv(')
if start < 0:
    start = fg.index('int sm5714_fg_calculate_iocv(')
end = fg.index('\n}',fg.index('int sm5714_fg_calculate_iocv('))+2
code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#define FG_INIT_B_LEN 7
#define FG_TABLE_LEN 23
#define DISCHARGE_TABLE 0
#define SM5714_FG_ADDR_SRAM_START_LB_V 0
#define SM5714_FG_ADDR_SRAM_START_CB_V 32
#define MAXVAL(a,b) ((a)>(b)?(a):(b))
#define MINVAL(a,b) ((a)<(b)?(a):(b))
#define pr_info(...)
#define pr_err(...)
struct sm5714_fuelgauge_data {
    struct { int battery_table[1][24]; } info;
};
static int aux, injected_mv, reads, fail, fallback;
#define sm5714_get_vbat(f) (fallback++,injected_mv)
#define sm5714_read_word(f,r) aux
static int history(int addr)
{
    if (++reads==fail) return -EIO;
    return addr&16 ? 0 : 7800;
}
#define sm5714_fg_read_sram(f,r) history(r)
"""
code += fg[start:end]
code += r"""
int main(void)
{
    struct sm5714_fuelgauge_data fg={.info.battery_table={{5120,[22]=8800}}};
    int bad=0, cases=0;
    for (aux=-4095;aux<=65535;aux++) {
        int n=aux<0 ? 0 : aux>>12;
        int length=n<3 ? 0 : (n>8?8:n)*2+((aux&2048)?16:0);
        for (fail=0;fail<=length;fail++) {
            for (int err=0;err<2;err++) {
                injected_mv=err ? -EIO : 3900;
                reads=fallback=0;
                cases++;
#ifdef NO_SHORT_GUARD
                if (aux>=0 && n<3) {bad++;continue;}
#endif
                int result=sm5714_fg_calculate_iocv(&fg);
                if (length && !fail)
                    bad+=result!=7800 || reads!=length || fallback;
                else
                    bad+=result!=(err?-EIO:7987) || fallback!=1 || (!length && reads);
            }
        }
    }
    printf("iocv %d/%d failures\n",bad,cases);
    return !!bad;
}
"""
if 'roop_max < 3' not in fg[start:end]:
    code = '#define NO_SHORT_GUARD\n' + code
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'test'
    subprocess.run(['cc','-x','c','-', '-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
