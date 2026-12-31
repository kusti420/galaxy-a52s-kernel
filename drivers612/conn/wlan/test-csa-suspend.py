#!/usr/bin/env python3
"""A channel switch event of the firmware blocks a system suspend until it has been handled.

Runs the real way of a WMI event through the scheduler queue and the real check in the noirq suspend: the scheduler
thread is stopped before that, an event in its queue would wait for the next resume.
Then the same with planted mistakes, each of them has to be found.
Usage: test-csa-suspend.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, optional=False):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}[^\n;]*\n", text, re.M | re.S)
    assert found or optional, name
    return found[0] if found else ""


def run(functions):
    """every call and constant the model does not define does nothing or is just a distinct number"""
    code = re.sub(r"/\*.*?\*/|\"[^\"]*\"", "", functions, flags=re.S)
    known = set(re.findall(r"\w+", MODEL)) | {"NULL", "CHECK", "if", "for", "while", "switch", "return", "sizeof", "defined"}
    own = set(re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+(\w+)\([^;{]*\)\n\{", code, re.M))
    calls = sorted(set(re.findall(r"\b([A-Za-z_]\w*)\(", code)) - known - own)
    names = sorted(set(re.findall(r"\b(e[A-Z]\w+|[A-Z][A-Z0-9_]{3,})\b(?!\()", code + re.sub(r"\"[^\"]*\"", "", TAIL))) - known)
    names = [n for n in names if not re.fullmatch("E[A-Z]+", n)]   # errno.h
    stubs = "".join(f"#define {n}(...) 0\n" for n in calls)
    if names:
        stubs += "enum { stub_first = 1000, " + ", ".join(names) + " };\n"
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "t.c"
        c.write_text(MODEL + stubs + functions + TAIL)
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        "-o", Path(t) / "t", c], check=True)
        p = subprocess.run([Path(t) / "t"], capture_output=True, text=True, env={"ASAN_OPTIONS": "detect_leaks=0"})
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout

WMI, HDD = "qca-wifi-host-cmn/wmi/src/wmi_unified.c", "qcacld-3.0/core/hdd/src/wlan_hdd_driver_ops.c"
MODEL = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAULT };
enum { wmi_roam_synch_event_id, wmi_csa_handling_event_id, wmi_scan_event_id, wmi_events_max };
typedef int qdf_atomic_t;
struct wmi_unified { uint32_t wmi_events[wmi_events_max]; qdf_atomic_t critical_events_in_flight; };
struct wmi_process_fw_event_params { void *wmi_handle, *evt_buf; bool critical_counted; };
enum { DRIVER_MODULES_ENABLED = 3 };
struct scheduler_msg { int type; void *bodyptr; int bodyval; QDF_STATUS (*callback)(struct scheduler_msg *), (*flush_callback)(struct scheduler_msg *); };
struct hdd_context { int driver_status; void *psoc; struct { int suspends; } suspend_resume_stats; };
static struct wmi_unified wmi = { { 0x111, 0x222, 0x333 } };
static struct hdd_context hdd = { DRIVER_MODULES_ENABLED };
static struct scheduler_msg queue[4];
static int queued, post_fails, live, handled, hif_suspended, failures, checks;
#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_inc(p) (++*(p))
#define qdf_atomic_dec(p) (--*(p))
#define qdf_mem_malloc(n) (live++, calloc(1, n))
#define qdf_mem_free(p) (live--, free(p))
#define qdf_nbuf_free(b) (live--, free(b))
#define qdf_nbuf_data(b) (b)
#define qdf_export_symbol(x)
#define WMI_GET_FIELD(d, h, f) (*(uint32_t *)(d))
#define wmi_process_fw_event(w, b) (handled++, qdf_nbuf_free(b))
#define scheduler_post_message(a, b, c, m) (post_fails ? QDF_STATUS_E_FAULT : (queue[queued++] = *(m), QDF_STATUS_SUCCESS))
#define cds_get_context(x) ((void *)&hdd)
#define hif_bus_suspend_noirq(x) (hif_suspended++, 0)
#define hif_bus_resume_noirq(x) (hif_suspended--, 0)
#define wma_critical_events_in_flight() wmi_critical_events_in_flight(&wmi)
#define QDF_BUG(x) ((void)(x))
#define hdd_err(...) ((void)0)
#define hdd_debug(...) ((void)0)
"""
TAIL = r"""
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("line %d, event %#x: %s\n", __LINE__, id, #x); } } while (0)
static void event(uint32_t id)
{
	uint32_t *b = malloc(4); live++; *b = id;
	wmi_process_fw_event_sched_thread_ctx(&wmi, b);
}
static int suspend(void)
{
	int e = wlan_hdd_bus_suspend_noirq();
	if (!e) hif_suspended--;	/* resumed again */
	return e;
}
static void scheduler(bool flush)
{
	for (int i = 0; i < queued; i++) (flush ? queue[i].flush_callback : queue[i].callback)(&queue[i]);
	queued = 0;
}
int main(void)
{
	for (int i = 0; i < wmi_events_max; i++) {
		uint32_t id = wmi.wmi_events[i];
		bool blocks = i != wmi_scan_event_id;
		for (int flush = 0; flush < 2; flush++) {
			CHECK(suspend() == 0);
			event(id);
			CHECK(suspend() == (blocks ? -EAGAIN : 0));
			event(id);
			CHECK(wmi_critical_events_in_flight(&wmi) == (blocks ? 2 : 0));
			scheduler(flush);
			CHECK(suspend() == 0 && !live && !wmi.critical_events_in_flight && !hif_suspended);
		}
		post_fails = 1; event(id); post_fails = 0;
		CHECK(suspend() == 0 && !live && !wmi.critical_events_in_flight);
		wmi.critical_events_in_flight = 0;
	}
	uint32_t id = 0;
	CHECK(handled == 6);
	printf("SUMMARY checks=%d failures=%d\n", checks, failures);
	return failures != 0;
}
"""
functions = "\n".join([fn(WMI, n) for n in ("wmi_critical_events_in_flight", "wmi_is_event_critical", "wmi_release_fw_event_params",
    "wmi_discard_fw_event", "wmi_process_fw_event_handler", "wmi_process_fw_event_sched_thread_ctx")] + [fn(HDD, "wlan_hdd_bus_suspend_noirq")])
# the event takes the way through the scheduler
assert re.search(r"wmi_csa_handling_event_id,\s*wma_csa_offload_handler,\s*WMA_RX_SERIALIZER_CTX",
                 (S / "qcacld-3.0/core/wma/src/wma_main.c").read_text(errors="replace"))
R, X = "wmi_handle->wmi_events[wmi_roam_synch_event_id] == event_id", "wmi_handle->wmi_events[wmi_csa_handling_event_id] == event_id"
mistakes = {
    "channel switch not counted": (X, "false"),
    "roam sync not counted any more": (R, "false"),
    "both needed at once": (R + " ||", R + " &&"),
    "every event counted": (X, "true"),
    "count not returned after the event": ("wmi_process_fw_event(params->wmi_handle, params->evt_buf);\n\twmi_release_fw_event_params(params);",
                                           "wmi_process_fw_event(params->wmi_handle, params->evt_buf);\n\tqdf_mem_free(params);"),
}

rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit(1)
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
