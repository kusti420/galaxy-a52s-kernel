#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay station TX through ARGOS and ICC core with a controlled provider."""
import argparse
import os
from pathlib import Path
import re
import resource
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", nargs="?", type=Path,
                    default=Path(__file__).with_name("sec_argos.c"))
parser.add_argument("--icc-core", type=Path,
                    default=Path(__file__).resolve().parents[3] /
                    "bsp612/kernel/drivers/interconnect/core.c")
parser.add_argument("--soc-repo", type=Path,
                    default=Path(__file__).resolve().parents[3] / "bsp612/soc-repo",
                    help="board source: path ids and suspend buckets of the DDR vote")
parser.add_argument("--dtsi", type=Path, default=Path(__file__).with_name("argos.dtsi"))
parser.add_argument("--table", choices=("both", "builtin", "dt"), default="both")
args = parser.parse_args()
source = args.source.read_text()


def extract(name, text=source):
    match = re.search(r"^(?:static )?\w+ [^\n]*\b" + name + r"\([^;{}]*?\)\n\{.*?^\}",
                      text, re.M | re.S)
    if not match:
        raise ValueError(f"Could not locate ARGOS function {name}")
    return match[0]


names = ("argos_find_index", "find_max", "check_update_freq", "argos_set_cpu", "argos_set_ddr",
         "argos_wifi_direction", "argos_freq_lock", "argos_unlock_locked", "argos_block_enable",
         "argos_release_all", "argos_reboot_notifier", "argos_level", "argos_pm_qos_notify",
         "nt_aggregate", "nt_update_wifi_ddr", "nt_update_target", "nt_open", "nt_release", "nt_write",
         "argos_status_show", "argos_probe", "argos_remove")
optional_names = {"argos_wifi_direction", "argos_level", "nt_update_wifi_ddr"}
names = tuple(name for name in names if name not in optional_names or f" {name}(" in source)

defines = ("CFLM_ARGOS", "DVFS_ARGOS_ID", "TYPE_SHIFT", "TYPE_MASK_BIT", "FREQ_UNLOCK", "SKIP_FREQ_UPDATE",
           "FREQ_UPDATE", "CPU_UNLOCK_FREQ", "DDR_UNLOCK_FREQ", "BUS_W", "MHZ_TO_KBPS", "PM_QOS_DEFAULT_VALUE",
           "PM_QOS_NETWORK_THROUGHPUT_DEFAULT_VALUE")
macro_source = []
for name in defines:
    match = re.search(r"^#define " + name + r"(?:\([^)]+\))?[ \t]+.*$", source, re.M)
    if not match:
        raise ValueError(f"Could not locate ARGOS macro {name}")
    macro_source.append(match[0])

bindings = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef int32_t s32;
typedef uint32_t u32;
typedef uint64_t u64;
struct inode {};
struct notifier_block {};
struct file { void *private_data; };
struct device {};
struct device_attribute {};
struct platform_device { struct device dev; };
struct icc_node {
    struct icc_path *path;
    size_t index;
    u32 peak;
};
struct icc_path {
    size_t num_nodes;
    struct { struct icc_node *node; u32 avg_bw, peak_bw; } reqs[2];
};
struct mutex { pthread_mutex_t gate; bool locked; };
#define MUTEX_INIT { .gate = PTHREAD_MUTEX_INITIALIZER }
struct list_head { struct list_head *next, *prev; };
enum { THRESHOLD, BIG_MIN_FREQ, BIG_MAX_FREQ, LITTLE_MIN_FREQ, LITTLE_MAX_FREQ,
       DDR_FREQ, RESERVED, TASK_AFFINITY_EN, IRQ_AFFINITY_EN, SCHED_BOOST_EN, ITEM_MAX };
enum { BOOST_CPU, BOOST_DDR, BOOST_MAX };
struct boost_table { unsigned int items[ITEM_MAX]; };
struct argos {
    const char *desc;
    const struct boost_table *tables;
    int ntables, prev_level;
    bool argos_block;
    u64 wifi_ddr_generation;
    struct { void *head; } argos_notifier;
    struct mutex level_mutex;
};
struct argos_platform_data {
    struct argos *devices;
    int ndevice;
    int *boost_list[BOOST_MAX];
    int boost_max[BOOST_MAX];
    bool from_dt;
};
NT_REQ_DECLARATION
static struct argos_platform_data *argos_pdata;
static bool argos_stopped;
static struct icc_path icc_path, *path_argos_bw;
static struct icc_path *offered_path;
static struct icc_node nodes[2];
static int boost_unlock_freq[] = { CPU_UNLOCK_FREQ, DDR_UNLOCK_FREQ };
static int state_cpu = CPU_UNLOCK_FREQ;
static uint32_t state_ddr;
static unsigned int ddr_updates;
static unsigned int provider_calls;
static int provider_error, icc_result;
static unsigned int path_puts;
static struct list_head nt_reqs = { &nt_reqs, &nt_reqs };
static s32 nt_target = PM_QOS_NETWORK_THROUGHPUT_DEFAULT_VALUE;
static unsigned long nt_writes, nt_notifies;
static struct mutex nt_lock = MUTEX_INIT, icc_bw_lock = MUTEX_INIT;
static struct mutex argos_ddr_lock __attribute__((unused)) = MUTEX_INIT;
static pthread_barrier_t before_stop, after_stop;
static _Thread_local bool pause_ddr_lock;
static int ddr_accepted_mhz __attribute__((unused)), ddr_error __attribute__((unused));
enum { GFP_KERNEL = 0, NOTIFY_OK = 0, NOTIFY_BAD = 1, SYS_POWER_OFF, SYS_RESTART };
#define READ_ONCE(v) (v)
#define pr_err(...)
#define pr_debug(...) ((void)0)
#define dev_dbg(...) ((void)0)
#define pr_warn_ratelimited(...) ((void)0)
#define argos_info(...) ((void)0)
#define spin_lock(...) ((void)0)
#define spin_unlock(...) ((void)0)
#define __user
#define kfree free
#define kzalloc(size, flag) calloc(1, size)
#define copy_from_user(dst, src, count) (memcpy(dst, src, count), 0)
#define min(a,b) ((a) < (b) ? (a) : (b))
#define WARN_ON(condition) (condition)
#define IS_ERR(pointer) false
#define PTR_ERR(pointer) ((long)(pointer))
#define EPROBE_DEFER 517
#define WRITE_ONCE(var, value) ((var) = (value))
#define lockdep_assert_held(lock) assert((lock)->locked)
#define list_for_each_entry(req, head, member) \
    for (struct list_head *link = (head)->next; \
         link != (head) && ((req) = (void *)((char *)link - offsetof(struct nt_req, member)), \
                            (void)(req), true); \
         link = link->next)

static int test_cpu(unsigned int id, unsigned int freq) {
    assert(id == DVFS_ARGOS_ID);
    state_cpu = (int)freq;
    return 0;
}
static int (*p_set_freq_limit)(unsigned int, unsigned int) = test_cpu;
static void argos_task_affinity_apply(int type, bool on) { (void)type; (void)on; }
static void argos_irq_affinity_apply(int type, bool on) { (void)type; (void)on; }
static void argos_hmpboost_apply(int type, bool on) { (void)type; (void)on; }
static void blocking_notifier_call_chain(void *head, unsigned long speed, void *unused) {
    (void)head; (void)speed; (void)unused;
}
static void mutex_lock(struct mutex *lock) {
    if (pause_ddr_lock && lock == &argos_ddr_lock) {
        pause_ddr_lock = false;
        pthread_barrier_wait(&before_stop);
        pthread_barrier_wait(&after_stop);
    }
    assert(pthread_mutex_lock(&lock->gate) == 0);
    assert(!lock->locked);
    lock->locked = true;
}
static void mutex_unlock(struct mutex *lock) {
    assert(lock->locked);
    lock->locked = false;
    assert(pthread_mutex_unlock(&lock->gate) == 0);
}
static int mutex_trylock(struct mutex *lock) {
    int ret = pthread_mutex_trylock(&lock->gate);
    if (ret == EBUSY)
        return 0;
    assert(!ret && !lock->locked);
    lock->locked = true;
    return 1;
}
static void aggregate_requests(struct icc_node *node) {
    assert(icc_bw_lock.locked);
    node->peak = node->path->reqs[node->index].peak_bw;
}
static int apply_constraints(struct icc_path *path) {
    assert(icc_bw_lock.locked && path == &icc_path);
    assert(nodes[0].peak == nodes[1].peak);
    ++provider_calls;
    if (provider_error) {
        int error = provider_error;
        provider_error = 0;
        return error;
    }
    state_ddr = nodes[0].peak;
    return 0;
}
static void trace_icc_set_bw(struct icc_path *path, struct icc_node *node,
                            size_t index, u32 avg, u32 peak) {
    assert(node == &nodes[index] && !avg && node->peak == peak);
}
static void trace_icc_set_bw_end(struct icc_path *path, int ret) {
    assert(!icc_bw_lock.locked && path == &icc_path);
    icc_result = ret;
    ++ddr_updates;
}
int icc_set_bw(struct icc_path *path, u32 avg, u32 peak);
static struct icc_path *of_icc_get(struct device *device, const char *name) {
    return offered_path;
}
static void icc_put(struct icc_path *path) {
    if (path) {
        assert(path == &icc_path);
        ++path_puts;
        /* Model the real core's single final zero request before detaching. */
        icc_set_bw(path, 0, 0);
    }
}
static int sysfs_emit_at(char *buf, int offset, const char *format, ...) {
    va_list args;
    va_start(args, format);
    int len = vsnprintf(buf + offset, 4096 - offset, format, args);
    va_end(args);
    assert(len >= 0 && len < 4096 - offset);
    return len;
}
static void list_add_tail(struct list_head *entry, struct list_head *head) {
    entry->next = head;
    entry->prev = head->prev;
    head->prev->next = entry;
    head->prev = entry;
}
static void list_del(struct list_head *entry) {
    entry->prev->next = entry->next;
    entry->next->prev = entry->prev;
}
static bool list_empty(struct list_head *head) { return head->next == head; }
static int kstrtoint(const char *text, int base, int *out) {
    char *end;
    *out = strtol(text, &end, base);
    return end == text || (*end && strcmp(end, "\n")) ? -EINVAL : 0;
}
"""

# Run the same stock-width contract against both source table forms.
built_in = re.search(
    r'\{ "WIFI TX", "wlan0", NULL, 2, \{((?:\s*\{ \{ [^}]+ \} \},?){2})',
    source,
)
dts = args.dtsi.read_text()
dt = re.search(r'boot_device@1\s*\{[^}]*net_boost,table\s*=\s*<([^>]+)>;', dts)
if not built_in or not dt:
    raise ValueError("Could not locate both station TX tables")
tables = (re.findall(r"\d+", built_in[1]), dt[1].split())
if any(len(values) != 20 for values in tables):
    raise ValueError("Expected two ten-cell rows in each station TX table")

# The board node must name the path of stock: icc_get(dev, MASTER_APPSS_PROC, SLAVE_EBI1).
# A wrong pair still gives a valid path, so only the numbers can show it.
def soc_text(name):
    path = args.soc_repo / name
    if not path.is_file():
        parser.error(f"{path} is missing: give the board source with --soc-repo")
    return path.read_text()


ids = soc_text("include/dt-bindings/interconnect/qcom,yupik.h")
yupik = soc_text("drivers/interconnect/qcom/yupik.c")
pairs = re.findall(r"^\s*interconnects\s*=\s*(.*?);", dts, re.M | re.S)
want = []
for label, end in (("gem_noc", "MASTER_APPSS_PROC"), ("mc_virt", "SLAVE_EBI1")):
    number = re.search(r"^#define\s+" + end + r"\s+(\d+)$", ids, re.M)
    nodes = re.search(r"\*" + label + r"_nodes\[\] = \{(.*?)^\};", yupik, re.M | re.S)
    if not number or not nodes or f"[{end}]" not in nodes[1]:
        raise ValueError(f"{end} is not a node of {label}: review the DDR path")
    want.append(f"&{label} {number[1]}")
if [" ".join(pair.split()) for pair in pairs] != [f"<{' '.join(want)}>"]:
    raise SystemExit(f"DDR path is {pairs}, stock is {want}")
print("DDR path is the one of stock: " + " ".join(want))

# Stock keeps a live speed vote over suspend: no suspend hook, and no tag on the path.
hooks = re.findall(r"\.(?:pm|suspend\w*|resume\w*|freeze|thaw)\s*=|register_pm_notifier|"
                   r"register_syscore_ops|icc_set_tag|icc_disable", source)
if hooks:
    raise SystemExit(f"Suspend handling differs from stock: {hooks}")

checks = r"""
static int failures;

static void vote(struct file *fd, const char *frame) {
    size_t count = strlen(frame) + 1;
    assert(nt_write(fd, frame, count, NULL) == (ssize_t)count);
}

static void expect(const char *event, int level, int cpu, uint32_t peak, unsigned int updates) {
    assert(argos_pdata->devices[0].prev_level == level);
    assert(state_cpu == cpu);
    assert(ddr_updates == updates);
    printf("%s: ICC peak %u kB/s (expected %u)\n", event, state_ddr, peak);
    failures += state_ddr != peak;
}

static void expect_status(const char *event, int requested, int accepted, int error) {
    char status[4096], request[64], result[64];

    argos_status_show(NULL, NULL, status);
    snprintf(request, sizeof(request), "ddr: icc max %d\n", requested);
    snprintf(result, sizeof(result), "ddr accepted: %d error: %d\n", accepted, error);
    assert(strstr(status, request));
    if (!strstr(status, result)) {
        printf("%s: missing %s%s", event, result, status);
        ++failures;
    }
}

static void expect_rollback(u32 previous, unsigned int calls) {
    assert(icc_result == -EIO);
    assert(provider_calls == calls);
    for (size_t i = 0; i < icc_path.num_nodes; ++i) {
        assert(icc_path.reqs[i].avg_bw == 0);
        assert(icc_path.reqs[i].peak_bw == previous);
        assert(nodes[i].peak == previous);
    }
}

struct writer {
    struct file fd;
    const char *frame;
    pthread_barrier_t *start;
};

static void *write_at_barrier(void *opaque) {
    struct writer *writer = opaque;
    int result = pthread_barrier_wait(writer->start);
    assert(result == 0 || result == PTHREAD_BARRIER_SERIAL_THREAD);
    vote(&writer->fd, writer->frame);
    return NULL;
}

static void race_writers(void) {
    pthread_barrier_t start;
    pthread_t workers[2];
    struct writer low = { .frame = "0x141\n", .start = &start };
    struct writer high = { .frame = "0xc81\n", .start = &start };
    struct file idle;

    assert(pthread_barrier_init(&start, NULL, 2) == 0);
    assert(nt_open(NULL, &idle) == 0);
    for (int i = 0; i < 20; ++i) {
        assert(nt_open(NULL, &low.fd) == 0 && nt_open(NULL, &high.fd) == 0);
        assert(pthread_create(&workers[0], NULL, write_at_barrier, &low) == 0);
        assert(pthread_create(&workers[1], NULL, write_at_barrier, &high) == 0);
        assert(pthread_join(workers[0], NULL) == 0 && pthread_join(workers[1], NULL) == 0);
        failures += state_ddr != 20644000;
        if (i % 2) {
            assert(nt_release(NULL, &high.fd) == 0);
            failures += state_ddr != 4068000;
            assert(nt_release(NULL, &low.fd) == 0);
        } else {
            assert(nt_release(NULL, &low.fd) == 0);
            failures += state_ddr != 20644000;
            assert(nt_release(NULL, &high.fd) == 0);
        }
        assert(state_ddr == 0);
    }
    assert(nt_release(NULL, &idle) == 0);
    assert(pthread_barrier_destroy(&start) == 0);
    puts("20 concurrent writer pairs with alternating close order");
}

static void exercise(const struct boost_table *table) {
    int cpu = CPU_UNLOCK_FREQ;
    int ddr = DDR_UNLOCK_FREQ;
    struct argos device = {
        .desc = "WIFI TX", .tables = table, .ntables = 2, .prev_level = FREQ_UNLOCK,
        .level_mutex = MUTEX_INIT
    };
    struct argos_platform_data pdata = {
        .devices = &device, .ndevice = 1, .boost_list = {&cpu, &ddr},
        .boost_max = {CPU_UNLOCK_FREQ, DDR_UNLOCK_FREQ}
    };
    struct file first, second, idle;
    struct platform_device pdev;

    argos_pdata = &pdata;
    ddr_updates = 0;
    provider_calls = 0;
    offered_path = &icc_path;
    assert(argos_probe(&pdev) == 0);
    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0x131\n"); /* 19 Mbps */
    expect("below threshold", -1, -1, 0, 0);
    vote(&first, "0x141\n"); /* 20 Mbps */
    expect("20 Mbps", 0, 576000, 4068000, 1);
    vote(&first, "0xc81\n"); /* 200 Mbps */
    expect("200 Mbps", 1, 2131200, 20644000, 2);
    vote(&first, "0xc71\n"); /* 199 Mbps */
    expect("step down to 199 Mbps", 0, 576000, 4068000, 3);
    vote(&first, "0x01\n");
    expect("quiet", -1, -1, 0, 4);
    vote(&first, "0x01\n");
    expect("still quiet", -1, -1, 0, 4);

    vote(&first, "0x141\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0xc81\n");
    expect("higher vote wins", 1, 2131200, 20644000, 6);
    assert(nt_release(NULL, &second) == 0);
    expect("winning fd closes", 0, 576000, 4068000, 7);
    assert(nt_release(NULL, &first) == 0);
    expect("last fd closes", -1, -1, 0, 8);
    assert(list_empty(&nt_reqs));

    assert(nt_open(NULL, &first) == 0);
    assert(nt_open(NULL, &idle) == 0);
    provider_error = -EIO;
    vote(&first, "0x141\n");
    expect("ICC rejects set", 0, 576000, 0, 9);
    expect_rollback(0, 10);
    expect_status("ICC rejects set", 1017, 0, -EIO);
    vote(&first, "0x141\n");
    expect("duplicate rejected set", 0, 576000, 0, 9);
    vote(&first, "0xc81\n");
    expect("changed request succeeds", 1, 2131200, 20644000, 10);
    expect_status("changed request succeeds", 5161, 5161, 0);

    u32 prior_vote = state_ddr;
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x141\n");
    provider_error = -EIO;
    assert(nt_release(NULL, &first) == 0);
    expect("ICC rejects winning close fallback", 0, 576000, 20644000, 11);
    expect_rollback(prior_vote, 13);
    expect_status("ICC rejects winning close fallback", 1017, 5161, -EIO);
    provider_error = -EIO;
    assert(nt_release(NULL, &second) == 0);
    expect("ICC rejects zero with idle fd open", -1, -1, 20644000, 12);
    expect_rollback(prior_vote, 15);
    expect_status("ICC rejects zero with idle fd open", 0, 5161, -EIO);
    assert(nt_release(NULL, &idle) == 0);

    assert(nt_open(NULL, &first) == 0);
    assert(nt_open(NULL, &idle) == 0);
    vote(&first, "0x141\n");
    expect("new writer succeeds", 0, 576000, 4068000, 13);
    expect_status("new writer succeeds", 1017, 1017, 0);
    assert(nt_release(NULL, &first) == 0);
    expect("zero accepted with idle fd open", -1, -1, 0, 14);
    expect_status("zero accepted with idle fd open", 0, 0, 0);
    for (int i = 0; i < 10000; ++i)
        vote(&idle, "0x0\n");
    assert(nt_release(NULL, &idle) == 0);
    expect("idle FD produces no extra ICC work", -1, -1, 0, 14);
    assert(list_empty(&nt_reqs));

    path_puts = 0;
    argos_remove(&pdev);
    assert(!path_argos_bw && path_puts == 1);
    if (ddr_updates != 15) {
        printf("teardown submitted %u zero requests, expected one\n", ddr_updates - 14);
        ++failures;
    }
    ddr_updates = 0;

    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    expect("pending before probe", 1, 2131200, 0, 0);
    provider_error = -EIO;
    assert(argos_probe(&pdev) == 0);
    expect("late probe rejects pending boost", 1, 2131200, 0, 1);
    expect_status("late probe rejects pending boost", 5161, 0, -EIO);
    assert(icc_result == -EIO);
    vote(&first, "0x0\n");
    expect_status("zero already accepted", 0, 0, 0);
    assert(nt_release(NULL, &first) == 0);
    race_writers();
    argos_remove(&pdev);
    assert(!path_argos_bw && path_puts == 2);
    assert(pthread_mutex_destroy(&device.level_mutex.gate) == 0);
}

static void *write_during_stop(void *fd) {
    pause_ddr_lock = true;
    vote(fd, "0xc81\n");
    return NULL;
}

static void mixed_writers(const struct boost_table *tx_table) {
    const struct boost_table quiet = { { 0 } };
    const struct boost_table ufs = { { 800, 0, 0, 902400 } };
    const struct boost_table rx_ddr = { { 20, 0, 0, 0, 0, 777 } };
    const struct boost_table ufs_ddr = { { 800, 0, 0, 902400, 0, 888 } };
    struct argos devices[] = {
        { .desc = "WIFI TX", .tables = tx_table, .ntables = 2,
          .prev_level = FREQ_UNLOCK, .level_mutex = MUTEX_INIT },
        { .desc = "WIFI RX", .tables = &quiet, .ntables = 1,
          .prev_level = FREQ_UNLOCK, .level_mutex = MUTEX_INIT },
        { .prev_level = FREQ_UNLOCK, .level_mutex = MUTEX_INIT },
        { .desc = "UFS", .tables = &ufs, .ntables = 1,
          .prev_level = FREQ_UNLOCK, .level_mutex = MUTEX_INIT },
    };
    int cpu[] = { -1, -1, -1, -1 };
    int ddr[] = { 0, 0, 0, 0 };
    struct argos_platform_data pdata = {
        .devices = devices, .ndevice = 4, .boost_list = {cpu, ddr},
        .boost_max = {CPU_UNLOCK_FREQ, DDR_UNLOCK_FREQ}
    };
    struct file first, second, third;
    struct platform_device pdev;

    argos_pdata = &pdata;
    offered_path = &icc_path;
    assert(argos_probe(&pdev) == 0);
    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x02\n");
    assert(nt_release(NULL, &first) == 0);
    assert(nt_target == 0x02 && !list_empty(&nt_reqs));
    printf("mixed close: target=0x%x requested=%d accepted=%d peak=%u legacy CPU=%d\n",
           nt_target, pdata.boost_max[BOOST_DDR], ddr_accepted_mhz, state_ddr, state_cpu);
    fflush(stdout);
    expect_status("TX close leaves quiet RX", 0, 0, 0);
    assert(nt_release(NULL, &second) == 0);

    /* The CPU level follows the last aggregate, the DDR vote the live samples. */
    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    vote(&first, "0x02\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x141\n");
    expect_status("lower TX aggregate keeps the higher live sample", 5161, 5161, 0);
    printf("lower TX aggregate: peak=%u (expected 20644000) CPU=%d\n", state_ddr, state_cpu);
    failures += state_ddr != 20644000;
    assert(nt_release(NULL, &second) == 0);
    assert(nt_release(NULL, &first) == 0);
    expect_status("both TX writers close", 0, 0, 0);

    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    vote(&first, "-0x2\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x0\n");
    expect_status("release of all levels keeps the live sample", 5161, 5161, 0);
    failures += state_ddr != 20644000;
    assert(nt_release(NULL, &second) == 0);
    assert(nt_release(NULL, &first) == 0);
    expect_status("last TX writer closes", 0, 0, 0);

    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    vote(&first, "0x02\n");
    vote(&first, "0x3204\n");
    expect_status("one FD interleaves TX, RX and UFS", 5161, 5161, 0);
    vote(&first, "-0x2\n");
    expect_status("unsupported negative value preserves the existing sample", 5161, 5161, 0);
    vote(&first, "0x01\n");
    expect_status("one FD quiet TX retires its sample", 0, 0, 0);
    assert(cpu[3] == 902400);
    assert(nt_release(NULL, &first) == 0);

    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x141\n");
    assert(nt_open(NULL, &third) == 0);
    vote(&third, "0x02\n");
    unsigned int calls = provider_calls;
    assert(nt_release(NULL, &first) == 0);
    expect_status("TX close keeps surviving TX", 1017, 1017, 0);
    assert(provider_calls == calls + 1);
    assert(nt_release(NULL, &third) == 0);
    expect_status("closing RX keeps surviving TX", 1017, 1017, 0);
    assert(nt_release(NULL, &second) == 0);

    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x02\n");
    provider_error = -EIO;
    calls = provider_calls;
    vote(&first, "0x0\n");
    expect_status("ICC rejects mixed FD zero release", 0, 5161, -EIO);
    expect_rollback(20644000, calls + 2);
    calls = provider_calls;
    vote(&first, "0x0\n");
    assert(nt_release(NULL, &first) == 0);
    if (provider_calls != calls) {
        printf("mixed quiet samples repeated the rejected request\n");
        ++failures;
    }
    assert(nt_release(NULL, &second) == 0);

    devices[1].tables = &rx_ddr; /* Model a configured RX floor without changing A52s tables. */
    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x142\n");
    calls = provider_calls;
    assert(nt_release(NULL, &first) == 0);
    expect_status("TX close keeps configured RX", 777, 777, 0);
    assert(provider_calls == calls + 1);
    argos_block_enable("WIFI RX", true);
    expect_status("blocking RX invalidates open samples", 0, 0, 0);
    vote(&second, "0x152\n");
    argos_block_enable("WIFI RX", false);
    assert(nt_open(NULL, &first) == 0);
    assert(nt_release(NULL, &first) == 0);
    expect_status("unblocking RX requires a new sample", 0, 0, 0);
    vote(&second, "0x152\n");
    expect_status("fresh RX sample after unblock", 777, 777, 0);
    assert(nt_release(NULL, &second) == 0);

    devices[3].tables = &ufs_ddr; /* Independently owned non-Wi-Fi floor. */
    assert(nt_open(NULL, &first) == 0);
    vote(&first, "0xc81\n");
    assert(nt_open(NULL, &second) == 0);
    vote(&second, "0x3204\n");
    assert(nt_release(NULL, &first) == 0);
    expect_status("TX close keeps the unrelated UFS floor", 888, 888, 0);
    assert(cpu[3] == 902400);
    assert(nt_release(NULL, &second) == 0);
    expect_status("last close releases unrelated UFS", 0, 0, 0);
    pthread_t writer;
    assert(nt_open(NULL, &first) == 0);
    calls = provider_calls;
    assert(pthread_barrier_init(&before_stop, NULL, 2) == 0);
    assert(pthread_barrier_init(&after_stop, NULL, 2) == 0);
    assert(pthread_create(&writer, NULL, write_during_stop, &first) == 0);
    pthread_barrier_wait(&before_stop);
    argos_reboot_notifier(NULL, SYS_RESTART, NULL);
    pthread_barrier_wait(&after_stop);
    assert(pthread_join(writer, NULL) == 0);
    printf("reboot race: requested=%d accepted=%d peak=%u\n",
           pdata.boost_max[BOOST_DDR], ddr_accepted_mhz, state_ddr);
    fflush(stdout);
    expect_status("no new DDR increase after reboot notifier", 0, 0, 0);
    assert(provider_calls == calls);
    assert(pthread_barrier_destroy(&before_stop) == 0);
    assert(pthread_barrier_destroy(&after_stop) == 0);
    assert(nt_release(NULL, &first) == 0);
    argos_stopped = false; /* Next table is an independent boot. */

    printf("mixed controls: owner retirement, survivors, stock interleaving, ICC error, block/unblock, UFS and reboot ordering passed\n");
    argos_remove(&pdev);
    assert(!path_argos_bw && list_empty(&nt_reqs));
    for (size_t i = 0; i < sizeof(devices) / sizeof(*devices); ++i)
        assert(pthread_mutex_destroy(&devices[i].level_mutex.gate) == 0);
}

/* Suspend with a live vote: the path has no tag (0), so the provider sends the same value for awake and sleep. */
static void suspend_buckets(void) {
    struct qcom_icc_node data = { 0 };
    struct rpmh_node node = { .data = &data, .provider = &rpmh_provider };
    const u32 votes[] = { 20644000, 4068000, 0 }; /* live, first write after resume, quiet */

    for (size_t v = 0; v < 3; ++v) {
        u32 avg = 0, peak = 0;
        qcom_icc_pre_aggregate(&node);
        assert(!qcom_icc_aggregate(&node, 0, 0, votes[v], &avg, &peak));
        /* Yupik votes with these three; 6.12 has two more for chips with power states. */
        for (size_t i = QCOM_ICC_BUCKET_AMC; i <= QCOM_ICC_BUCKET_SLEEP; ++i)
            failures += data.max_peak[i] != votes[v] || data.sum_avg[i];
        printf("suspend buckets: awake %u sleep %u (expected %u)\n", (u32)data.max_peak[QCOM_ICC_BUCKET_AMC],
               (u32)data.max_peak[QCOM_ICC_BUCKET_SLEEP], votes[v]);
    }
}

int main(int argc, char **argv) {
    assert(argc == 2);
    suspend_buckets();
    icc_path.num_nodes = 2;
    for (size_t i = 0; i < icc_path.num_nodes; ++i) {
        nodes[i].path = &icc_path;
        nodes[i].index = i;
        icc_path.reqs[i].node = &nodes[i];
    }
    if (strcmp(argv[1], "dt")) {
        puts("Built-in table");
        exercise(built_in_table);
        mixed_writers(built_in_table);
    }
    if (strcmp(argv[1], "builtin")) {
        puts("Board DT table");
        exercise(dt_table);
        mixed_writers(dt_table);
    }
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
"""

fixtures = []
for name, values in zip(("built_in_table", "dt_table"), tables):
    rows = (", ".join(values[i:i + 10]) for i in (0, 10))
    table = ", ".join("{ { " + row + " } }" for row in rows)
    fixtures.append(f"static const struct boost_table {name}[] = {{ {table} }};")

request_declaration = re.search(r"^struct nt_req \{.*?^\};", source, re.M | re.S)[0]
wifi_directions = re.search(r"^enum wifi_ddr_direction \{.*?^\};", source, re.M | re.S)

# qcom_icc_aggregate() of the board provider with the few types that it needs.
icc_ids = next((p for p in (args.icc_core.parents[2] / "include/dt-bindings/interconnect/qcom,icc.h",
                            args.soc_repo / "../kernel/include/dt-bindings/interconnect/qcom,icc.h") if p.is_file()), None)
if not icc_ids:
    parser.error("dt-bindings/interconnect/qcom,icc.h is missing next to the ICC core")
rpmh = soc_text("drivers/interconnect/qcom/icc-rpmh.c")
buckets = "\n".join(re.findall(r"^#define QCOM_ICC_\w+(?:[ \t]+(?:[^\\\n]|\\\n)+)$", icc_ids.read_text(), re.M))
rpmh_types = r"""
#define BIT(n) (1U << (n))
#define max_t(type, a, b) ((type)(a) > (type)(b) ? (type)(a) : (type)(b))
#define to_qcom_provider(p) (p)
#define qcom_icc_bcm_voter_add(voter, bcm) ((void)(voter), (void)(bcm))
""" + buckets + r"""
#ifndef QCOM_ICC_TAG_PERF_MODE
#define QCOM_ICC_TAG_PERF_MODE (1U << 31)
#endif
struct qcom_icc_bcm { unsigned int voter_idx; };
struct qcom_icc_node { u64 sum_avg[QCOM_ICC_NUM_BUCKETS], max_peak[QCOM_ICC_NUM_BUCKETS];
    bool perf_mode[QCOM_ICC_NUM_BUCKETS]; size_t num_bcms; struct qcom_icc_bcm *bcms[1]; };
static struct icc_provider { void *voters[1]; } rpmh_provider;
#define qcom_icc_provider icc_provider
struct rpmh_node { void *data; struct icc_provider *provider; u32 init_avg, init_peak; };
#define icc_node rpmh_node
"""

with tempfile.TemporaryDirectory(prefix="argos-ddr-") as directory:
    cfile = Path(directory) / "vote.c"
    cfile.write_text("\n".join([
        *macro_source, wifi_directions[0] if wifi_directions else "",
        bindings.replace("NT_REQ_DECLARATION", request_declaration),
        extract("icc_set_bw", args.icc_core.read_text()),
        rpmh_types, extract("qcom_icc_pre_aggregate", rpmh), extract("qcom_icc_aggregate", rpmh), "#undef icc_node",
        *(extract(name) for name in names), *fixtures, checks,
    ]))
    executable = Path(directory) / "vote"
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-O2", "-pthread", "-Wall", "-Wextra",
                    "-Werror", "-Wno-unused-parameter", "-o", executable, cfile], check=True)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(subprocess.run([executable, args.table]).returncode)
