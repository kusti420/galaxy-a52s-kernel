"""Run KGSL open/release and the target PM helpers with injected PM outcomes."""
from pathlib import Path
import subprocess, sys, tempfile

source, header = (Path(arg).read_text() for arg in sys.argv[1:])


def function(text, signature):
    start = text.index(signature)
    return text[start:text.index('\n}', start) + 2] + '\n'


code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
struct device {int users, puts, undos;};
struct platform_device {struct device dev;};
struct inode {int minor;};
struct file {void *private_data;};
struct kgsl_device_private;
struct ops {
    struct kgsl_device_private *(*device_private_create)(void);
    void (*device_private_destroy)(struct kgsl_device_private *);
};
struct kgsl_device {struct platform_device *pdev; struct ops *ftbl;};
struct kgsl_device_private {struct kgsl_device *device; void *process_priv;};
static int resume_rc, fail;
#define RPM_GET_PUT 1
static int __pm_runtime_resume(struct device *d, int flags) {
    if (flags != RPM_GET_PUT) abort();
    d->users++;
    return resume_rc;
}
static void pm_runtime_put_noidle(struct device *d) {d->users--; d->undos++;}
static void pm_runtime_put(struct device *d) {d->users--; d->puts++;}
static struct kgsl_device_private *create(void) {
    return fail == 1 ? NULL : calloc(1,sizeof(struct kgsl_device_private));
}
static void destroy(struct kgsl_device_private *p) {free(p);}
static struct ops ops = {create,destroy};
static struct platform_device platform;
static struct kgsl_device gpu = {&platform,&ops};
#define iminor(i) ((i)->minor)
#define kgsl_get_minor(m) ((m) ? NULL : &gpu)
#define dev_err(...) ((void)0)
#define pr_err(...) ((void)0)
#define kfree free
#define kgsl_open_device(d) (fail == 2 ? -EIO : 0)
#define kgsl_process_private_open(d) (fail == 3 ? (void *)(intptr_t)-EINVAL : (void *)&gpu)
#define IS_ERR(p) ((intptr_t)(p)<0)
#define PTR_ERR(p) ((intptr_t)(p))
static int kgsl_close_device(struct kgsl_device *d) {return 0;}
#define device_release_contexts(p) ((void)(p))
#define kgsl_process_private_close(p,q) ((void)(q))
"""
for helper in ('pm_runtime_get_sync', 'pm_runtime_resume_and_get'):
    code += function(header, 'static inline int ' + helper + '(')
for name in ('kgsl_open', 'kgsl_release'):
    code += function(source, 'static int ' + name + '(struct inode *inodep, struct file *filep)\n{')
code += r"""
int main(void) {
    int errors=0, cases=0;
    int returns[]={-EBUSY,-EIO,0,1}, failures[]={0,-ENOMEM,-EIO,-EINVAL};
    struct inode node={0};
    for (int i=0;i<4;i++) for (fail=0;fail<4;fail++) {
        struct device *d=&platform.dev;
        *d=(struct device){.users=3};
        resume_rc=returns[i];
        int expected=resume_rc<0 ? resume_rc : failures[fail];
        for (int n=1;n<=100;n++) {
            struct file f={0};
            int r=kgsl_open(&node,&f);
            cases++;
            if (r!=expected || !!f.private_data != !r || d->users!=3+(!r))
                errors++;
            if (!r && f.private_data && kgsl_release(&node,&f)) errors++;
            if (f.private_data || d->users!=3 || d->puts!=(resume_rc<0?0:n)
                || d->undos!=(resume_rc<0?n:0)) errors++;
        }
        if (d->users!=3) printf("resume=%d stage=%d after 100 users=%d expected=3\n",resume_rc,fail,d->users);
    }
    printf("%d cases, %d failed assertions\n",cases,errors);
    return !!errors;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'pm'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
