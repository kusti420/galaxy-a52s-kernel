#!/bin/bash
# SPDX-License-Identifier: GPL-2.0
# Replay the production decoder up to the boost-vote boundary on a Linux host.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
{
cat <<'C'
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
struct input_value { unsigned short type, code; int value; };
#define pr_booster(...) ((void)0)
C
sed -n '/^#define TYPE_BITS/,/^\/\* CONFIG_SEC_INPUT_BOOSTER_QC/{ /^\/\*/!p; }' input_booster.h
cat <<'C'
static int evdev_mt_slot, evdev_mt_event[MAX_DEVICE_TYPE_NUM];
static struct { int device, id, on; } votes[16];
static unsigned count;
static void trigger_input_booster(int device, int id, int on)
{
	if (count >= 16) abort();
	votes[count++] = (typeof(votes[0])){ device, id, on };
}
C
sed -n '/^static unsigned int create_uniq_id(/,/^static void input_booster(/p' input_booster.c
sed -n '/^static void input_booster(/,/^}$/ { /^static void input_booster(/!p; }' input_booster.c
cat <<'C'
#define SCAN { EV_MSC, MSC_SCAN, 1 }
#define PAIR(code, on) SCAN, { EV_KEY, code, on }
#define PACKET(...) do { \
	struct input_value p[] = { __VA_ARGS__, { EV_SYN, SYN_REPORT, 0 }, {}, {}, {} }; \
	input_booster(p, sizeof(p) / sizeof(*p) - 3); \
} while (0)
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s failed (%u votes)\n", \
	__LINE__, #expr, count); exit(1); } } while (0)
static void matched(int device, int a, int b, int grouped_down, int grouped_up)
{
	count = 0;
	if (grouped_down)
		PACKET(PAIR(a, 1), PAIR(b, 1));
	else {
		PACKET(PAIR(a, 1));
		PACKET(PAIR(b, 1));
	}
	if (grouped_up)
		PACKET(PAIR(a, 0), PAIR(b, 0));
	else {
		PACKET(PAIR(a, 0));
		PACKET(PAIR(b, 0));
	}
	CHECK(count == 4);
	CHECK(votes[0].id != votes[1].id);
	for (int i = 0; i < 2; i++) {
		CHECK(votes[i].device == device && votes[i+2].device == device);
		CHECK(votes[i].on && !votes[i+2].on);
		CHECK(votes[i].id == votes[i+2].id);
	}
}
int main(void)
{
	for (int i = 0; i < 4; i++) {
		matched(KEYBOARD, KEY_A, KEY_B, i & 1, i & 2);
		matched(MOUSE, BTN_LEFT, BTN_RIGHT, i & 1, i & 2);
	}
	count = 0;
	PACKET(SCAN);
	PACKET(SCAN, {EV_REL, REL_X, 1});
	CHECK(count == 0);
	PACKET(SCAN, PAIR(BTN_MIDDLE, 1), {EV_KEY, KEY_POWER, 1},
	       {EV_ABS, ABS_MT_TRACKING_ID, 32});
	CHECK(count == 3 && votes[0].device == MOUSE &&
	      votes[1].device == KEY && votes[2].device == TOUCH);
	puts("PASS: keyboard/mouse grouping, incomplete scans, power and touch");
}
C
} > "$tmp/test.c"
cc -std=gnu11 -Wall -Werror "$tmp/test.c" -o "$tmp/test"
"$tmp/test"
