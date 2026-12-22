"""Check failure, retry and unregistration for all factory sensor types."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name('adsp_factory.c')
text = source.read_text()
body = text[text.index('int adsp_factory_register('):text.index('\n}', text.index('int adsp_factory_unregister(')) + 2]
names = re.findall(r'case (MSG_\w+):', body)
assert len(names) == 11 and 'MSG_ACCEL' in names
code = 'enum {' + ','.join(names) + ', COUNT};\n' + r"""
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>
#define pr_info(...)
#define CONFIG_SUPPORT_DUAL_OPTIC
struct device_attribute { int n; };
struct device { int n; };
static struct device valid, failed;
static struct factory {
    struct device_attribute **sensor_attr[COUNT];
    struct device *sensor_device[COUNT];
    bool sysfs_created[COUNT];
} state, *data = &state;
static int status, removed, errors;
static int sensors_register(struct device **dev, struct factory *f,
                            struct device_attribute **attrs, char *name)
{
    *dev = status ? &failed : &valid;
    return status;
}
static void sensors_unregister(struct device *dev, struct device_attribute **attrs)
{
    if (dev != &valid) errors++;
    removed++;
}
""" + body + r"""
int main(void)
{
    struct device_attribute *attrs[] = { NULL };
    for (int i = 0; i < COUNT; i++) {
        status = -ENOMEM;
        removed = 0;
        if (adsp_factory_register(i, attrs) != status || data->sysfs_created[i] ||
            data->sensor_device[i]) errors++;
        adsp_factory_unregister(i);
        if (removed) errors++;
        status = 0;
        if (adsp_factory_register(i, attrs) || !data->sysfs_created[i] ||
            data->sensor_device[i] != &valid || data->sensor_attr[i] != attrs) errors++;
        adsp_factory_unregister(i);
        adsp_factory_unregister(i);
        if (removed != 1 || data->sysfs_created[i]) errors++;
    }
    printf("%d sensor types, %d errors\n", COUNT, errors);
    return errors != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'registration'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
