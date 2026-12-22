"""Replay all six-command sequences and a final shutdown. Errors retain votes."""
from pathlib import Path
import subprocess as sp
import tempfile
import sys

s = (Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/et7xx-spi.c').read_text()
code = r'''
#include <stdio.h>
#include <stdbool.h>
struct et7xx_data { int ldo_enabled, regulator_3p3, sleepPin, ldo_pin, wake_pending; };
static int fail, pin, active, votes, writes;
#define pr_err(...) ((void)0)
#define pr_info(...) ((void)0)
#define et7xx_pin_control(d,v) (active=(v),writes++)
#define usleep_range(...) ((void)0)
#define gpio_set_value(i,v) do { if ((i)==35) pin=(v); else votes=(v); writes++; } while(0)
static int regulator_enable(int rail){if(fail)return -5; votes++;return 0;}
static int regulator_disable(int rail){if(fail)return -5;votes--;return 0;}
''' + s[s.index('static void et7xx_power_control('):s.index('static ssize_t et7xx_read(')] + r'''
int main(void) {
    int bad=0;
    for (int rail=0;rail<=1;rail++) for (int seq=0;seq<4096;seq++) {
        struct et7xx_data d={0,rail,35,!rail,0};
        int held=0,awake=0;
        pin=active=votes=writes=0;
        for(int i=0;i<7;i++){
            int op=(seq>>(2*i))&3, on=op&1, old=writes;
            fail=rail && (op&2);
            int duplicate=on==held && on==awake;
            if(!fail) held=on;
            awake=on && held;
            et7xx_power_control(&d,on);
            if(votes!=held || d.ldo_enabled!=held || pin!=awake || active!=awake ||
               (duplicate && writes!=old)){
                if(!bad) printf("seq=%x step=%d votes=%d GPIO35=%d expected=%d\n",seq,i,votes,pin,awake);
                bad++;
                break;
            }
        }
    }
    printf("%d/8192 power sequences failed\n",bad);
    return !!bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    exe = Path(d)/'power'
    sp.run(['cc','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
    sys.exit(sp.run([exe]).returncode)
