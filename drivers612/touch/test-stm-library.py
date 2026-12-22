#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the STM gesture, optional dump write and metadata read on a host."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("stm", nargs="?", type=Path, default=Path(__file__).parent / "src/stm")
parser.add_argument("--k4", action="store_true", help="5.4 has no ship dump policy switch")
args = parser.parse_args()
source = (args.stm / "stm_fn.c").read_text()
start = source.index("int stm_ts_set_custom_library(")
helper = source[start:source.index("\n}", start) + 2]
code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8;
#define IS_ENABLED(x) (x)
#define input_info(...) ((void)0)
#define input_err(...) ((void)0)
#define SEC_TS_MODE_SPONGE_PRESS 16
#define SEC_TS_MODE_SPONGE_DOUBLETAP_TO_WAKEUP 32
#define SEC_TS_MODE_SPONGE_INF_DUMP 2
#define SEC_TS_MODE_SPONGE_INF_DUMP_CLEAR 1
#define STM_TS_CMD_SPONGE_OFFSET_MODE_01 1
#define STM_TS_CMD_SPONGE_LP_DUMP 0xf0
#define SEC_TS_SPONGE_DUMP_INF_MASK 128
#define SEC_TS_SPONGE_DUMP_INF_SHIFT 7
#define SEC_TS_SPONGE_DUMP_EVENT_MASK 127
#define SEC_TS_CMD_SPONGE_LP_DUMP_EVENT 0xf4
struct platform {
    u8 lowpower_mode, sponge_mode;
    bool enabled, support_fod, prox_power_off;
};
struct stm_ts_data {
    struct platform *plat_data;
    int (*stm_ts_write_sponge)(struct stm_ts_data *, u8 *, int);
    int (*stm_ts_read_sponge)(struct stm_ts_data *, u8 *, int);
    bool sponge_inf_dump;
    u8 sponge_dump_format, sponge_dump_event, sponge_dump_border_lsb, sponge_dump_border_msb;
    unsigned short sponge_dump_border;
};
static bool stm_ts_lp_dump_inf;
static int faults, gesture, dump, reads, mode, value, cases, errors;

static int send(struct stm_ts_data *ts, u8 *data, int length)
{
    if (length != 3 || data[1] || reads) abort();
    if (!data[0]) {
        if (gesture++ || dump) abort();
        value = data[2];
        return faults & 1 ? -ENOMEM : 0;
    }
    if (data[0] != 1 || !gesture || dump++) abort();
    mode = data[2];
    return faults & 2 ? -EIO : 0;
}

static int receive(struct stm_ts_data *ts, u8 *data, int length)
{
    if (length != 2 || data[0] != 0xf0 || data[1] || !gesture || reads++) abort();
    data[0] = 0x8a;
    data[1] = 37;
    return faults & 4 ? -ETIMEDOUT : 2;
}
""" + helper + r"""
static void check(struct stm_ts_data *ts)
{
    struct platform *p = ts->plat_data;
    struct stm_ts_data old = *ts;
    int before = p->sponge_mode;
    bool ship = CONFIG_SAMSUNG_PRODUCT_SHIP;
    bool program = !ship || (!K4 && (!stm_ts_lp_dump_inf || !(before & 2)));
    int desired = ship && !stm_ts_lp_dump_inf ? before & ~3 : before | 2;
    int expected = 0x68;
    if (CONFIG_SEC_FACTORY && p->enabled && p->support_fod) expected |= 16;
    if (p->prox_power_off) expected &= ~32;
    int rc = faults & 1 ? -ENOMEM : program && (faults & 2) ? -EIO :
             faults & 4 ? -ETIMEDOUT : 2;
    bool wrote = program && !(faults & 1);
    bool read = !(faults & 1) && !(program && (faults & 2));
    gesture = dump = reads = 0;
    int actual = stm_ts_set_custom_library(ts);
    bool metadata = ts->sponge_inf_dump == (rc < 0 ? old.sponge_inf_dump : 1)
        && ts->sponge_dump_format == (rc < 0 ? old.sponge_dump_format : 10)
        && ts->sponge_dump_event == (rc < 0 ? old.sponge_dump_event : 37)
        && ts->sponge_dump_border == (rc < 0 ? old.sponge_dump_border : 614)
        && ts->sponge_dump_border_msb == (rc < 0 ? old.sponge_dump_border_msb : 2)
        && ts->sponge_dump_border_lsb == (rc < 0 ? old.sponge_dump_border_lsb : 102);
    cases++;
    if (actual != rc || gesture != 1 || value != expected || p->lowpower_mode != 0x68
        || dump != wrote || (wrote && mode != desired) || reads != read || !metadata
        || p->sponge_mode != (wrote && !(faults & 2) ? desired : before)) {
        if (++errors <= 4)
            printf("faults=%d rc=%d expected=%d mode=%02x->%02x writes=%d reads=%d metadata=%d\n",
                   faults, actual, rc, before, p->sponge_mode, dump, reads, metadata);
    }
}

int main(void)
{
    for (int i = 0; i < 512; i++) {
        struct platform p = {0x68, 0xc4 | ((i >> 3) & 3), !!(i & 32), !!(i & 64), !!(i & 128)};
        struct stm_ts_data ts = {&p, send, receive, false, 8, 24, 180, 1, 436};
        stm_ts_lp_dump_inf = !!(i & 256);
        faults = i & 7;
        check(&ts);
        faults = 0;
        check(&ts);
    }
    printf("k4=%d ship=%d factory=%d %d cases, %d failures\n",
           K4, CONFIG_SAMSUNG_PRODUCT_SHIP, CONFIG_SEC_FACTORY, cases, errors);
    return !!errors;
}
"""
failed = 0
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "library"
    for ship in (0, 1):
        for factory in (0, 1):
            subprocess.run(["cc", "-Wall", "-Werror", "-std=c11", "-x", "c",
                            f"-DK4={int(args.k4)}", f"-DCONFIG_SAMSUNG_PRODUCT_SHIP={ship}",
                            f"-DCONFIG_SEC_FACTORY={factory}", "-", "-o", exe],
                           input=code, text=True, check=True)
            result = subprocess.run([exe])
            if result.returncode not in (0, 1):
                result.check_returncode()
            failed += result.returncode
print(f"STM library 4096 cases in 4 configurations, {failed} failed configurations")
raise SystemExit(bool(failed))
