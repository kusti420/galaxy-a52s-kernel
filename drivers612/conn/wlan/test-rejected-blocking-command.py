#!/usr/bin/env python3
"""A rejected blocking command (connect, for example) does not hold back the commands which come after it.

Runs the real enqueue with the real activation check. A second connect is refused as a duplicate, for want of a buffer or
by the queue. When the waiting one and the active one are gone, a non-blocking command has to become active at once.
Then the same with planted mistakes, each of them has to be found.
Usage: test-rejected-blocking-command.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qca-wifi-host-cmn/umac/cmn_services/serialization/src"


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    return re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)[0]


functions = "\n".join([fn("wlan_serialization_non_scan.c", "wlan_serialization_is_active_non_scan_cmd_allowed"),
                       fn("wlan_serialization_internal.c", "wlan_serialization_is_active_cmd_allowed"),
                       fn("wlan_serialization_internal.c", "wlan_serialization_enqueue_cmd")])
# the only other place which lowers the count is the removal from the pending queue
assert (S / "wlan_serialization_non_scan.c").read_text(errors="replace").count("blocking_cmd_waiting--") == 2

HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, WLAN_UMAC_COMP_SERIALIZATION, CMD_MARKED_FOR_ACTIVATION = 1 };
enum { WLAN_SER_CMD_SCAN, WLAN_SER_CMD_NONSCAN, WLAN_SER_CMD_VDEV_CONNECT, WLAN_SER_CMD_VDEV_DISCONNECT };
enum wlan_serialization_status { WLAN_SER_CMD_PENDING, WLAN_SER_CMD_ACTIVE, WLAN_SER_CMD_DENIED_LIST_FULL, WLAN_SER_CMD_DENIED_UNSPECIFIED,
	WLAN_SER_CMD_QUEUE_DISABLED };
enum ser_queue_reason { SER_REQUEST };
typedef struct { int x; } qdf_list_node_t;
struct wlan_objmgr_vdev { int id; };
struct wlan_objmgr_pdev { int x; };
struct wlan_serialization_command { int cmd_type, cmd_id, is_high_priority, is_blocking, cmd_timeout_duration; void *cmd_cb;
	struct wlan_objmgr_vdev *vdev; };
struct wlan_serialization_command_list { qdf_list_node_t pdev_node; struct wlan_serialization_command cmd; unsigned long cmd_in_use; };
struct wlan_serialization_pdev_queue { int pdev_queue_lock, cmd_pool_list; unsigned long vdev_active_cmd_bitmap[1];
	bool blocking_cmd_active; uint16_t blocking_cmd_waiting; };
struct wlan_serialization_vdev_queue { bool queue_disable; };
struct wlan_ser_pdev_obj { int x; };
struct wlan_ser_vdev_obj { int x; };
static struct wlan_objmgr_pdev the_pdev;
static struct wlan_ser_pdev_obj ser_pdev;
static struct wlan_ser_vdev_obj ser_vdev;
static struct wlan_serialization_vdev_queue vq;
static struct wlan_serialization_pdev_queue q;
static struct wlan_serialization_command_list buffer;
static int pending, duplicate, no_buffer, add_fails, bad;
#define ser_err(...) ((void)0)
#define ser_err_rl(...) ((void)0)
#define ser_debug(...) ((void)0)
#define ser_debug_hex(...) ((void)0)
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define qdf_mem_copy(d, s, n) memcpy(d, s, n)
#define qdf_mem_zero(d, n) memset(d, 0, n)
#define qdf_test_bit(b, m) (*(m) >> (b) & 1)
#define qdf_atomic_set_bit(b, m) (*(m) |= 1ul << (b))
#define wlan_vdev_get_id(v) ((v)->id)
#define wlan_serialization_get_pdev_from_cmd(c) (&the_pdev)
#define wlan_serialization_get_vdev_from_cmd(c) ((c)->vdev)
#define wlan_objmgr_pdev_get_comp_private_obj(p, c) (&ser_pdev)
#define wlan_serialization_get_pdev_obj(p) (&ser_pdev)
#define wlan_serialization_get_vdev_obj(v) (&ser_vdev)
#define wlan_serialization_get_pdev_queue_obj(o, t) (&q)
#define wlan_serialization_get_vdev_queue_obj(o, t) (&vq)
#define wlan_serialization_acquire_lock(l) ((*(l))++)
#define wlan_serialization_release_lock(l) ((*(l))--)
#define wlan_serialization_any_vdev_cmd_active(p) ((p)->vdev_active_cmd_bitmap[0] != 0)
#define wlan_serialization_is_active_scan_cmd_allowed(c) true
#define wlan_serialization_is_scan_pending_queue_empty(c) true
#define wlan_serialization_is_non_scan_pending_queue_empty(c) (pending == 0)
#define wlan_serialization_is_cmd_present_queue(c, a) duplicate
#define wlan_serialization_insert_back(l, n) ((void)0)
#define wlan_ser_update_cmd_history(...) ((void)0)
#define wlan_serialization_activate_cmd(...) ((void)0)
#define wlan_ser_add_scan_cmd(o, c, a) WLAN_SER_CMD_ACTIVE
static QDF_STATUS wlan_serialization_remove_front(int *list, qdf_list_node_t **n)
{
	*n = &buffer.pdev_node;
	return no_buffer ? QDF_STATUS_E_FAILURE : QDF_STATUS_SUCCESS;
}
static enum wlan_serialization_status wlan_ser_add_non_scan_cmd(void *o, struct wlan_serialization_command_list *c, bool active)
{
	if (add_fails)
		return WLAN_SER_CMD_DENIED_LIST_FULL;
	if (active) {
		q.vdev_active_cmd_bitmap[0] |= 1ul << c->cmd.vdev->id;
		q.blocking_cmd_active = c->cmd.is_blocking;
		return WLAN_SER_CMD_ACTIVE;
	}
	pending++;
	return WLAN_SER_CMD_PENDING;
}
@FUNCTIONS@
static void check(bool ok, const char *what, int n) { if (!ok) { printf("FAIL %s (rejected by %d)\n", what, n); bad = 1; } }
int main(void)
{
	struct wlan_objmgr_vdev v0 = { 0 }, v1 = { 1 };
	struct wlan_serialization_command busy = { WLAN_SER_CMD_VDEV_DISCONNECT, 1, .vdev = &v0, .cmd_cb = &v0 },
		connect = { WLAN_SER_CMD_VDEV_CONNECT, 2, .is_blocking = 1, .vdev = &v1, .cmd_cb = &v1 }, later = busy;

	for (int why = 0; why < 4; why++) {
		memset(&q, 0, sizeof(q)); pending = 0;
		check(wlan_serialization_enqueue_cmd(&busy, SER_REQUEST) == WLAN_SER_CMD_ACTIVE, "first command", why);
		check(wlan_serialization_enqueue_cmd(&connect, SER_REQUEST) == WLAN_SER_CMD_PENDING, "connect does not wait", why);
		check(q.blocking_cmd_waiting == 1, "the waiting connect is not counted", why);
		duplicate = why == 1; no_buffer = why == 2; add_fails = why == 3;
		if (why)
			check(wlan_serialization_enqueue_cmd(&connect, SER_REQUEST) > WLAN_SER_CMD_ACTIVE, "second connect accepted", why);
		duplicate = no_buffer = add_fails = 0;
		later.cmd_id = 9; later.vdev = &v1;
		check(wlan_serialization_enqueue_cmd(&later, SER_REQUEST) == WLAN_SER_CMD_PENDING, "a command overtakes the waiting connect", why);
		/* both leave the pending queue, the first one is done: wlan_serialization_non_scan.c */
		pending = 0; q.blocking_cmd_waiting--; q.vdev_active_cmd_bitmap[0] = 0;
		check(wlan_serialization_enqueue_cmd(&later, SER_REQUEST) == WLAN_SER_CMD_ACTIVE, "nothing runs, but the next command waits", why);
		check(!q.pdev_queue_lock, "lock", why);
	}
	puts("SUMMARY");
	return bad;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a rejected command blocks the queue")
undo = "\t\tpdev_queue->blocking_cmd_waiting = blocking_cmd_waiting;\n"
parts = functions.split(undo)
assert len(parts) == 4
mistakes = {f"the count stays after rejection {i}": undo.join(parts[:i]) + parts[i] + (undo + undo.join(parts[i + 1:]) if i < 3 else "")
            for i in (1, 2, 3)}
take = "\tblocking_cmd_waiting = pdev_queue->blocking_cmd_waiting;\n\tactive_queue ="
assert functions.count(take) == 1
mistakes["every rejection clears the count"] = functions.replace(take, "\tblocking_cmd_waiting = 0;\n\tactive_queue =")
for name, text in mistakes.items():
    rc, out = run(text)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
