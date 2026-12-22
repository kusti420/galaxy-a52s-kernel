#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the actual STM mode write, readback and reset decision on a host."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("src") / "stm"
source = (root / "stm_fn.c").read_text()
core = (root / "stm_core.c").read_text()
cmd = (root / "stm_cmd.c").read_text()
bone54 = root.parts[-4:] == ("drivers", "input", "sec_input", "stm")
if ("bool fod_pressed;" in (root / "stm_dev.h").read_text()) == bone54:
    raise SystemExit("Unexpected FOD state layout")
stop = core.index("int stm_ts_stop_device(")
stop_end = core.index("\n}", stop) + 2
fod = cmd.index("if (!ts->plat_data->enabled && !ts->plat_data->lowpower_mode", cmd.index("static void fod_enable("))
fod_end = cmd.index("\n\t} else", fod, cmd.index("\n}", fod))
sites = []
files = list(root.glob("*.c"))
for f in files:
    text = " ".join(re.split(r"/\*.*?\*/|//[^\n]*", f.read_text(), flags=re.S))
    sites.extend((f.name, op) for op in re.findall(r"\b(enable|disable)_irq_wake\s*\(", text))
print(f"STM wake ownership in {len(files)} C files: {sorted(sites)}", flush=True)


def function(name):
    start = source.index('int ' + name + '(')
    return source[start:source.index('\n}', start) + 2]


reset = source.index('ret = ts->plat_data->lpmode(ts, TO_LOWPOWER_MODE);',
                     source.index('void stm_ts_reset_work('))
reset_end = source.index('if (ts->plat_data->lowpower_mode &', reset)
code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8;
enum {TO_TOUCH_MODE, TO_LOWPOWER_MODE};
enum {STM_TS_OPMODE_NORMAL, STM_TS_OPMODE_LOWPOWER};
enum {SEC_INPUT_STATE_POWER_OFF=0, SEC_INPUT_STATE_POWER_ON=3, SEC_INPUT_STATE_LPM=5};
enum {STM_TS_CMD_SET_GET_OPMODE, STM_TS_CMD_WRITE_WAKEUP_GESTURE};
#define IS_ENABLED(x) 0
#define input_err(...)
#define input_info(...)
#define sec_delay(...)
#define stm_ts_command(...)
#define stm_ts_get_touch_function(...)
#define stm_ts_set_utc_sponge(...)
#define stm_ts_set_custom_library(ts) 0
#define stm_ts_locked_release_all_finger(ts) releases++
#define device_may_wakeup(dev) wake
#define enable_irq_wake(irq) depth++
#define disable_irq_wake(irq) depth--
#define schedule_delayed_work(...) queued++
struct platform {
    int power_state, shutdown_called, lowpower_mode, unuse_dvdd_power;
    int enabled, pocket_mode, ed_enable, fod_lp_mode;
    int (*stop_device)(void *);
    int (*power)(void *, bool), (*pinctrl_configure)(void *, bool);
    struct { int mode_change_failed_count; } hw_param;
    int (*lpmode)(void *, u8);
};
struct stm_ts_data {
    struct platform *plat_data;
    int probe_done, reset_is_on_going, fod_pressed;
    int (*stm_ts_read)(void *, u8 *, int, u8 *, int);
    int (*stm_ts_write)(void *, u8 *, int, u8 *, int);
    int device_mutex, charger_mutex;
    struct { int dev; } *client;
    void (*stm_ts_command)(void *, int, bool);
};
static int wake, depth, releases, queued, reads, mode, match, faults, bad_write, unknown;
static int read_mode(void *ts, u8 *cmd, int n, u8 *out, int len)
{
    if (++reads > 10 || n != 1 || len != 1 || *cmd != STM_TS_CMD_SET_GET_OPMODE)
        abort();
    *out = mode; /* A failed transfer can leave a matching byte. */
    if (reads == match) return 2;
    if (faults & (1 << (reads - 1))) return -ETIMEDOUT;
    *out = unknown ? 0xff : !mode;
    return 2;
}
static int write_mode(void *ts, u8 *cmd, int n, u8 *data, int len)
{
    if (*cmd == STM_TS_CMD_SET_GET_OPMODE && cmd[1] != mode) abort();
    return bad_write == *cmd + 1 ? -EIO : 0;
}
""" + function('stm_ts_set_opmode') + '\n' + function('stm_ts_set_lowpowermode') + r"""
static int reset_lpm(struct stm_ts_data *ts, bool *again)
{
    int ret;
    bool need_to_reset = false;
""" + source[reset:reset_end] + r"""
reset_work_completion:
    *again = need_to_reset;
    return ret;
}
#define mutex_lock(p) do { if ((*(p))++) abort(); } while (0)
#define mutex_unlock(p) do { if (--(*(p))) abort(); } while (0)
#define disable_irq(irq) ((void)0)
#undef stm_ts_command
#define STM_TS_CMD_SENSE_OFF 0
static int power_off(void *dev, bool on) { if (!dev || on) abort(); return 0; }
""" + core[stop:stop_end] + r"""
static void fod_stop(struct stm_ts_data *ts)
{
""" + cmd[fod:fod_end] + r"""
    }
}
static int cases, failures;
static void check_stop(int old, bool fod)
{
    struct platform p = {.power_state=old, .stop_device=stm_ts_stop_device,
                         .power=power_off, .pinctrl_configure=power_off};
    struct stm_ts_data ts = {.plat_data=&p};
    __typeof__(*ts.client) client = {0};
    ts.client = &client;
    depth = wake && old == SEC_INPUT_STATE_LPM;
    releases = 0;
    cases++;
    if (fod) fod_stop(&ts);
    else stm_ts_stop_device(&ts);
    stm_ts_stop_device(&ts);
    if (depth || p.power_state != SEC_INPUT_STATE_POWER_OFF ||
        ts.device_mutex || ts.charger_mutex || releases != (old != SEC_INPUT_STATE_POWER_OFF)) {
        printf("stop old=%d wake=%d fod=%d depth=%d\n",old,wake,fod,depth);
        failures++;
    }
}
static void check(int old, int guard)
{
    struct platform p = {.power_state=old, .lowpower_mode=1, .shutdown_called=guard==1,
                         .lpmode=stm_ts_set_lowpowermode};
    struct stm_ts_data ts = {&p, guard!=2, guard==3, 1, read_mode, write_mode};
    int initial = depth = wake && old == SEC_INPUT_STATE_LPM;
    bool again = false;
    queued = releases = reads = 0;
    int rc = guard==3 ? reset_lpm(&ts, &again) : stm_ts_set_lowpowermode(&ts, mode);
    int want = bad_write ? -EIO : match ? 2 : (faults & 512) ? -ETIMEDOUT : -EPROTO;
    int mismatch = 0;
    for (int i=0; !bad_write && i<(match ? match-1 : 10); i++)
        if (!(faults & (1 << i))) mismatch++;
    cases++;
    if (rc != want || reads != (bad_write ? 0 : match ? match : 10) ||
        releases != (want > 0) || ts.fod_pressed != !(!BONE54 && want > 0 && mode) ||
        p.hw_param.mode_change_failed_count != mismatch ||
        p.power_state != (want < 0 ? old : mode ? SEC_INPUT_STATE_LPM : SEC_INPUT_STATE_POWER_ON) ||
        depth != (want < 0 ? initial : mode && wake) ||
        queued != (!guard && want < 0 && !bad_write) ||
        again != (guard == 3 && want < 0 && want != -EPROTO)) {
        if (++failures <= 8 || (!match && !guard && wake && old != (mode ? 5 : 3) && (faults == 0 || faults == 1023)))
            printf("old=%d request=%d match=%d faults=%x write=%d guard=%d rc=%d expected=%d state=%d depth=%d queued=%d\n",
                   old,mode,match,faults,bad_write,guard,rc,want,p.power_state,depth,queued);
    }
}
int main(void)
{
    for (wake=0; wake<=1; wake++)
        for (int fod=0; fod<=1; fod++) {
            check_stop(SEC_INPUT_STATE_POWER_OFF, fod);
            check_stop(SEC_INPUT_STATE_POWER_ON, fod);
            check_stop(SEC_INPUT_STATE_LPM, fod);
        }
    for (mode=0; mode<=1; mode++) {
        wake=1; match=faults=bad_write=0;
        check(mode ? SEC_INPUT_STATE_POWER_ON : SEC_INPUT_STATE_LPM, 0);
        faults=1023;
        check(mode ? SEC_INPUT_STATE_POWER_ON : SEC_INPUT_STATE_LPM, 0);
        for (wake=0; wake<=1; wake++)
            for (int old=3; old<=5; old+=2)
                for (int guard=0; guard<=(mode ? 3 : 2); guard++) {
                    for (match=0; match<=10; match++)
                        for (faults=0; faults<(match ? 1<<(match-1) : 1024); faults++)
                            check(old,guard);
                    match=0;
                    faults=0;
                    unknown=1;
                    check(old,guard);
                    unknown=0;
                    match=1;
                    for (bad_write=1; bad_write<=2; bad_write++) check(old,guard);
                    bad_write=0;
                }
    }
    printf("%d cases, %d failures\n",cases,failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp) / 'opmode')
    subprocess.run(['cc', '-std=c11', f'-DBONE54={int(bone54)}', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                    '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    result = subprocess.run([exe], timeout=10)
    if sorted(sites) != [("stm_core.c", "disable"), ("stm_fn.c", "disable"), ("stm_fn.c", "enable")]:
        raise SystemExit("Unexpected STM IRQ wake owner")
    raise SystemExit(result.returncode)
