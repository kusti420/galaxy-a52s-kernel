#!/bin/bash
# SPDX-License-Identifier: GPL-2.0
# Host regression for the actual diskios reader on 64-bit kernels.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
{
cat <<'C'
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
_Static_assert(sizeof(unsigned long) == 8 && sizeof(unsigned int) == 4, "LP64 required");
enum { STAT_READ, STAT_WRITE, STAT_DISCARD };
struct kobject;
struct kobj_attribute;
struct timespec64 { long tv_sec; };
struct block_device { unsigned long ios[3], sectors[3], io_ticks; };
struct gendisk { struct block_device *part0; };
static struct block_device hd0;
static struct gendisk disk0 = { &hd0 };
static struct gendisk *present = &disk0;
static long uptime;
#define mutex_lock(lock) ((void)0)
#define mutex_unlock(lock) ((void)0)
#define get_internal_gendisk() present
#define part_stat_read(hd, field) ((hd)->field)
#define ktime_get_boottime_ts64(t) ((t)->tv_sec = uptime)
/* 6.12 kernel/time/time.c for divisors of 1000, including shipped HZ=250. */
#define jiffies_to_msecs(j) ((unsigned int)((1000 / HZ) * (j)))
C
sed -n '/^struct accumulated_stats {/,/^};/p' blk_sec_stats.c
echo 'static struct accumulated_stats old, new;'
sed -n '/^#define UNSIGNED_DIFF/,/^}/p' blk_sec_stats.c
cat <<'C'
static int check(unsigned long ticks, unsigned long seconds, long elapsed)
{
	char actual[1024], expected[1024];
	hd0.io_ticks = ticks;
	uptime += elapsed;
	for (int i = 0; i < 3; i++) {
		hd0.ios[i] += i + 1;
		hd0.sectors[i] += (i + 4) * 2;
	}
	int n = sprintf(expected, "\"ReadC\":\"1\",\"ReadKB\":\"4\","
			"\"WriteC\":\"2\",\"WriteKB\":\"5\","
			"\"DiscardC\":\"3\",\"DiscardKB\":\"6\","
			"\"IOT\":\"%lu\",\"Hours\":\"%ld\"\n", seconds, (elapsed + 1800) / 3600);
	if (diskios_show(NULL, NULL, actual) != n || strcmp(actual, expected)) {
		fprintf(stderr, "HZ=%d ticks=%lu expected %sactual %s", HZ, ticks, expected, actual);
		return 1;
	}
	return 0;
}
int main(void)
{
	if (check(10 * HZ, 10, 10) || check(11 * HZ, 1, 1))
		return 1;
	printf("HZ=%d 10 -> 11 control passed\n", HZ);
	present = NULL;
	if (diskios_show(NULL, NULL, NULL) != -ENODEV)
		return 1;
	present = &disk0;
	unsigned long edge = 4294967UL * HZ;
	return check(edge, 4294967 - 11, 4294967 - 11) ||
		check(edge + HZ, 1, 1) ||
		check(edge + HZ, 0, 0) ||
		check(edge + 2 * HZ - 1, 0, 1) ||
		check(edge + 2 * HZ, 1, 1) ||
		check(9000000UL * HZ, 9000000 - 4294969, 9000000 - 4294969);
}
C
} > "$tmp/test.c"
for hz in 250 100 1000; do
    "${CC:-cc}" -std=c11 -Wall -Werror -DHZ="$hz" "$tmp/test.c" -o "$tmp/test"
    "$tmp/test"
    echo "HZ=$hz all diskios checks passed"
done
