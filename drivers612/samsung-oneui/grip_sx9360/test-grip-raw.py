#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Replay each incomplete SX9360 measurement through the real raw_data path."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("sx9360.c")
s = source.read_text()
start = s.index("static void sx9360_get_gain(")
sample = s[start:s.index("static int sx9360_set_mode", start)]
start = s.index("static ssize_t sx9360_raw_data_show(")
raw = s[start:s.index("\n}", start) + 2]
code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include "sx9360_reg.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef int32_t s32;
typedef int16_t s16;
typedef int64_t s64;
#define pr_info(...)
#define usleep_range(...)
#define dev_get_drvdata(dev) ((dev)->data)
#define PAGE_SIZE 4096
struct sx9360_p {
    int read_mutex, dgain_m, again_m, diff_cnt;
    s32 useful, capMain, useful_avg, sum_useful, sum_diff;
    s16 avg, diff, diff_avg;
    u16 offset;
};
struct device { struct sx9360_p *data; };
struct device_attribute;
static void mutex_lock(int *m) { if ((*m)++) abort(); }
static void mutex_unlock(int *m) { if (--(*m)) abort(); }
static int fail_reg=-1, result, hits, zero, busy;
static int sx9360_i2c_read(struct sx9360_p *d, u8 reg, u8 *ptr)
{
    if (!d->read_mutex) abort();
    if (busy && reg==SX9360_STAT_REG) {
        busy--;
        *ptr=1;
        return 2;
    }
    if (reg==fail_reg) {
        hits++;
        return result;
    }
    *ptr=zero ? 0 : reg==SX9360_REGDIFFMSBPHM ? 100 :
         reg==SX9360_REGUSEMSBPHM ? 1 : 0;
    return 2;
}
"""
code += re.search(r"^#define DIFF_READ_NUM\s+\d+", s, re.M)[0] + "\n"
code += sample + raw + r"""
static int read_raw(struct sx9360_p *d, char *buf)
{
    struct device dev={d};
    int ret=sx9360_raw_data_show(&dev,NULL,buf);
    if (d->read_mutex) abort();
    return ret;
}
int main(void)
{
    const int regs[]={SX9360_AFEPARAM1PHM_REG,SX9360_PROXCTRL0PHM_REG,
        SX9360_STAT_REG,SX9360_REGDIFFMSBPHM,SX9360_REGDIFFLSBPHM,
        SX9360_REGUSEMSBPHM,SX9360_REGUSELSBPHM,SX9360_REGOFFSETMSBPHM,
        SX9360_REGOFFSETLSBPHM,SX9360_REGAVGMSBPHM,SX9360_REGAVGLSBPHM};
    int bad=0, total=0;
    (void)setup_reg;
    char buf[PAGE_SIZE];
    const char *normal="58,256,0,25600,0\n";
    for (int i=0;i<11;i++) for (int j=0;j<3;j++) {
        struct sx9360_p d={.useful_avg=77,.diff_avg=88};
        for(int n=0;n<9;n++)
            if(read_raw(&d,buf)<=0 || strcmp(buf,normal)) abort();
        fail_reg=regs[i]; result=(int[]){1,0,-EIO}[j]; hits=0;
        busy=fail_reg==SX9360_STAT_REG;
        strcpy(buf,"unwritten");
        int ret=read_raw(&d,buf);
        int failed=ret>=0 || !hits || d.diff_cnt!=9 || d.useful_avg!=77 ||
            d.diff_avg!=88 || strcmp(buf,"unwritten");
        if(failed) printf("reg=%02x transfer=%d ret=%d count=%d avg=%d raw=%s",
                          fail_reg,result,ret,d.diff_cnt,d.useful_avg,buf);
        bad+=failed; total++;
        fail_reg=-1;
        bad+=!!(read_raw(&d,buf)<=0 || strcmp(buf,normal) || d.diff_cnt ||
                d.useful_avg!=256 || d.diff_avg!=25600);
        total++;
        // Rearm needs only the independent difference pair.
        fail_reg=regs[i]; hits=0;
        s16 diff=123;
        bool valid=sx9360_sample(&d,&diff);
        bool expected=fail_reg!=SX9360_REGDIFFMSBPHM && fail_reg!=SX9360_REGDIFFLSBPHM;
        bad+=!!(!hits || valid!=expected || diff!=(expected?25600:123) || d.read_mutex);
        total++;
        fail_reg=-1;
        // A bad first read must leave the entire diagnostic cache untouched.
        struct sx9360_p fresh={.capMain=11,.useful=12,.offset=13,.diff=14,.avg=15};
        fail_reg=regs[i]; hits=0;
        ret=read_raw(&fresh,buf);
        bad+=!!(ret>=0 || !hits || fresh.diff_cnt || fresh.capMain!=11 ||
                fresh.useful!=12 || fresh.offset!=13 || fresh.diff!=14 || fresh.avg!=15);
        total++;
        fail_reg=-1;
    }
    struct sx9360_p a={0}, b={.useful_avg=1,.diff_avg=1};
    for(int n=0;n<10;n++) {
        zero=0;
        if(read_raw(&a,buf)<=0 || strcmp(buf,normal)) abort();
        zero=1;
        if(read_raw(&b,buf)<=0 || strcmp(buf,"0,0,0,0,0\n")) abort();
    }
    bad+=!!(a.useful_avg!=256 || a.diff_avg!=25600 || b.useful_avg || b.diff_avg);
    total++;
    printf("raw_data and rearm failures %d/%d\n",bad,total);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp) / "check")
    subprocess.run(["cc", "-Wall", "-Werror", "-Wno-unused-function", "-I",
                    str(source.parent), "-x", "c", "-", "-o", exe], input=code,
                   text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
