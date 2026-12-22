#!/usr/bin/env python3
"""Replay LPI mux transitions with held and expired PM windows."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = (Path(sys.argv[1]) if len(sys.argv) > 1 else
          Path(__file__).parent / "audio-kernel/soc/pinctrl-lpi.c")
text = source.read_text()


def function(name):
    start = text.rindex("int " + name + "(")
    return text[start:text.index("\n}", start) + 2] + "\n"


code = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define DEFINE_RATELIMIT_STATE(name,a,b) int name
#define __ratelimit(x) (*(x))
#define pr_err_ratelimited(...) ((void)0)
#define dev_err_ratelimited(...) ((void)0)
#define pr_err(...) ((void)0)
#define dev_err(...) ((void)0)
#define dev_dbg(...) ((void)0)
#define mutex_lock(...) ((void)0)
#define mutex_unlock(...) ((void)0)
#define pm_runtime_set_autosuspend_delay(...) ((void)0)
#define pm_runtime_mark_last_busy(...) ((void)0)
struct device { int x; } dev, *lpi_dev = &dev;
struct clk { int x; } clock_vote;
struct lpi_gpio_state {
    struct clk *lpass_core_hw_vote, *lpass_audio_hw_vote;
    bool core_hw_vote_status;
} state_data;
struct lpi_gpio_pad { unsigned function; } pad;
struct desc { struct {struct lpi_gpio_pad *drv_data;} pins[10]; } desc;
struct pinctrl_dev { struct desc *desc; } pd = {&desc};
static int resume_rc, gets, puts_pm;
static int lpi_dev_up, fail_at, votes, refs, active, expire, reg, writes;
#define dev_get_drvdata(x) (&state_data)
#define ioread32(x) reg
#define iowrite32(v,x) do {reg=(v); writes++;} while (0)
#define digital_cdc_rsc_mgr_hw_vote_enable(h,...) ((void)(h), ++votes==fail_at ? -EIO : 0)
#define digital_cdc_rsc_mgr_hw_vote_disable(h,...) ((void)(h))
"""
for macro in ("FUNCTION_SHIFT", "FUNCTION_MASK", "VAL_CTL"):
    code += re.search(r"^#define LPI_GPIO_REG_" + macro + r"\s+\S+", text, re.M)[0] + "\n"
code += function("lpi_pinctrl_runtime_resume") + function("lpi_pinctrl_runtime_suspend")
code += r"""
static void suspend_now(void) {
    if (active) lpi_pinctrl_runtime_suspend(lpi_dev);
    active = 0;
}
static void pm_runtime_get_sync(struct device *d) {
    gets++;
    refs++;
    if (!active) {
        resume_rc = lpi_pinctrl_runtime_resume(d);
        active = !resume_rc;
    }
}
static void pm_runtime_put_autosuspend(struct device *d) {
    puts_pm++;
    if (!--refs && expire) suspend_now();
}
"""
for name in ("lpi_gpio_read", "lpi_gpio_write", "lpi_gpio_set_mux"):
    code += function(name)
code += r"""
int main(void) {
    int total=0, bad=0;
    desc.pins[6].drv_data=&pad;
    for (int audio=0; audio<2; audio++)
    for (int mode=0; mode<5; mode++) {
        state_data=(struct lpi_gpio_state){0};
        if (audio) state_data.lpass_audio_hw_vote=&clock_vote;
        else state_data.lpass_core_hw_vote=&clock_vote;
        // success, retained failed vote window, read failure with expiry,
        // failure on write-side resume, deliberate DSP-down no-op
        fail_at=(int[]){0,1,1,2,0}[mode];
        expire=mode==2 || mode==3;
        lpi_dev_up=mode!=4;
        reg=0x343;
        pad.function=0;
        gets=puts_pm=resume_rc=votes=writes=refs=0;
        int ret=lpi_gpio_set_mux(&pd,2,6);
        int failed=fail_at!=0;
        int wrong=refs || resume_rc || gets!=puts_pm ||
            gets!=(int[]){2,1,1,2,0}[mode] || (failed ? ret>=0 : ret!=0) ||
            pad.function!=(failed?0:2) || writes!=(mode==0) ||
            reg!=(mode==0?0x34b:0x343) || (mode==4 && votes);
        printf("audio=%d mode=%d ret=%d cached=%u reg=%x writes=%d get/put=%d/%d refs=%d\n",
               audio,mode,ret,pad.function,reg,writes,gets,puts_pm,refs);
        bad+=wrong;
        total++;
        if (mode==1) {
            // PM still active without a vote. Refuse even a second request.
            ret=lpi_gpio_set_mux(&pd,2,6);
            bad+=!!(ret>=0 || refs || gets!=2 || gets!=puts_pm || pad.function || writes || reg!=0x343 || votes!=1);
            total++;
        }
        suspend_now();
        if (failed) {
            gets=puts_pm=fail_at=0;
            ret=lpi_gpio_set_mux(&pd,2,6);
            bad+=!!(ret || refs || gets!=2 || gets!=puts_pm || pad.function!=2 || writes!=1 || reg!=0x34b);
            total++;
            suspend_now();
        }
    }
    printf("LPI mux failures %d/%d\n",bad,total);
    return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp) / "check")
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, env=dict(os.environ, TMPDIR=tmp), check=True)
    sys.exit(subprocess.run([exe]).returncode)
