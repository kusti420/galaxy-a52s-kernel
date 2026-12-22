#!/bin/sh
# SPDX-License-Identifier: GPL-2.0
# Exercise the driver's actual mode read with deterministic clock and logger.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/test.c" <<'C'
#include <assert.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

struct device;
struct device_attribute;
enum { HZ = 1000, PAGE_SIZE = 4096, MSG_SSC_CORE, MSG_TYPE_DUMPSTATE };
static int pid, step, ack, polls, requests, warnings, terminal, first;
static unsigned long jiffies;
#define time_after(a,b) ((long)((b)-(a)) < 0)

static void msleep(int ms)
{
    assert(ms == 25 && polls < 402);
    jiffies += step;
    if (++polls == ack)
        pid = 0;
}

static void adsp_unicast(int32_t *p, size_t len, int msg, int arg, int type)
{
    assert(*p == 1 && len == sizeof(*p) && msg == MSG_SSC_CORE);
    assert(arg == 0 && type == MSG_TYPE_DUMPSTATE);
    requests++;
}

static void pr_info(const char *fmt, ...)
{
    if (strstr(fmt, "Timeout")) {
        if (!warnings++)
            first = polls;
    } else if (strstr(fmt, "pid %d")) {
        terminal++;
    }
}
C
sed -n '/^static ssize_t mode_show(/,/^}/p' ssc_core.c >> "$tmp/test.c"
cat >> "$tmp/test.c" <<'C'
static int check(int interval, int clear_poll, int expected_polls,
                 int warn_poll, int failed)
{
    char buf[PAGE_SIZE];
    step = interval;
    ack = clear_poll;
    pid = ack ? 42 : 0;
    polls = requests = warnings = terminal = first = 0;
    assert(mode_show(NULL, NULL, buf) == 2);
    printf("step=%d ack=%d polls=%d warnings=%d first=%d terminal=%d result=%s",
           step, ack, polls, warnings, first, terminal, buf);
    return requests != !!ack || polls != expected_polls || first != warn_poll ||
           warnings != !!warn_poll || terminal != failed ||
           strcmp(buf, failed ? "1\n" : "0\n");
}

int main(void)
{
    int bad = 0;
    bad += check(25, 0, 0, 0, 0);
    bad += check(25, 1, 1, 0, 0);
    bad += check(25, 80, 80, 0, 0);
    bad += check(25, 120, 120, 81, 0);
    bad += check(25, 400, 400, 81, 0);
    bad += check(25, -1, 401, 81, 1);
    jiffies = ULONG_MAX - 1000;
    bad += check(28, -1, 358, 72, 1);
    bad += check(30, -1, 334, 67, 1);
    printf("%d failed of 8\n", bad);
    return bad != 0;
}
C
cc -std=c11 -Wall -Werror "$tmp/test.c" -o "$tmp/test"
"$tmp/test"
