#!/usr/bin/env python3
"""Exercise the actual raw readers and calibration store with a scripted ADSP."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
a = (root / "lsm6dso_accel.c").read_text()
d = (root / "adsp_factory.c").read_text()
h = (root / "adsp.h").read_text()


def section(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#define CONFIG_SEC_FACTORY
#define READ_ONCE(x) (x)
#define pr_info(...)
#define pr_err(...)
#define sysfs_streq(a,b) (!strcmp(a,b))
#define dev_get_drvdata(dev) (&state)
#define msleep(n) ((void)0)
struct device;
struct device_attribute;
struct work_struct {int unused;};
struct adsp_data {
    int prox_factory_mutex, accel_factory_mutex;
    unsigned ready_flag[2];
    int32_t msg_buf[3][3];
} state, *data = &state;
enum {MSG_PROX, MSG_ACCEL, MSG_MAG};
enum {MSG_TYPE_GET_RAW_DATA, MSG_TYPE_SET_CAL_DATA};
static int at, target, request, sleeps, sensor, writes, z, read_len, reject;
static int saved[3], live[3], old[3] = {23, -12, 9};
static void mutex_lock(int *p) {assert(!*p); *p = 1;}
static void mutex_unlock(int *p) {assert(*p); *p = 0;}
static void reply(void) {
    if (sleeps == (request == target ? at : 0)) {
        int *v = data->msg_buf[sensor];
        v[0] = request == 20 ? 300 : 100;
        v[1] = -54;
        v[2] = z;
        data->ready_flag[0] |= 1 << sensor;
    }
}
static void usleep_range(int low, int high) {
    assert(low == 500 && high == 550);
    sleeps++;
    reply();
}
static int adsp_unicast(void *p, int len, int s, int port, int type) {
    if (type == MSG_TYPE_SET_CAL_DATA) {
        assert(len == sizeof(live) && data->accel_factory_mutex);
        if (reject) return -EIO;
        memcpy(live,p,len);
    } else {
        sensor = s;
        data->ready_flag[0] &= ~(1 << s);
        request++;
        sleeps = 0;
        reply();
    }
    return 0;
}
#include <fcntl.h>
typedef int umode_t;
typedef int mm_segment_t;
#define file_inode(fp) (fp)
#define i_size_read(inode) 12
#define DEFINE_MUTEX(name) int name
#define KERNEL_DS 0
#define discard_new_accel_cal(f) (__builtin_trap(), -EIO)
#define get_fs() 0
#define set_fs(x) ((void)(x))
#define filp_open(path, flags, mode) (&file)
#define IS_ERR(ptr) 0
#define PTR_ERR(ptr) (-ENOENT)
#define filp_close(f,c) ((void)0)
static struct file {int f_pos;} file;
static int write_err;
static int vfs_read(struct file *f, char *p, int n, int *pos) {
    assert(n == sizeof(saved) && state.accel_factory_mutex);
    memcpy(p, saved, read_len);
    return read_len;
}
static int vfs_write(struct file *f, char *p, int n, int *pos) {
    assert(n == sizeof(saved) && state.accel_factory_mutex);
    writes++;
    if (write_err) return -EIO;
    memcpy(saved,p,sizeof(saved));
    return n;
}
""" + section(h, "#define TIMEOUT_CNT ", "\n") + "\n" + section(
    a, "#define ACCEL_FACTORY_CAL_CNT", "#define STM_LSM6DSO_INT_CHECK_RUNNING"
) + section(d, "static bool request_raw_data(" if "static bool request_raw_data(" in d else "int get_prox_raw_data(", "static int process_received_msg(")
if "static void accel_work_func(" in a:
    code += section(a, "struct accel_data {", "static ssize_t accel_vendor_show")
    code += """
static struct accel_data fixture;
#define container_of(...) (&fixture)
static void accel_work_func(struct work_struct *);
#define queue_work(wq,w) accel_work_func(w)
"""
code += section(a, "int get_accel_cal_data(", "static ssize_t accel_calibration_show(")
code += section(a, "static ssize_t accel_calibration_store(", "static ssize_t accel_selftest_show(")
code += r"""
static int failures, total;
static void check(bool ok, const char *what) {
    total++;
    if (!ok) {
        failures++;
        printf("FAIL %s sensor=%d target=%d at=%d writes=%d x=%d requests=%d\n",
               what, sensor, target, at, writes, saved[0], request);
    }
}
static void reset(void) {
    request = writes = reject = write_err = 0;
    read_len = sizeof(old);
    memcpy(saved,old,sizeof(old));
    memcpy(live,old,sizeof(old));
}
int main(void) {
    int times[] = {0, 199, 200, 201};
    for (int s=0; s<3; s++) for (int i=0; i<4; i++) {
        int v[] = {9, 8, 7};
        reset();
        target = 1;
        at = times[i];
        int r = s==0 ? get_prox_raw_data(v,v+1) :
                s==1 ? get_accel_raw_data(v) : get_mag_raw_data(v);
        check((i==3 ? r<0 && v[0]==9 : !r && v[0]==100 && v[1]==-54)
              && !state.prox_factory_mutex && !state.ready_flag[0]
              && sleeps==(i==3 ? 200 : at), "raw");
    }
    target = 20;
    for (int i=0; i<3; i++) {
        reset();
        at = times[i];
        z = (i-1)*4116;
        int r = accel_calibration_store(NULL,NULL,"1",1);
        check(r==1 && request==20 && writes==1 && saved[0]==110 &&
              saved[1]==-54 && saved[2]==(i-1)*20 &&
              !memcmp(live,saved,sizeof(old)) && !state.accel_factory_mutex, "average");
    }
    at = 201;
    for (target=1; target<=22; target++) {
        reset();
        if (target==21) read_len = 4;
        if (target==22) reject = 1;
        int r = accel_calibration_store(NULL,NULL,"1",1);
        check(r<0 && !writes && request==(target>20 ? 0 : target) &&
              !memcmp(saved,old,sizeof(old)) && !memcmp(live,old,sizeof(old)) &&
              !state.accel_factory_mutex, "abort");
    }
    reset();
    write_err = 1;
    int r = accel_calibration_store(NULL,NULL,"1",1);
    check(r<0 && request==20 && writes==1 && !memcmp(saved,old,sizeof(old))
          && !memcmp(live,old,sizeof(old)) && !state.accel_factory_mutex, "write error");
    reset();
    r = accel_calibration_store(NULL,NULL,"0",1);
    check(r==1 && !request && writes==1 && !memcmp(saved,(int[3]){0},sizeof(old))
          && !memcmp(saved,live,sizeof(old)) && !state.accel_factory_mutex, "reset");
    printf("%d/%d passed\n",total-failures,total);
    return !!failures;
}
"""
if "static void accel_work_func(" in a:
    code = code.replace("int main(void) {", "int main(void) { pdata = &fixture;")
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "check"
    subprocess.run(["cc", "-Werror", "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    raise SystemExit(subprocess.run([exe], timeout=5).returncode)
