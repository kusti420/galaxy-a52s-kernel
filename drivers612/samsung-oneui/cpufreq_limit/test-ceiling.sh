#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Exercise the driver's stores and decision code with in-memory QoS requests.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
{
cat <<'C'
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include "cpufreq_limit.h"
typedef unsigned long long u64;
typedef long long ktime_t;
static ktime_t now = 1;
struct freq_qos_request { int value; };
struct kobject;
struct kobj_attribute;
#define FREQ_QOS_MIN_DEFAULT_VALUE 0
#define FREQ_QOS_MAX_DEFAULT_VALUE INT_MAX
#define DEFINE_MUTEX(name) int name __attribute__((unused))
#define mutex_lock(m) ((void)0)
#define mutex_unlock(m) ((void)0)
#define pr_debug(...) ((void)0)
#define pr_err(...) ((void)0)
#define ktime_get() now
#define ktime_to_ms(t) (t)
#define kstrtoint(s, base, p) (sscanf(s, "%d", p) == 1 ? 0 : -1)
#define scnprintf snprintf
#define MAX_BUF_SIZE 4096
#define freq_qos_request_active(req) true
#define freq_qos_update_request(req, v) ((req)->value = (v))
#define cflm_update_current_freq() ((void)0)
#define cflm_update_boost() ((void)0)
C
sed -n '/^#define CFLM_MIN/,/^static unsigned int cl_cpu/{ /^static unsigned int cl_cpu/!p; }
 /^static void cflm_qos_update(/,/^}/p
 /^static void cflm_update_current_freq(/,/^static ssize_t cpufreq_table_show(/{
   /^static void cflm_update_current_freq(/,/^}/d
   /^static ssize_t cpufreq_table_show(/!p
 }
 /^static ssize_t cpufreq_max_limit_show(/,/^static ssize_t limit_stat_show(/{
   /^static ssize_t limit_stat_show(/!p
 }
 /^int set_freq_limit(/,/^}/p' cpufreq_limit.c
cat <<'C'
enum event { USER, TOUCH, CAP, OVER };
static int floor_khz[2], cap, over, checks;
static void step(enum event event, int value)
{
	char buf[MAX_BUF_SIZE];
	int n = sprintf(buf, "%d", value);
	now++;
	switch (event) {
	case USER:
		assert(cpufreq_min_limit_store(NULL, NULL, buf, n) == n);
		cpufreq_min_limit_show(NULL, NULL, buf);
		if (value) floor_khz[0] = value;
		break;
	case TOUCH:
		assert(!set_freq_limit(CFLM_TOUCH, value));
		if (value) floor_khz[1] = value;
		break;
	case CAP:
		assert(cpufreq_max_limit_store(NULL, NULL, buf, n) == n);
		cpufreq_max_limit_show(NULL, NULL, buf);
		if (value) cap = value;
		break;
	case OVER:
		assert(over_limit_store(NULL, NULL, buf, n) == n);
		over_limit_show(NULL, NULL, buf);
		over = value;
		break;
	}
	if (event != TOUCH)
		assert(strtol(buf, NULL, 10) == value);
	if (!cflm_ready) return;
	int effective = cap;
	if (cap > 0 && over > cap && (floor_khz[0] > 902400 || floor_khz[1] > 902400))
		effective = over;
	int silver = INT_MAX, gold = INT_MAX, prime = INT_MAX;
	if (effective > 0) {
		silver = effective >= 902400 ? 1804800 : 2 * effective;
		gold = effective == 902400 ? 691200 : effective < 1056000 ? 300000 :
			effective > 2208000 ? 2208000 : effective;
		prime = effective < 1056000 ? 825600 : effective > 2400000 ? 2400000 : effective;
	}
	if (max_req[CL_P][0].value != prime || max_req[CL_G][0].value != gold ||
	    max_req[CL_S][0].value != silver) {
		fprintf(stderr, "user=%d touch=%d cap=%d over=%d expected %d/%d/%d got %d/%d/%d\n",
			floor_khz[0], floor_khz[1], cap, over, silver, gold, prime,
			max_req[0][0].value, max_req[1][0].value, max_req[2][0].value);
		exit(1);
	}
	assert(freq_input[0].max == cap);
	for (int i = 0; i < 2; i++) {
		assert(freq_input[i].min == floor_khz[i]);
		int f = floor_khz[i];
		assert(min_req[CL_S][i].value == (f <= 0 ? 0 : f > 902400 ? 1152000 : 2 * f));
		assert(min_req[CL_G][i].value == (f <= 0 ? 0 : f > 902400 ? f : 300000));
		assert(min_req[CL_P][i].value == (f <= 0 ? 0 : f > 902400 ? f : 825600));
		assert(!!freq_input[i].last_over_limit_time ==
		       (floor_khz[i] > 902400 && cap > 0 && over >= cap));
	}
	for (int i = 1; i < CFLM_MAX_ITEM; i++)
		for (int cl = 0; cl < NUM_CL; cl++)
			assert(max_req[cl][i].value == 1111111);
	checks++;
}
int main(void)
{
	param.s_fmax = 1804800;
	param.g_fmin = 300000;
	param.g_fmax = 2208000;
	param.p_fmin = 825600;
	param.p_fmax = param.big_max_freq = 2400000;
	param.ltl_min_freq = 150000;
	param.ltl_max_freq = 902400;
	param.big_min_freq = 1056000;
	for (int cl = 0; cl < NUM_CL; cl++)
		for (int i = 0; i < CFLM_MAX_ITEM; i++)
			max_req[cl][i].value = i ? 1111111 : INT_MAX;
	cflm_ready = true;
	step(OVER, 1516800); step(CAP, 1056000);
	step(USER, 1324800); step(USER, -1); step(USER, 825600);
	puts("release control passed");
	fflush(stdout);
	step(USER, 1324800); step(USER, 825600);
	step(TOUCH, 1324800); step(USER, 1324800); step(USER, 825600);
	step(TOUCH, 902400);
	assert(!set_freq_limit(CFLM_FINGER, 1324800));
	assert(!set_freq_limit(CFLM_ARGOS, 1324800));
	step(USER, 825600);
	cflm_ready = false;
	step(TOUCH, 1324800); step(CAP, 825600);
	cflm_ready = true;
	int j;
C
sed -n '/replay what was written/,/goto out;/{ /goto out;/!p; }' cpufreq_limit.c
cat <<'C'
	assert(max_req[CL_P][0].value == 1516800);
	step(TOUCH, 0);
	step(CAP, 0); step(OVER, 0);
	const int floors[] = {-1, 150000, 825600, 902400, 1056000, 1324800};
	const int caps[] = {-1, 825600, 902400, 1056000, 1516800, 2400000, 2500000};
	const int limits[] = {-1, 0, 902400, 1324800, 1516800, 2500000};
#define EACH(x, array) for (unsigned int x = 0; x < sizeof(array) / sizeof(*array); x++)
	EACH(a, floors) EACH(b, floors) EACH(c, caps) EACH(d, limits) {
		step(USER, floors[a]); step(TOUCH, floors[b]);
		step(CAP, caps[c]); step(OVER, limits[d]);
		step(USER, 1324800); step(USER, floors[a]);
		step(TOUCH, 1324800); step(TOUCH, floors[b]);
	}
	printf("%d transitions passed\n", checks);
}
C
} > "$tmp/test.c"
"${CC:-cc}" -std=c11 -Wall -Werror -I. "$tmp/test.c" -o "$tmp/test"
ulimit -c 0
"$tmp/test"
