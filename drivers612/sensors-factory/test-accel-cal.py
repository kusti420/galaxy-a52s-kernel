#!/usr/bin/env python3
"""Replay calibration with and without accelerometer sysfs state.

The shared module keeps handling factory init even when the accelerometer
init returns an error. File operations and ADSP delivery are in-memory.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "lsm6dso_accel.c").read_text()


def extract(pattern):
    matches = re.findall(pattern, source, re.M | re.S)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one match for {pattern}")
    return matches[0] + "\n"


c = "#define EXPECT_CREATE " + ("O_EXCL" if "discard_new_accel_cal(" in source else "O_TRUNC") + "\n"
c += extract(r"^#define ACCEL_RAW_DATA_CNT [^\n]+")
c += extract(r"^#define ACCEL_FACTORY_CAL_PATH [^\n]+")
c += r"""
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define pr_info(...)
#define pr_err(...)
#define PTR_ERR(p) ((intptr_t)(p))
#define IS_ERR(p) (PTR_ERR(p) < 0)
#define file_inode(fp) (fp)
#define i_size_read(inode) 12
#define DEFINE_MUTEX(name) int name
#define mutex_lock(p) assert(!(*(p))++)
#define mutex_unlock(p) assert(!(--(*(p))))
#define KERNEL_DS 0
#define discard_new_accel_cal(f) (__builtin_trap(), -EIO)
#define get_fs() 0
#define set_fs(x) ((void)(x))
typedef int mm_segment_t, umode_t;
struct file { int f_pos; };
struct work_struct { int dummy; };
static struct file file;
enum { MSG_ACCEL, MSG_TYPE_SET_CAL_DATA };
enum { MISSING, NO_DEVICE, PRESENT, READ_ERROR, ACTIVE, CALIBRATE };
static int scenario, opened, closed, reads, writes, sends;
static int32_t saved[3] = {321, -234, 919}, zeros[3], delivered[3], written[3];

static struct file *filp_open(const char *path, int flags, int mode)
{
    assert(!strcmp(path, "/efs/FactoryApp/accel_factory_cal"));
    opened++;
    if (flags == O_RDONLY) {
        assert(mode == 0440);
        if (scenario == MISSING || scenario == ACTIVE) return (struct file *)-ENOENT;
        if (scenario == NO_DEVICE) return (struct file *)-ENXIO;
    } else if (scenario == CALIBRATE) {
        assert(flags == O_RDWR && mode == 0660);
    } else {
        assert(flags == (EXPECT_CREATE | O_RDWR | O_CREAT) && mode == 0600);
    }
    return &file;
}
#define filp_close(f, ignored) close_file(f)
static void close_file(struct file *f) { assert(f == &file); closed++; }
static int vfs_read(struct file *f, char *buf, size_t n, int *pos)
{
    assert(f == &file && pos == &file.f_pos && n == sizeof(saved));
    reads++;
    if (scenario == READ_ERROR) return -EIO;
    memcpy(buf, saved, n);
    return n;
}
static int vfs_write(struct file *f, char *buf, size_t n, int *pos)
{
    assert(f == &file && pos == &file.f_pos && n == sizeof(written));
    writes++;
    memcpy(written, buf, n);
    return n;
}
static int adsp_unicast(void *data, int n, int type, int port, int msg)
{
    assert(n == sizeof(delivered) && type == MSG_ACCEL && !port && msg == MSG_TYPE_SET_CAL_DATA);
    sends++;
    memcpy(delivered, data, n);
    return 0;
}
"""
c += extract(r"^struct accel_data \{.*?^static struct accel_data \*pdata;")
c += extract(r"^int set_accel_cal_data\(.*?^\}")
c += extract(r"^void accel_factory_init_work\(void\).*?^\}")
c += r"""
int main(int argc, char **argv)
{
    struct accel_data state = { .lpf_onoff = true, .st_complete = true };
    scenario = atoi(argv[1]);
    if (scenario == ACTIVE || scenario == CALIBRATE)
        pdata = &state;
    if (scenario == CALIBRATE)
        assert(set_accel_cal_data(saved, false) == 0);
    else
        accel_factory_init_work();
    bool existing = scenario == PRESENT || scenario == READ_ERROR;
    int32_t *expected = scenario == PRESENT || scenario == CALIBRATE ? saved : zeros;
    assert(opened == (existing || scenario == CALIBRATE ? 1 : 2) && closed == 1);
    assert(reads == (existing || scenario == CALIBRATE) && writes == !existing);
    if (writes) assert(!memcmp(written, expected, sizeof(written)));
    assert(sends == 1 && !memcmp(delivered, expected, sizeof(delivered)));
    return 0;
}
"""
cases = ["missing without pdata", "ENXIO without pdata", "existing without pdata",
         "read error without pdata", "missing with active sysfs", "normal calibration"]
failed = 0
with tempfile.TemporaryDirectory(dir=HERE) as tmp:
    exe = Path(tmp) / "cal"
    subprocess.run(["clang", "-O1", "-std=gnu11", "-fsanitize=undefined",
                    "-fno-sanitize-recover=all", "-x", "c", "-", "-o", exe],
                   input=c, text=True, check=True)
    for i, label in enumerate(cases):
        result = subprocess.run([exe, str(i)], capture_output=True, text=True, timeout=5)
        failed += result.returncode != 0
        print(label, f"FAIL {result.returncode} {result.stderr.strip()}" if result.returncode else "PASS")
print(f"{failed} failures in {len(cases)} cases")
sys.exit(int(bool(failed)))
