# SPDX-License-Identifier: GPL-2.0
"""Run the gauge state transitions with injected signed I2C results."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / 'src'
if (root / 'drivers').exists():
    root /= 'drivers'
fg = (root / 'battery/fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c').read_text()


def function(name):
    start = fg.rindex('\n', 0, fg.index(' ' + name + '(')) + 1
    return fg[start:fg.index('\n}', start) + 2] + '\n'


code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
typedef unsigned char u8;
typedef unsigned short u16;
#define pr_info(...)
#define pr_err(...)
struct sm5714_fuelgauge_data {
    struct { int batt_soc, batt_avgcurrent, top_off, volt_alert_flag, temperature; } info;
    int is_charging, is_fuel_alerted, vempty_mode;
};
static int injected, reads, factory, bad, cases;
#define check(x) do { cases++; bad += !(x); } while (0)
#define sm5714_get_facmode() factory
#define sm5714_read_word(i,r) injected
#define sm5714_fg_read_sram(i,r) ((reads++ ? 61 : 12) << 8)
#define sm5714_abnormal_reset_check(f) 0
#define sm5714_get_ocv(f)
"""
code += function('sm5714_get_soc')
code += r"""
static void soc(void)
{
    for (injected=-4095; injected<=65535; injected++)
        for (factory=0; factory<=1; factory++) {
            struct sm5714_fuelgauge_data fg={.info.batt_soc=610};
            int expected = injected>=32768 ? 120 : 610;
            reads=0;
            check(sm5714_get_soc(&fg)==expected && fg.info.batt_soc==expected &&
                reads==(factory || injected>=32768 ? 1 : 2));
        }
}
"""
tests = ['soc']
irq = (root / 'mfd/sm/sm5714/sm5714-irq.c').read_text()
code += r"""
#define CONFIG_BATTERY_CISD 1
#define ENABLE_VL_ALARM 1
#define VEMPTY_MODE_SW 1
#define VEMPTY_MODE_SW_VALERT 2
#define sm5714_get_lpmode() lpm
#define psy_do_property(...) notices++
union power_supply_propval { int intval; };
static int lpm, notices;
"""
code += function('sm5714_fg_fuelalert_set')
code += r"""
#define FG_INT 1
#define SM5714_IRQSRC_FG 1
#define sm5714_write_word(i,r,v) (writes[w++] = (v))
static void alerts(void)
{
    for (injected=-4095; injected<=65535; injected++) {
        struct { int irq_masks_cur[2]; } parent={{0, 4}}, *sm5714=&parent;
        u8 irq_reg[2]={17,0};
        int ret, irq_src=1, writes[2], w=0;
"""
code += irq[irq.index('/* Fuel Gauge INT */'):irq.index('/* Apply masking */')]
code += r"""
        check(w==2 && writes[0]==132 && writes[1]==4 && irq_reg[0]==17 &&
              irq_reg[1]==(injected<0 ? 0 : injected&255));
        for (int mode=0; mode<=2; mode++)
            for (lpm=0; lpm<=1; lpm++)
                for (int charge=0; charge<=1; charge++) {
                    struct sm5714_fuelgauge_data fg={.is_charging=charge,
                        .is_fuel_alerted=1, .vempty_mode=mode};
                    int alert=injected>=0 && (injected&1) && !lpm && !charge;
                    notices=0;
                    sm5714_fg_fuelalert_set(&fg,0);
                    check(notices==(alert && !mode) && fg.is_fuel_alerted==(injected>=0) &&
                          fg.vempty_mode==(alert && mode ? 2 : mode));
                }
    }
}
"""
tests.append('alerts')
code += r"""
#undef sm5714_fg_read_sram
#undef sm5714_read_word
#undef sm5714_write_word
static int select_error, sram_input, written, needed, inits;
#define mutex_lock(...)
#define mutex_unlock(...)
#define SM5714_FG_ADDR_SRAM_USER_RESERV_1 0
#define SM5714_FG_REG_SRAM_RDATA 1
#define SM5714_FG_REG_SYSTEM_STATUS 2
#define sm5714_write_word(i,r,v) select_error
#define sm5714_read_word(i,r) (r==1 ? sram_input : injected)
#define sm5714_fg_write_sram(i,r,v) (written=(u16)(v))
#define sm5714_fg_check_reg_init_need(f) needed
#define sm5714_fg_reg_init(f,s) (++inits)
#define I2C_ERROR_REMAIN 4
#define JIG_CONNECTED 1
"""
code += function('sm5714_fg_read_sram')
code += function('sm5714_fg_reset_capacity_by_jig_connection')
code += r"""
static void probe(struct sm5714_fuelgauge_data *fuelgauge)
{
    int ret, error_remain;
"""
end = fg.index('// factory mode initial SOC make;')
code += fg[fg.rindex('ret = sm5714_fg_read_sram(', 0, end):end]
code += r"""
}
static void reserved(void)
{
    struct sm5714_fuelgauge_data fg={0};
    int values[]={-EIO,0,32768};
    for (select_error=0; select_error<=1; select_error++)
        for (sram_input=-4095; sram_input<=65535; sram_input++) {
            int ok=!select_error && sram_input>=0;
            for (needed=0; needed<=1; needed++) {
                inits=0;
                probe(&fg);
                check(inits==(needed || (ok && (sram_input&4))));
            }
            for (factory=0; factory<=1; factory++)
                for (int j=0;j<3;j++) {
                    injected=values[j];
                    written=-1;
                    sm5714_fg_reset_capacity_by_jig_connection(&fg);
                    int expected=(sram_input&~1) | (factory || injected>=32768);
                    check(written==(ok && (factory || injected>=0) ? expected : -1));
                }
        }
}
"""
tests.append('reserved')
code += 'int main(void){' + ''.join(name + '();' for name in tests) + r"""
    printf("gauge status %d/%d failures\n", bad, cases);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run(['cc', '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
