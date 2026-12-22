#!/usr/bin/env python3
"""Exercise the actual sensors_core.c with a host device model, one fault per process."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
STUB = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/stat.h>
#define __init
#define __exit
#define MODULE_DESCRIPTION(x)
#define MODULE_AUTHOR(x)
#define MODULE_LICENSE(x)
#define subsys_initcall(x)
#define module_exit(x)
#define pr_info(...)
#define pr_err(...)
#define pr_warn(...)
#define IS_ERR(x) ((uintptr_t)(x) >= (uintptr_t)-4095)
#define IS_ERR_OR_NULL(x) (!(x) || IS_ERR(x))
#define PTR_ERR(x) ((long)(intptr_t)(x))
#define ERR_PTR(x) ((void *)(intptr_t)(x))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
typedef unsigned char u8;
typedef int atomic_t;
#define atomic_inc(p) (++*(p))
#define atomic_set(p,v) (*(p)=(v))
#define EV_REL 2
#define REL_DIAL 7
#define REL_HWHEEL 6
struct class { void *dev_uevent; int live; };
struct kobject { int placeholder; };
struct device { struct kobject kobj; dev_t devt; int live; };
struct input_dev { const char *name; struct device dev; };
struct device_attribute {
 ssize_t (*store)(struct device *, struct device_attribute *,const char *,size_t);
};
#define DEVICE_ATTR(n,m,r,w) struct device_attribute dev_attr_##n = {w}
static const char *fault;
static int hits, errors, allocated, registered, linked, published, caps, nevents, probes;
static struct class classes[2];
static struct device devices[2];
static struct input_dev input;
#define CHECK(expr) do { if (!(expr)) { printf("%s: %s failed: %s\n",fault,__func__,#expr); errors++; }} while(0)
static int fail(const char *point) {
 if (strcmp(fault,point)) return 0;
 hits++;
 return 1;
}
static struct class *class_create(const char *name) {
 int i=!strcmp(name,"sensor_event");
 CHECK(i || !strcmp(name,"sensors"));
 if(fail(i?"event_class":"class")) return ERR_PTR(-ENOMEM);
 CHECK(!classes[i].live);
 classes[i].live=1;
 return &classes[i];
}
static void class_destroy(struct class *c) {
 int i=c==classes+1;
 CHECK(c==classes+i && classes[i].live && !devices[i].live);
 classes[i].live=0;
}
static struct device *device_create(struct class *c, void *parent, dev_t id,
                                    void *data, const char *fmt,...) {
 int i=c==classes+1;
 CHECK(c==classes+i && classes[i].live && !devices[i].live);
 if(fail(i?"link_device":"device")) return ERR_PTR(-ENOMEM);
 devices[i].live=1;
 devices[i].devt=id;
 return &devices[i];
}
static void device_unregister(struct device *d) {
 int i=d==devices+1;
 CHECK(d==devices+i && devices[i].live && classes[i].live);
 if(i) CHECK(!linked);
 else published=0; /* device removal also removes its attributes */
 devices[i].live=0;
}
static void device_destroy(struct class *c, dev_t id) {
 int i=c==classes+1;
 CHECK(c==classes+i && devices[i].devt==id);
 device_unregister(devices+i);
}
static int kstrtoll(const char *buf,int base,int64_t *v) {
 char *end;
 *v=strtoll(buf,&end,base);
 return end==buf || (*end && strcmp(end,"\n")) ? -EINVAL : 0;
}
static struct input_dev *input_allocate_device(void) {
 CHECK(!allocated);
 if(fail("allocate")) return NULL;
 allocated=1;
 return &input;
}
static void input_set_capability(struct input_dev *p,int ev,int rel) {
 CHECK(p==&input && allocated && ev==EV_REL);
 if(rel==REL_DIAL) caps|=1;
 if(rel==REL_HWHEEL) caps|=2;
}
static int input_register_device(struct input_dev *p) {
 CHECK(p==&input && allocated && !registered && caps==3);
 CHECK(p && p->name && !strcmp(p->name,"meta_event"));
 if(fail("register")) return -EIO;
 registered=1;
 return 0;
}
static void input_free_device(struct input_dev *p) {
 if(!p) return;
 CHECK(p==&input && allocated && !registered);
 allocated=0;
}
static void input_unregister_device(struct input_dev *p) {
 CHECK(p==&input && allocated && registered);
 CHECK(!linked && !published);
 allocated=registered=0; /* unregister consumes the allocation */
}
static int sysfs_create_link(struct kobject *dir, struct kobject *target,const char *name) {
 CHECK(devices[1].live && dir==&devices[1].kobj);
 CHECK(registered && target==&input.dev.kobj && !strcmp(name,"meta_event") && !linked);
 if(fail("link")) return -EIO;
 linked=1;
 return 0;
}
static void sysfs_remove_link(struct kobject *dir,const char *name) {
 CHECK(devices[1].live && dir==&devices[1].kobj && linked && !strcmp(name,"meta_event"));
 linked=0;
}
static void input_report_rel(struct input_dev *p, int code,int value) {
 CHECK(p==&input && registered && allocated);
 CHECK((nevents==0 && code==REL_DIAL && value==1) ||
       (nevents==1 && code==REL_HWHEEL && value==43));
 nevents++;
}
static void input_sync(struct input_dev *p) {
 CHECK(p==&input && registered && nevents==2);
 nevents++;
}
static void probe(struct device *d,struct device_attribute *a) {
 probes++;
 CHECK(registered && allocated);
 nevents=0;
 CHECK(a->store(d,a,"bad",3)==-EINVAL && nevents==0);
 CHECK(a->store(d,a,"42\n",3)==3 && nevents==3);
}
static int device_create_file(struct device *d,struct device_attribute *a) {
 CHECK(d==devices && d->live && !published);
 if(fail("file")) return -EIO;
 published=1;
 probe(d,a); /* writer arrives before device_create_file returns */
 return 0;
}
static void device_remove_file(struct device *d,struct device_attribute *a) {
 CHECK(d==devices && d->live);
 published=0; /* removing a nonexistent file is harmless */
}
"""
TEST = r"""
int main(int argc,char **argv) {
 fault=argv[1];
 int rc=sensors_class_init();
 int fatal=!strcmp(fault,"class") || !strcmp(fault,"device") ||
           !strcmp(fault,"event_class") || !strcmp(fault,"link_device");
 int normal=!strcmp(fault,"ok"), file=!strcmp(fault,"file");
 CHECK(hits==!normal);
 CHECK(fatal ? rc<0 : rc==0);
 if(!rc) {
  CHECK(classes[0].live && classes[1].live && devices[0].live && devices[1].live);
  CHECK(published==normal && probes==normal);
  CHECK(registered==(normal || file) && allocated==registered && linked==registered);
  CHECK(meta_input_dev==(registered ? &input : NULL));
  if(published) probe(sensor_dev,&dev_attr_flush);
  sensors_class_exit();
 }
 CHECK(!classes[0].live && !classes[1].live);
 CHECK(!devices[0].live && !devices[1].live && !published);
 CHECK(!allocated && !registered && !linked);
 printf("%s: %d errors\n",fault,errors);
 return errors!=0;
}
"""

def main():
    arg = sys.argv[1] if len(sys.argv)>1 else HERE / "sensors_core.c"
    raw = sys.stdin.buffer.read() if arg == "-" else Path(arg).read_bytes()
    print("sensors_core.c SHA256", hashlib.sha256(raw).hexdigest(), flush=True)
    source, removed = re.subn(r"^\s*#include[^\n]*", "", raw.decode(), flags=re.M)
    if not removed:
        raise ValueError("no kernel includes found")
    cases = "ok class device event_class link_device allocate register link file".split()
    failed = []
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        exe = Path(tmp)/"sensors-test"
        subprocess.run(["cc", "-std=gnu11", "-Werror=implicit-function-declaration",
                        "-x", "c", "-", "-o", str(exe)], input=STUB+source+TEST,
                       text=True, check=True)
        for case in cases:
            result = subprocess.run([exe,case], timeout=5)
            if result.returncode:
                failed.append(case)
    print(f"{len(cases)} cases, {len(failed)} failed", *failed)
    return int(bool(failed))

if __name__ == "__main__":
    sys.exit(main())
