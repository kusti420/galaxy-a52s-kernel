#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Fault-inject Bolero regmap, macro PM and shared LPASS clock votes."""
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "audio-kernel"
root = base / "asoc/codecs/bolero"
cdc = (root / "bolero-cdc.c").read_text()
header = (root / "bolero-cdc.h").read_text()
utils = (root / "bolero-cdc-utils.c").read_text()


def section(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


mock = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
#define ENOTSYNC 522
#define VA_MACRO 0
#define BOLERO_VERSION_2_0 4
#define REG_BYTES 2
#define bolero_get_macro_id(a,b) 0
static u16 macro_id_base_offset[1];
#define dev_err(...)
#define dev_dbg(...)
#define dev_dbg_ratelimited(...)
#define dev_err_ratelimited(...)
#define pr_err(...)
#define pr_debug(...)
#define DEFINE_RATELIMIT_STATE(name,a,b) int name
#define __ratelimit(x) 1
#define EXPORT_SYMBOL(x)
#define pm_runtime_set_autosuspend_delay(...)
#define pm_runtime_mark_last_busy(...)
static int errors, fail, accesses, refs, clocks[3], local;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %d %s\n",__LINE__,#x); errors++; } } while (0)
#define mutex_lock(p) CHECK(++*(p)==1)
#define mutex_unlock(p) CHECK(--*(p)==0)
struct device { struct device *parent; int error, active, disabled; };
struct bolero_priv {
    int clk_lock, vote_lock, io_lock, dev_up, version, macros_supported[1];
    struct { struct device *dev; } macro_params[1];
    int *lpass_core_hw_vote, *lpass_audio_hw_vote;
    int core_hw_vote_count, core_audio_vote_count;
    int (*read_dev)(struct bolero_priv *,u16,u16,u8 *);
    int (*write_dev)(struct bolero_priv *,u16,u16,u8);
};
static struct device parent, va;
static struct bolero_priv p;
#define dev_get_drvdata(d) (&p)
static int vote(int n) { if (n==fail) return -EIO; CHECK(++clocks[n]==1); return 0; }
#define digital_cdc_rsc_mgr_hw_vote_enable(n,...) vote(*(n))
#define digital_cdc_rsc_mgr_hw_vote_disable(n,...) CHECK(--clocks[*(n)]==0)
static int local_clock(int enable) {
    if (enable && fail==3) return -ERANGE;
    local += enable?1:-1; return 0;
}
#define bolero_clk_rsc_request_clock(a,b,c,d) local_clock(d)
#define bolero_ahb_read_device(a,b,c) do { *c=42; accesses++; } while (0)
#define bolero_ahb_write_device(a,b,c) accesses++
"""
runtime = section(cdc, "int bolero_runtime_resume(", "#endif /* CONFIG_PM */")
runtime += section(cdc, "bool bolero_check_core_votes(", "EXPORT_SYMBOL(bolero_check_core_votes)")
pm = r"""
/* Both kernels retain usage on failed get and latch callback errors until reset. */
static int pm_runtime_get_sync(struct device *d) {
    refs++;
    if (d->disabled) return -EACCES;
    if (d->error) return -EINVAL;
    if (d->active) return 1;
    d->error=bolero_runtime_resume(d);
    d->active=!d->error;
    return d->error;
}
static bool pm_runtime_suspended(struct device *d) { return !d->disabled&&!d->active; }
static int pm_runtime_set_suspended(struct device *d) {
    CHECK(!d->active && !d->disabled);
    if (!d->error) return -EAGAIN;
    d->error=0; return 0;
}
static void pm_runtime_put_autosuspend(struct device *d) {
    CHECK(--refs>=0);
    if (!refs && d->active) { bolero_runtime_suspend(d); d->active=0; }
}
"""
if "static inline int bolero_pm_get_sync(" in header:
    pm += section(header, "static inline int bolero_pm_get_sync(", "\n}") + "\n}\n"
regs = section(cdc, "static int __bolero_reg_read(", "static int bolero_cdc_update_wcd_event(")
regs += section(utils, "static int regmap_bus_read(", "static int regmap_bus_write(")
macros = ""
calls = ""
for name in ("va", "rx", "tx", "wsa"):
    text = (root / (name + "-macro.c")).read_text()
    sig = f"static int {name}_macro_core_vote(void *handle, bool enable)\n"
    macros += f"struct {name}_macro_priv {{ struct device *dev; }};\n"
    macros += section(text, sig, "\n}") + "\n}\n"
    calls += f"    RUN({name});\n"
test = r"""
static int core=1,audio=2;
static void reset(void) {
    p=(struct bolero_priv){.dev_up=1,.version=4,.macros_supported={1},.macro_params={{&va}},
      .lpass_core_hw_vote=&core,.lpass_audio_hw_vote=&audio,
      .read_dev=__bolero_reg_read,.write_dev=__bolero_reg_write};
    va=(struct device){.parent=&parent};
    fail=accesses=refs=local=0;
    memset(clocks,0,sizeof(clocks));
}
static void idle(void) {
    CHECK(!refs&&!local&&!p.clk_lock&&!p.vote_lock&&!p.io_lock);
    CHECK(!clocks[1]&&!clocks[2]&&!p.core_hw_vote_count&&!p.core_audio_vote_count);
    CHECK(!va.error);
}
static void io(int write,int expected) {
    u16 reg=0;
    u8 val=99;
    int start=accesses;
    int ret=write?regmap_bus_gather_write(&parent,&reg,2,&val,1):
                  regmap_bus_read(&parent,&reg,2,&val,1);
    CHECK(expected<0?ret<0:ret==0);
    if (expected!=-1) CHECK(ret==expected);
    CHECK(accesses==start+!expected);
    if (!write) CHECK(val==(expected?99:42));
}
#define RUN(name) do { \
    struct name##_macro_priv m={&va}; reset(); fail=2; \
    CHECK(name##_macro_core_vote(&m,true)==-ENOTSYNC); \
    CHECK(refs==1); CHECK(!name##_macro_core_vote(&m,false)); idle(); \
    fail=0; CHECK(!name##_macro_core_vote(&m,true)); \
    CHECK(!name##_macro_core_vote(&m,false)); idle(); \
} while(0)
int main(void) {
    for (int w=0;w<2;w++) for (int v=3;v<=4;v++) {
        for (int n=1;n<=2;n++) {
            reset(); p.version=v; fail=n;
            io(w,-EIO); idle(); io(w,-EIO); idle();
            fail=0; io(w,0); idle();
            reset(); p.version=v; va.active=1;
            if (n==1) p.lpass_audio_hw_vote=NULL;
            else p.lpass_core_hw_vote=NULL;
            io(w,-1); idle(); io(w,0); idle();
        }
        reset(); p.version=v; fail=2;
        clocks[1]=p.core_hw_vote_count=1;
        io(w,-EIO);
        CHECK(clocks[1]==1&&p.core_hw_vote_count==1&&!clocks[2]&&!refs);
        clocks[1]=p.core_hw_vote_count=0; idle();
        reset(); p.version=v; va.disabled=1; io(w,-EACCES); idle();
        reset(); p.version=v; p.dev_up=0; io(w,-EINVAL); idle();
        reset(); p.version=v; p.macro_params[0].dev=NULL; io(w,0); idle();
        reset(); p.version=v; fail=3; io(w,v<4?-ERANGE:0); idle();
        reset(); p.version=v; CHECK(!bolero_runtime_resume(&parent));
        io(w,0); CHECK(clocks[1]==1&&clocks[2]==1);
        CHECK(p.core_hw_vote_count==1&&p.core_audio_vote_count==1);
        bolero_runtime_suspend(&parent); idle();
    }
""" + calls + r"""
    printf("2 directions x 2 versions, core/audio failure and retry, absent votes, "
           "disabled PM, SSR, no VA, local clock, shared votes, 4 macros: %d errors\n",errors);
    return !!errors;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "bolero"
    subprocess.run(["cc", "-std=c11", "-Werror=implicit-function-declaration", "-x", "c",
                    "-", "-o", str(exe)], input=mock+runtime+pm+regs+macros+test,
                   text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
