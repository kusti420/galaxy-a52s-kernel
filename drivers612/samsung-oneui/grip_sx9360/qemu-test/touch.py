# SPDX-License-Identifier: GPL-2.0-only
"""Host replay of SX9360 status transfer results and input reports."""
import os
from pathlib import Path
import subprocess
import tempfile

src = (Path(__file__).resolve().parents[1] / "sx9360.c").read_text()


def callback(name):
    start = src.index("static void sx9360_" + name + "(")
    return src[start:src.index("\n}", start) + 2]


code = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef uint8_t u8;
enum { IDLE=0, ACTIVE=1, UNKNOWN_ON=1, UNKNOWN_OFF=2, ON=1,
       CSX_STATUS_REG=8, SX9360_STAT_REG=1, REL_MISC=9, REL_X=0 };
struct sx9360_p {
    bool abnormal_mode, skip_data, motion, first_working, touch_pending, rearm_pending;
    int state, is_unknown_mode, diff, max_diff, irq_count, enable, mode_mutex;
};
static int ret, value, reads, reports, last, records, failures;
#define GRIP_INFO(...) ((void)0)
#define GRIP_ERR(...) ((void)0)
#define sx9360_st_event(...) (++records)
#define sx9360_get_data(...) ((void)0)
#define sx9360_check_status(...) __builtin_trap() /* IRQ recovery must never enter the rearm path. */
#define input_report_rel(dev,code,v) do { if ((code)==REL_MISC) { reports++; last=(v); } } while (0)
#define input_sync(dev) ((void)0)
#define atomic_read(p) (*(p))
#define mutex_lock(p) (++*(p))
#define mutex_unlock(p) (--*(p))
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,x) ((v)=(x))
static int sx9360_i2c_read(struct sx9360_p *data, u8 addr, u8 *buf) {
    reads++;
    if (value >= 0)
        *buf = value;
    return ret;
}
""" + callback("send_event") + callback("touch_process")
if "static void sx9360_resync_touch(" in src:
    code += callback("resync_touch")
    assert "sx9360_resync_touch(data);" in callback("debug_work_func")
else:
    code += "static void sx9360_resync_touch(struct sx9360_p *data) {}"
code += r"""
#define CHECK(x) do { if (!(x)) { failures++; printf("failed %s ret=%d value=%d\n", #x, ret, value); } } while (0)
int main(void) {
    int errors[] = {-5, 0, 1};
    for (int i=0; i<3; i++) {
        for (int active=0; active<=1; active++) {
            for (int dirty=0; dirty<=1; dirty++) {
                struct sx9360_p d = {.enable=ON, .state=active, .motion=true,
                    .is_unknown_mode=UNKNOWN_ON, .abnormal_mode=true, .diff=42};
                reports = records = reads = 0;
                ret = errors[i];
                value = dirty ? (active ? 0 : 255) : -1;
                sx9360_touch_process(&d, 8);
                CHECK(d.state == active && !reports && !records);
                CHECK(!d.first_working && d.is_unknown_mode == UNKNOWN_ON && !d.irq_count);
                d.enable = 0;
                sx9360_resync_touch(&d);
                CHECK(reads == 1);
                d.enable = ON;
                sx9360_resync_touch(&d);
                CHECK(reads == 2 && !reports && !records);
                ret = 2;
                value = active ? 0 : 255;
                sx9360_resync_touch(&d);
                CHECK(reads == 3 && reports == 1 && last == (active ? 2 : 1));
                CHECK(d.state == !active && records == 1 && !d.mode_mutex);
                sx9360_resync_touch(&d);
                CHECK(reads == 3);
            }
        }
    }
    struct sx9360_p d = {.state=ACTIVE, .enable=ON};
    reports = reads = 0;
    ret = 2;
    value = 255;
    sx9360_touch_process(&d, 8);
    CHECK(!reports && d.state == ACTIVE);
    value = 0;
    sx9360_touch_process(&d, 4);
    CHECK(reports == 1 && last == 2 && d.state == IDLE);
    ret = -5;
    sx9360_touch_process(&d, 8);
    ret = 2;
    value = 255;
    sx9360_touch_process(&d, 8);
    sx9360_resync_touch(&d);
    CHECK(reads == 4 && reports == 2 && last == 1 && d.state == ACTIVE);
    printf("12 fault cases and 3 controls, failures=%d\n", failures);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "touch"
    subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-Werror", "-x", "c",
                    "-", "-o", exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
