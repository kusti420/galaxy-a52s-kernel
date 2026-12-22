#!/usr/bin/env python3
"""Exercise the actual accelerometer init path with both vibrator configurations.

Pass the driver source path, or '-' for stdin. Each fault runs in a fresh
process so a NULL dereference does not prevent subsequent coverage.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUB = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define __init
#define GFP_KERNEL 0
#define MSG_ACCEL 1
#define MOTOR_OFF 0
#define ACCEL_RAW_DATA_CNT 3
#define HRTIMER_MODE_REL 2
#define A52_MOTOR_BIND_MS 2000
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
#define msecs_to_jiffies(x) (x)
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "%s\n", #expr); exit(1); } } while (0)
typedef int atomic_t;
struct notifier_block { int notifier_call, priority; };
struct hrtimer { int initialized, function; };
struct work_struct { int function; };
struct workqueue_struct { const char *name; };
enum { slpi_motor_work_func = 1, motor_stop_timer_func, ssc_motor_notify };
static int acc_attrs[1], a52_motor_bind_work;
static int premature, registrations, scheduled, published, allocations, queues, fault;
static struct workqueue_struct workqueues[2];
#define INIT_WORK(w, f) ((w)->function = (f))
#define atomic_set(a, b) (*(a) = (b))
#define hrtimer_init(t, c, m) ((t)->initialized = (c) == CLOCK_MONOTONIC && (m) == HRTIMER_MODE_REL)
"""

MOCK = r"""
enum { OK, ACC_ALLOC, REGISTER, MOTOR_ALLOC, MOTOR_QUEUE };
static void *live[2];
static void *kzalloc(size_t n, int flags)
{
    int motor = n != sizeof(struct accel_data);
    if (fault == (motor ? MOTOR_ALLOC : ACC_ALLOC)) return NULL;
    CHECK(!live[motor]);
    void *p = calloc(1, n);
    CHECK(p);
    live[motor] = p;
    allocations++;
    return p;
}

static void kfree(void *p)
{
    if (!p) return;
    int motor = p != live[0];
    CHECK(p == live[motor]);
    CHECK(!workqueues[motor].name);
    live[motor] = NULL;
    allocations--;
    free(p);
}

static struct workqueue_struct *create_singlethread_workqueue(const char *name)
{
    int motor = !strcmp(name, "slpi_motor_wq");
    CHECK(motor);
    if (fault == MOTOR_QUEUE) return NULL;
    CHECK(!workqueues[motor].name);
    workqueues[motor].name = name;
    queues++;
    return &workqueues[motor];
}

static void destroy_workqueue(struct workqueue_struct *q)
{
    CHECK(q == &workqueues[0] || q == &workqueues[1]);
    CHECK(q->name);
    q->name = NULL;
    queues--;
}

static void ready(void)
{
    CHECK(pdata && pdata == live[0]);
    CHECK(!workqueues[0].name);
    CHECK(pdata->lpf_onoff && pdata->st_complete);
#ifdef CONFIG_SEC_VIB_NOTIFIER
    CHECK(pdata_motor && pdata_motor == live[1]);
    CHECK(pdata_motor->slpi_motor_wq == &workqueues[1] && workqueues[1].name);
    CHECK(pdata_motor->motor_nb.notifier_call == ssc_motor_notify);
    CHECK(pdata_motor->motor_nb.priority == 1);
    CHECK(pdata_motor->motor_stop_timer.initialized);
    CHECK(pdata_motor->motor_stop_timer.function == motor_stop_timer_func);
    CHECK(pdata_motor->work_slpi_motor.function == slpi_motor_work_func);
    CHECK(pdata_motor->motor_state == MOTOR_OFF);
#endif
}

static int adsp_factory_register(int sensor, int *attrs)
{
    CHECK(sensor == MSG_ACCEL && attrs == acc_attrs);
    CHECK(++registrations == 1);
    /* Record premature publication but still exercise each fault path. */
    premature = !pdata;
#ifdef CONFIG_SEC_VIB_NOTIFIER
    premature |= !pdata_motor;
#endif
    if (!premature) ready();
    else fprintf(stderr, "registered before allocation\n");
    if (fault == REGISTER) return -EAGAIN;
    published = 1;
    return 0;
}

static int schedule_delayed_work(int *work, int delay)
{
    CHECK(published && work == &a52_motor_bind_work && delay == A52_MOTOR_BIND_MS);
    CHECK(++scheduled == 1);
    if (!premature) ready();
    return 1;
}
"""
MAIN = r"""
int main(int argc, char **argv)
{
#ifdef CONFIG_SEC_VIB_NOTIFIER
    int motor = 1;
    CHECK(sizeof(struct accel_motor_data) != sizeof(struct accel_data));
#else
    int motor = 0;
#endif
    fault = atoi(argv[1]);
    int rc = lsm6dso_accel_factory_init();
    CHECK(rc == (fault == OK ? 0 : fault == REGISTER ? -EAGAIN : -ENOMEM));
    CHECK(registrations == (fault == OK || fault == REGISTER));
    CHECK(published == (fault == OK));
    CHECK(scheduled == (motor && fault == OK));
    CHECK(allocations == (fault == OK ? 1 + motor : 0));
    CHECK(queues == (motor && fault == OK));
    CHECK(!premature);
    if (fault == OK) ready();
    else {
        CHECK(!pdata);
#ifdef CONFIG_SEC_VIB_NOTIFIER
        CHECK(!pdata_motor);
#endif
    }
    return 0;
}
"""


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else HERE / "lsm6dso_accel.c"
    source = sys.stdin.read() if path == "-" else Path(path).read_text()
    start = source.index("#ifdef CONFIG_SEC_VIB_NOTIFIER", source.index("ACCEL_FACTORY_CAL_PATH"))
    end = source.index("static ssize_t accel_vendor_show", start)
    funcs = re.findall(r"^static int __init lsm6dso_accel_factory_init\(void\).*?^\}", source, re.M | re.S)
    if len(funcs) != 1:
        raise ValueError("expected one complete lsm6dso_accel_factory_init")
    program = STUB + source[start:end] + MOCK + funcs[0] + MAIN
    cases = ["success", "accel allocation", "register", "motor allocation", "motor queue"]
    failures = 0
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        binary = Path(tmp) / "init"
        for motor in (False, True):
            flags = ["-DCONFIG_SEC_VIB_NOTIFIER"] if motor else []
            subprocess.run(["clang", "-std=gnu11", "-O1", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", *flags, "-x", "c", "-", "-o", binary],
                           input=program, text=True, check=True)
            for i, label in enumerate(cases[:5 if motor else 3]):
                result = subprocess.run([binary, str(i)], text=True, capture_output=True, timeout=5)
                failures += result.returncode != 0
                print(f"vibrator={int(motor)} {label}:",
                      f"FAIL {result.returncode} {result.stderr.strip()}" if result.returncode else "PASS")
    print(f"{failures} failures in 8 cases")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
