#!/bin/bash
# SPDX-License-Identifier: GPL-2.0
# Run actual handler, worker, decoder and close paths. Queue execution is manual.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
{
cat <<'C'
#include <linux/input.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stddef.h>
struct input_value { unsigned short type, code; int value; };
struct input_mt_slot { int id; };
struct input_mt { int num_slots; struct input_mt_slot slots[4]; };
struct input_dev { struct input_mt *mt; unsigned users; };
struct input_handle { struct input_dev *dev; void *private; };
struct work_struct { int unused; };
struct delayed_work { struct work_struct work; };
#define input_mt_is_active(slot) ((slot)->id >= 0)
#define pr_booster(...) ((void)0)
#define DEFINE_SPINLOCK(l) int l __attribute__((unused))
#define spin_lock_irqsave(l,f) ((f)=0)
#define spin_unlock_irqrestore(l,f) ((void)(f))
#define mutex_lock(l) ((void)0)
#define mutex_unlock(l) ((void)0)
#define DECLARE_WORK(name,fn) int name __attribute__((unused))
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
#define to_delayed_work(p) container_of(p, struct delayed_work, work)
#define READ_ONCE(v) (v)
#define HZ 100
#define queue_delayed_work(q,w,d) ((void)(d))
#define queue_work(q,w) (queued = true)
#define cancel_delayed_work_sync(w) ((void)0)
#define input_close_device(h) ((void)0)
#define input_unregister_handle(h) ((void)0)
#define input_open_device(h) 0
#define kfree(p) free(p)
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "%s:%d: %s failed (touch %u/%u multi %u/%u)\n", \
	argv[1], __LINE__, #c, on[TOUCH], off[TOUCH], on[MULTI_TOUCH], off[MULTI_TOUCH]); exit(1); } } while (0)
C
sed -n '/^#define MAX_MULTI_TOUCH_EVENTS/,/^\/\* CONFIG_SEC_INPUT_BOOSTER_QC/{ /^\/\*/!p; }' input_booster.h
cat <<'C'
static bool ib_dying, queued;
static int evdev_mt_slot, evdev_mt_event[MAX_DEVICE_TYPE_NUM];
static unsigned on[MAX_DEVICE_TYPE_NUM], off[MAX_DEVICE_TYPE_NUM];
static void trigger_input_booster(int device, int id, int enable)
{
	(enable ? on : off)[device]++;
}
C
sed -n '/^static unsigned int create_uniq_id(/,/^static int sec_input_boost_connect(/{ /^static int sec_input_boost_connect(/!p; }
	/^static void sec_input_boost_disconnect(/,/^}$/p' input_booster.c
cat <<'C'
static void drain(void)
{
	if (queued) {
		queued = false;
		ib_evt_workfn(NULL);
	}
}
static struct ib_handle *open_handle(struct input_dev *dev)
{
	struct ib_handle *ih = calloc(1, sizeof(*ih));
	ih->handle.dev = dev;
	ih->handle.private = ih;
	ih->opened = true;
	dev->mt->num_slots = 4;
	for (int i = 0; i < 4; i++) dev->mt->slots[i].id = -1;
	return ih;
}
static void contact(struct ib_handle *ih, int slot, int id, bool big)
{
	struct input_value v[MAX_EVENTS+1] = {
		{EV_ABS, ABS_MT_SLOT, slot}, {EV_ABS, ABS_MT_TRACKING_ID, id},
		{EV_SYN, SYN_REPORT, 0} };
	unsigned n = big ? MAX_EVENTS+1 : 3;
	if (ih->handle.dev->mt) ih->handle.dev->mt->slots[slot].id = id;
	if (sec_input_boost_events(&ih->handle, v, n) != n) abort();
}
int main(int argc, char **argv)
{
	struct input_mt m[2] = {};
	struct input_dev d[] = { { m, 2 }, { m+1, 2 } };
	struct ib_handle *a = open_handle(d), *b = open_handle(d+1);
	ib_ring = calloc(IB_RING_SIZE, sizeof(*ib_ring));
	if (!strcmp(argv[1], "legacy")) d->mt = NULL;
	contact(a, 0, 3, !strcmp(argv[1], "misseddown"));
	if (strcmp(argv[1], "queued") && strcmp(argv[1], "handoff")) drain();
	if (!strcmp(argv[1], "double") || !strcmp(argv[1], "two")) {
		contact(a, 2, 4, false);
		drain();
		CHECK(on[TOUCH] == 1 && on[MULTI_TOUCH] == 1);
		if (!strcmp(argv[1], "two")) {
			contact(a, 0, -1, false);
			contact(a, 2, -1, false);
		}
	} else if (!strcmp(argv[1], "third")) {
		contact(a, 2, 4, false);
		contact(a, 3, 5, false);
		contact(a, 2, -1, false);
		drain();
		CHECK(on[MULTI_TOUCH] == 1 && off[MULTI_TOUCH] == 0);
		contact(a, 3, -1, false);
		drain();
		CHECK(off[MULTI_TOUCH] == 1 && off[TOUCH] == 0);
	} else if (!strcmp(argv[1], "misseddown")) {
		CHECK(ib_ring_drops == 1 && on[TOUCH] == 1);
		contact(a, 0, -1, false);
	} else if (!strcmp(argv[1], "legacy")) {
		contact(a, 0, -1, true);
		drain();
		CHECK(off[TOUCH] == 1);
	} else if (!strcmp(argv[1], "full")) {
		struct input_value v[] = {{EV_KEY, KEY_VOLUMEUP, 1}, {EV_SYN, 0, 0}};
		for (int i=0; i<IB_RING_SIZE; i++) sec_input_boost_events(&a->handle, v, 2);
		contact(a, 0, -1, false);
		drain();
		CHECK(ib_ring_drops == 1 && off[TOUCH] == 1);
	} else if (!strcmp(argv[1], "large")) {
		contact(a, 0, -1, true);
		drain();
		CHECK(ib_ring_drops == 1 && off[TOUCH] == 1);
	} else if (!strcmp(argv[1], "replace")) {
		contact(a, 0, 7, false);
		contact(a, 0, -1, false);
		drain();
		CHECK(!on[MULTI_TOUCH] && off[TOUCH] == 1);
	} else if (!strcmp(argv[1], "close")) {
		d->users = 1;
		ib_handle_poll(&a->poll.work);
		drain();
		CHECK(!a->opened && off[TOUCH] == 1);
	} else if (!strcmp(argv[1], "reopen")) {
		d->users = 1;
		ib_handle_poll(&a->poll.work);
		d->users = 2;
		ib_handle_poll(&a->poll.work);
		contact(a, 0, 5, false);
		drain();
		CHECK(a->opened && on[TOUCH] == 2 && off[TOUCH] == 1 && !on[MULTI_TOUCH]);
	} else if (!strcmp(argv[1], "other")) {
		contact(b, 2, 5, false);
		drain();
		CHECK(!on[MULTI_TOUCH]);
	} else if (!strcmp(argv[1], "balanced")) {
		contact(a, 0, -1, false);
	}
	sec_input_boost_disconnect(&a->handle);
	if (!strcmp(argv[1], "handoff")) {
		contact(b, 1, 5, false);
		drain();
		CHECK(on[TOUCH] == 2 && off[TOUCH] == 1 && !on[MULTI_TOUCH]);
		contact(b, 1, -1, false);
	}
	if (!strcmp(argv[1], "other")) {
		drain();
		CHECK(!off[TOUCH]);
		contact(b, 2, -1, false);
	}
	drain();
	unsigned t = on[TOUCH], mt = on[MULTI_TOUCH];
	for (int i=0; i<100; i++) {
		contact(b, 1, i, false);
		contact(b, 1, -1, false);
		drain();
	}
	CHECK(on[TOUCH] == t+100 && on[MULTI_TOUCH] == mt);
	CHECK(t == 1 + (!strcmp(argv[1], "handoff") || !strcmp(argv[1], "reopen")));
	CHECK(on[TOUCH] == off[TOUCH] && on[MULTI_TOUCH] == off[MULTI_TOUCH]);
	sec_input_boost_disconnect(&b->handle);
	drain();
	free(ib_ring);
	printf("PASS %s\n", argv[1]);
}
C
} >"$tmp/test.c"
cc -std=gnu11 -Wall -Werror "$tmp/test.c" -o "$tmp/test"
rc=0
for c in balanced two third handoff disconnect double queued close reopen large full misseddown legacy replace other; do
	"$tmp/test" "$c" || rc=1
done
exit "$rc"
