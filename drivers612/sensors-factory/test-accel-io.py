#!/usr/bin/env python3
"""Exercise actual LSM6DSO calibration init, show and reset against an in-memory file."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

stub = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef int mm_segment_t, umode_t;
struct inode {int i_writecount;};
struct dentry {struct inode inode;};
struct path {int mnt; struct dentry *dentry;};
struct file { loff_t f_pos; int flags; struct path f_path; };
static struct dentry parent, created, replacement;
static int locked, mounts, paths, refs, race, unlinks;
enum {EXISTING=1, REPLACED, COMPLETED, SECOND_WRITER, DENIED, DROP_FAILED,
      NEW_MOUNT, NO_PARENT, NO_WRITE, NO_LOOKUP};
#define LOOKUP_DIRECTORY 1
#define I_MUTEX_PARENT 1
#define atomic_read(p) (*(p))
#define d_inode(d) (&(d)->inode)
#define file_mnt_idmap(f) ((f)->f_path.mnt)
#define inode_lock_nested(dir, level) do {if (locked++ || !mounts) abort();} while(0)
#define inode_unlock(dir) do {if (--locked) abort();} while(0)
#define mnt_drop_write(mnt) do {if (--mounts || locked) abort();} while(0)
#define path_put(path) do {if (--paths || mounts) abort();} while(0)
#define dput(entry) do {if (--refs || !locked) abort();} while(0)
struct device {};
struct device_attribute {};
struct adsp_data { int accel_factory_mutex; };
static struct adsp_data factory;
static int depth;
#define dev_get_drvdata(dev) (&factory)
#define mutex_lock(p) do { if ((*(p))++) abort(); depth++; } while (0)
#define mutex_unlock(p) do { if (--(*(p))) abort(); depth--; } while (0)
#define sysfs_streq(a,b) (!strcmp(a,b))
#define msleep(n) ((void)0)
#define get_accel_raw_data(raw) (memset(raw, 0, sizeof(raw)), 0)
#define get_fs() 0
#define set_fs(x) ((void)(x))
#define DEFINE_MUTEX(name) int name
#define KERNEL_DS 0
#define PAGE_SIZE 4096
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
#define pr_warn(...) ((void)0)
#define PTR_ERR(f) ((intptr_t)(f))
#define IS_ERR(f) (PTR_ERR(f) < 0)
#define MSG_ACCEL 1
#define MSG_TYPE_SET_CAL_DATA 2
static const int32_t saved[3] = {12,23,34}, zero[3];
static int32_t disk[3], dsp[3];
static int reject;
#define file_inode(fp) (&(fp)->f_path.dentry->inode)
#define i_size_read(inode) (length)
static int read_limit = -1;
static int present, length, read_error, fail_write, writes, sends, opened;


static int kern_path(const char *dir, int flags, struct path *path)
{
    if (strcmp(dir, "/efs/FactoryApp") || !opened) abort();
    if (race==NO_PARENT) return -ENOENT;
    *path = (struct path){race==NEW_MOUNT ? 2 : 1,&parent};
    paths++;
    return 0;
}
static int mnt_want_write(int mnt)
{
    if (mnt!=1 || !paths) abort();
    if (race==NO_WRITE) return -EROFS;
    mounts++;
    return 0;
}
static struct dentry *lookup_one_len(const char *name, struct dentry *dir, int n)
{
    if (!locked || dir!=&parent || strcmp(name,"accel_factory_cal") || strlen(name)!=n) abort();
    if (race==NO_LOOKUP) return (struct dentry *)(intptr_t)-EIO;
    refs++;
    if (race==COMPLETED || race==REPLACED) {
        memcpy(disk,saved,sizeof(saved));
        length=race==REPLACED ? 4 : 12;
    }
    if (race==SECOND_WRITER) created.inode.i_writecount++;
    return race==REPLACED ? &replacement : &created;
}
static int checked;
static int security_path_unlink(struct path *p, struct dentry *d)
{
    if (p->dentry!=&parent || !locked || d!=&created) abort();
    checked=1;
    return race==DENIED ? -EACCES : 0;
}
static int vfs_unlink(int mnt, struct inode *dir, struct dentry *d, void *delegated)
{
    if (!depth || !locked || !checked || mnt!=1 || d!=&created || dir!=&parent.inode || delegated) abort();
    unlinks++;
    if (race==DROP_FAILED) return -EIO;
    present=0;
    return 0;
}

static struct file *filp_open(const char *path, int flags, int mode)
{
    if ((flags&O_CREAT) && race==EXISTING) {present=1;length=12;}
    if ((flags&O_EXCL) && present) return (struct file *)(intptr_t)-EEXIST;
    if (!present && !(flags & O_CREAT)) return (struct file *)(intptr_t)-ENOENT;
    if (!present || (flags & O_TRUNC)) length = 0;
    present = 1;
    struct file *fp = calloc(1, sizeof(*fp));
    fp->flags = flags;
    fp->f_path=(struct path){1,&created};
    created.inode.i_writecount=1;
    opened++;
    return fp;
}
#define filp_close(fp, unused) (free(fp), --opened)
static ssize_t vfs_read(struct file *fp, void *buf, size_t len, loff_t *pos)
{
    if (read_limit >= 0 && len > read_limit) len = read_limit;
    if (read_error) return read_error;
    if (*pos < 0 || *pos > length) abort();
    if (len > length - *pos) len = length - *pos;
    memcpy(buf, (char *)disk + *pos, len);
    *pos += len;
    return len;
}
static ssize_t vfs_write(struct file *fp, const void *buf, size_t len, loff_t *pos)
{
    if (!(fp->flags & (O_RDWR | O_WRONLY))) abort();
    if (++writes == 1 && fail_write) {
        if (fail_write == -999) return 0;
        if (fail_write < 0) return fail_write;
        if (len > fail_write) len = fail_write;
    }
    if (*pos < 0 || *pos + len > sizeof(disk)) return -EFBIG;
    memcpy((char *)disk + *pos, buf, len);
    *pos += len;
    if (*pos > length) length = *pos;
    return len;
}
static int adsp_unicast(const void *buf, size_t len, int id, int index, int type)
{
    if (len != sizeof(dsp) || id != MSG_ACCEL || type != MSG_TYPE_SET_CAL_DATA) abort();
    if (reject) return -ECONNREFUSED;
    memcpy(dsp, buf, len);
    sends++;
    return 0;
}
"""

cases = r"""
static int failures, checks;
static void setup(int size)
{
    race = checked = unlinks = 0;
    present = size >= 0;
    length = present ? size : 0;
    memcpy(disk, saved, sizeof(saved));
    memcpy(dsp, saved, sizeof(saved));
    read_error = fail_write = writes = sends = 0;
}
static void check(const char *name, int n, int ok)
{
    checks++;
    if (!ok || opened || depth || locked || mounts || paths || refs || factory.accel_factory_mutex) {
        fprintf(stderr, "FAIL %s n=%d writes=%d sends=%d diskX=%d dspX=%d\n",
                name, n, writes, sends, disk[0], dsp[0]);
        failures++;
    }
}
#define same(a,b) (!memcmp(a,b,sizeof(saved)))
int main(void)
{
    char buf[PAGE_SIZE];
    for (int n = 0; n < 12; n++) {
        setup(n);
        accel_factory_init_work();
        check("init preserves DSP on invalid read", n,
              !writes && !sends && same(dsp,saved));
        setup(n);
        memset(buf, 0, sizeof(buf));
        ssize_t result = accel_calibration_show(NULL, NULL, buf);
        check("show rejects invalid record", n,
              !writes && !sends && (result < 0 ||
              (result == 8 && !strcmp(buf,"0,0,0,0\n"))));
    }
    setup(12);
    read_error = -EIO;
    accel_factory_init_work();
    check("legacy read error fallback", -EIO, !writes && sends == 1 && same(dsp,zero));
    setup(12);
    memset(dsp, 0, sizeof(dsp));
    accel_factory_init_work();
    check("valid init", 12, sends == 1 && same(dsp,saved) && !writes);
    check("valid show", 12, accel_calibration_show(NULL,NULL,buf) == 11 &&
          !strcmp(buf,"1,12,23,34\n") && sends == 1 && !writes);
    setup(-1);
    accel_factory_init_work();
    check("first boot", -1, present && length == 12 && writes == 1 &&
          same(disk,zero) && sends == 1 && same(dsp,zero));

    for (int n=-1; n<12; ++n) {
        setup(-1);
        fail_write=n<0 ? -EIO : n ? n : -999;
        accel_factory_init_work();
        check("failed creation not published",n,!present && writes==1 && !sends && unlinks==1);
        fail_write=0;
        accel_factory_init_work();
        check("second init",n,present && length==12 && writes==2 && sends==1 &&
              same(disk,zero) && same(dsp,zero));
        check("normal sample after second init",n,accel_calibration_store(NULL,NULL,"1",1)==1 &&
              length==12 && same(disk,dsp));
    }
    setup(-1);
    race=EXISTING;
    accel_factory_init_work();
    check("concurrent creator",0,!writes && !sends && !unlinks && length==12 && same(disk,saved));
    setup(-1);
    reject=1;
    accel_factory_init_work();
    reject=0;
    check("DSP rejection retains complete first record",0,present && length==12 &&
          same(disk,zero) && !sends && !unlinks);
    for (int r=REPLACED;r<=NO_LOOKUP;r++) {
        setup(-1);
        race=r;
        fail_write=4;
        accel_factory_init_work();
        check("cleanup guards",r,present && writes==1 && !sends && unlinks==(r==DROP_FAILED) &&
              length==(r==COMPLETED ? 12 : 4) &&
              ((r!=REPLACED && r!=COMPLETED) || same(disk,saved)));
    }
    int faults[] = {1,2,3,4,5,6,7,8,9,10,11,-EIO};
    for (int i = 0; i < 12; i++) {
        setup(12);
        fail_write = faults[i];
        ssize_t result = accel_calibration_store(NULL,NULL,"0",1);
        check("failed reset preserves record", fail_write,
              writes && result < 0 && !sends && same(dsp,saved) &&
              length == 12 && same(disk,saved));
        memset(dsp, 0, sizeof(dsp));
        sends = 0;
        accel_factory_init_work();
        check("reinit restores prior record", fail_write, sends == 1 && same(dsp,saved));
    }
    setup(12);
    check("successful reset", 12, accel_calibration_store(NULL,NULL,"0",1) == 1 &&
          writes == 1 && length == 12 && same(disk,zero) && sends == 1 && same(dsp,zero));

    for (int n = 0; n < 12; n++) {
        setup(12);
        read_limit = n;
        fail_write = 4;
        ssize_t result = accel_calibration_store(NULL,NULL,"0",1);
        check("incomplete snapshot of intact file", n,
              result < 0 && !writes && !sends && same(dsp,saved) && same(disk,saved));
        read_limit = -1;
        memset(dsp,0,sizeof(dsp));
        accel_factory_init_work();
        check("snapshot fault reinit", n, sends==1 && same(dsp,saved));
    }
    setup(12);
    read_error = -EIO;
    check("negative snapshot", -EIO, accel_calibration_store(NULL,NULL,"0",1) < 0 &&
          !writes && !sends && same(dsp,saved) && same(disk,saved));

    setup(12);
    reject=1;
    ssize_t fail = accel_calibration_store(NULL,NULL,"0",1);
    check("send failure keeps disk+dsp", 0,
          fail<0 && same(disk,saved) && same(dsp,saved));
    reject=0;
    accel_factory_init_work();
    check("failed send reinit", 0, same(dsp,saved));
    for (int n=0; n<12; n++) {
        setup(n);
        ssize_t result = accel_calibration_store(NULL,NULL,"0",1);
        check("reset repairs truncated", n,
              result == 1 && writes == 1 && length == 12 && same(disk,zero) && same(dsp,zero));
    }
    setup(12);
    fail_write = -999;
    check("zero write", 0, accel_calibration_store(NULL,NULL,"0",1)<0 &&
          writes==1 && !sends && same(disk,saved) && same(dsp,saved));
    printf("LSM6DSO calibration I/O %d checks, %d failures\n", checks, failures);
    return failures != 0;
}
"""

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("lsm6dso_accel.c")
src = path.read_text()
defines = re.findall(r"^#define (?:ACCEL_(?:RAW_DATA_CNT|FACTORY_CAL_CNT|FACTORY_CAL_PATH)|MAX_ACCEL_1G) .*$",
                     src, re.M)
if len(defines) != 4:
    raise SystemExit("Missing or duplicate calibration definitions")
start = src.index("\nint get_accel_cal_data(")
if "static int discard_new_accel_cal(" in src:
    start = src.index("\nstatic int discard_new_accel_cal(")
stop = src.index("\nstatic ssize_t accel_selftest_show(", start)
init = src.index("\nvoid accel_factory_init_work(")
end = src.index("\n}", init) + 2
program = "\n".join([stub, *defines, src[start:stop], src[init:end], cases])
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "accel-io"
    subprocess.run(["cc", "-std=gnu11", "-Werror", "-x", "c", "-", "-o", exe],
                   input=program, text=True, check=True)
    sys.exit(subprocess.run([exe], timeout=10).returncode)
