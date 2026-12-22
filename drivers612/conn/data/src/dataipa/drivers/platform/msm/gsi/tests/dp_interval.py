# SPDX-License-Identifier: GPL-2.0-only
"""Run the actual GSI debug callbacks with a controlled 250 Hz tick source."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
def extract(file, start, end="\n}"):
    src = (root / file).read_text()
    i = src.index(start)
    return src[i:src.index(end, i) + len(end)]

src = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
static unsigned long jiffies;
#define jiffies_to_msecs(x) ((uint32_t)((x)*4UL))
#define jiffies64_to_msecs(x) ((uint64_t)(x)*4UL)
#define __user
#define TERR(...) ((void)0)
#define copy_from_user(d,s,n) (memcpy(d,s,n), 0)
#define kstrtos32(s,b,p) (sscanf(s,"%d",p)!=1)
#define kstrtos32_from_user(s,n,b,p) kstrtos32(s,b,p)
#define cancel_delayed_work_sync(w) ((void)0)
#define queue_delayed_work(...) ((void)0)
#define gsi_dbg_create_stats_wq() 0
#define gsi_dbg_destroy_stats_wq() ((void)0)
#define mutex_lock(p) (++locks)
#define mutex_unlock(p) (--locks)
static int locks;
struct file;
static char dbg_buff[32];
""" + extract("gsi.h", "struct gsi_chan_dp_stats {", "\n};") + r"""
struct gsi_chan_ctx {
    struct { struct gsi_chan_dp_stats dp; } stats;
    struct { int max_re_expected; } props;
    bool allocated, enable_dp_stats;
};
static struct {
    struct gsi_chan_ctx chan[2];
    int max_ch, num_ch_dp_stats;
} device, *gsi_ctx = &device;
""" + extract("gsi.c", "void gsi_update_ch_dp_stats(") + extract(
    "gsi_dbg.c", "static ssize_t gsi_enable_dp_stats(") + extract(
    "gsi_dbg.c", "static ssize_t gsi_rst_stats(") + r"""
static int failures;
#define check(label, actual, expected) do { \
    unsigned long value = (actual); \
    printf("%s %lu expected %lu\n", label, value, (unsigned long)(expected)); \
    failures += value != (expected); \
} while (0)
#define toggle(s) check(s, gsi_enable_dp_stats(NULL,s,2,NULL), 2)
#define reset(s) check("reset " s, gsi_rst_stats(NULL,s,strlen(s),NULL),strlen(s))
int main(void) {
    struct gsi_chan_ctx *c = device.chan;
    device.max_ch = 2;
    c[0].allocated = c[1].allocated = true;
    c[0].props.max_re_expected = 12;
    jiffies = (1UL << 32) - 7;
    toggle("+0");
    jiffies += 3;
    gsi_update_ch_dp_stats(c, 1);
    jiffies += 3;
    gsi_update_ch_dp_stats(c, 0);
    check("control", c->stats.dp.empty_time, 12);
    jiffies += 3;
    gsi_update_ch_dp_stats(c, 0);
    check("wrap", c->stats.dp.empty_time, 12);
    c->stats.dp.empty_time = 0;
    toggle("-0");
    jiffies += 50000;
    toggle("+1");
    toggle("+0");
    jiffies += 3;
    gsi_update_ch_dp_stats(c, 0);
    check("resume", c->stats.dp.empty_time, 12);
    check("low", c->stats.dp.ch_below_lo, 4);
    jiffies += 50;
    gsi_update_ch_dp_stats(c, 5);
    gsi_update_ch_dp_stats(c, 9);
    check("mid", c->stats.dp.ch_below_hi, 1);
    check("high", c->stats.dp.ch_above_hi, 1);
    jiffies += 7;
    gsi_update_ch_dp_stats(c, 0);
    check("new maximum", c->stats.dp.empty_time, 28);
    reset("0");
    jiffies += 3;
    gsi_update_ch_dp_stats(c, 0);
    check("single reset", c->stats.dp.empty_time, 12);
    reset("-1");
    jiffies += 3;
    gsi_update_ch_dp_stats(c + 1, 0);
    check("all reset", c[1].stats.dp.empty_time, 12);
    jiffies += (1UL << 30) + 1;
    gsi_update_ch_dp_stats(c + 1, 0);
    check("long interval", c[1].stats.dp.empty_time, (1UL << 32) + 4);
    check("lock balance", locks, 0);
    printf("failures %d\n", failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "dp"
    subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-Werror", "-x", "c",
                    "-", "-o", exe], input=src, text=True, check=True)
    subprocess.run([exe], check=True)
