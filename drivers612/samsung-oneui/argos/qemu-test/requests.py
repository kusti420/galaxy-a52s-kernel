#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the real request and boost callbacks with host substitutes for kernel services."""
import os
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'sec_argos.c').read_text()


def section(start, end):
    assert source.count(start) == 1, start
    a = source.index(start)
    return source[a:source.index(end, a)]


host = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef int32_t s32;
typedef uint64_t u64;
struct inode;
struct file { void *private_data; };
struct blocking_notifier_head { void *head; };
struct list_head { struct list_head *next, *prev; };
#define LIST_HEAD(n) struct list_head n = { &n, &n }
#define list_empty(h) ((h)->next == (h))
#define list_for_each_entry(r,h,e) \
    for (r = (void *)(h)->next; &r->e != h; r = (void *)r->e.next)
static void list_add_tail(struct list_head *e, struct list_head *h) {
    e->next = h; e->prev = h->prev; h->prev->next = e; h->prev = e;
}
static void list_del(struct list_head *e) {
    e->prev->next = e->next; e->next->prev = e->prev;
}
struct mutex { int held; };
#define DEFINE_MUTEX(n) struct mutex n
#define mutex_lock(m) assert(!(m)->held++)
#define mutex_trylock(m) (!(m)->held && ++(m)->held)
#define mutex_unlock(m) assert((m)->held-- == 1)
#define lockdep_assert_held(m) assert((m)->held == 1)
#define DEFINE_SPINLOCK(n) DEFINE_MUTEX(n)
#define spin_lock mutex_lock
#define spin_unlock mutex_unlock
#define kzalloc(n,gfp) calloc(1,n)
#define kfree free
#define __user
#define copy_from_user(d,s,n) (memcpy(d,s,n), 0)
#define min(a,b) ((a)<(b)?(a):(b))
#define kstrtoint(s,b,p) (-EINVAL)
#define argos_info(...)
#define pr_debug(...)
#define READ_ONCE(v) (v)
#define blocking_notifier_call_chain(...)
#define NOTIFY_OK 0
#define NOTIFY_BAD 1
static int cpu = -1, ddr, fails;
static void argos_set_cpu(int n) { cpu = n; }
static void argos_set_ddr(int n) { ddr = n; }
#define argos_task_affinity_apply(i,v) ((void)(v))
#define argos_irq_affinity_apply(i,v) ((void)(v))
"""
host += section('#define TYPE_SHIFT ', 'static int argos_find_index')
host += section('static int argos_hmpboost_apply(', 'static void argos_set_cpu(')
host += section('static int argos_wifi_direction(', 'void argos_block_enable(')
host += section('static void argos_release_all(', 'static int argos_reboot_notifier(')
host += section('static int argos_level(', 'static ssize_t nt_read(')
host += section('static ssize_t nt_write(', 'static const struct file_operations nt_fops')
host += r"""
static void put(struct file *fd, s32 value) {
    assert(nt_write(fd, (const char *)&value, sizeof(value), NULL) == sizeof(value));
}
static void expect(const char *event, s32 target, int wifi, int ufs, int floor, int bus) {
    struct argos *devices = argos_pdata->devices;
    printf("%s target=%d wifi=%d ufs=%d cpu=%d ddr=%d\n",
           event, nt_target, devices[0].prev_level, devices[3].prev_level, cpu, ddr);
    if (nt_target != target || devices[0].prev_level != wifi || devices[3].prev_level != ufs ||
        cpu != floor || ddr != bus || devices[0].hmpboost_enable != (wifi == 1))
        fails++;
}
int main(void) {
    enum { N = sizeof(argos_a52sxq)/sizeof(*argos_a52sxq),
           LOW = (20 << 4) | 1, HIGH = (200 << 4) | 1, UFS = (800 << 4) | 4 };
    struct argos devices[N] = {};
    int votes[BOOST_MAX][N] = {};
    struct argos_platform_data data = { .devices = devices, .ndevice = N,
        .boost_list = {votes[0],votes[1]}, .boost_max = {-1,0} };
    struct file a, b;
    argos_pdata = &data;
    for (int i = 0; i < N; i++) {
        devices[i].desc = argos_a52sxq[i].label;
        devices[i].tables = argos_a52sxq[i].tables;
        devices[i].ntables = argos_a52sxq[i].ntables;
        devices[i].prev_level = votes[0][i] = -1;
    }
    assert(!nt_open(NULL,&a) && !nt_open(NULL,&b));
    put(&b,HIGH);
    expect("active",HIGH,1,-1,2131200,5161);
    nt_release(NULL,&b);
    expect("idle peer",0,-1,-1,-1,0);
    put(&a,HIGH);
    put(&a,-1);
    expect("reset",0,-1,-1,-1,0);
    put(&a,HIGH);
    put(&a,UFS);
    expect("two labels",UFS,1,0,2131200,5161);
    put(&a,1);
    expect("wifi idle",1,-1,0,902400,0);
    put(&a,HIGH);
    put(&a,0);
    expect("zero",0,-1,-1,-1,0);
    nt_release(NULL,&a);
    assert(!nt_open(NULL,&a));
    put(&a,LOW);
    assert(!nt_open(NULL,&b));
    put(&b,HIGH);
    put(&b,-1);
    expect("reset fallback",LOW,0,-1,576000,1017);
    put(&b,HIGH);
    nt_release(NULL,&b);
    expect("fallback",LOW,0,-1,576000,1017);
    assert(!nt_open(NULL,&b));
    nt_release(NULL,&b);
    expect("idle peer closes",LOW,0,-1,576000,1017);
    nt_release(NULL,&a);
    expect("final close",0,-1,-1,-1,0);
    assert(list_empty(&nt_reqs));
    return fails;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'requests'
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O2', '-x', 'c', '-', '-o', exe],
                   input=host, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
