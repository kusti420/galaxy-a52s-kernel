#!/usr/bin/env python3
"""Replay WMI event ownership and noirq suspend against prepared WLAN source."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def extract(source, name):
    """Select a complete function or struct, excluding comments."""
    source, comment_count = re.subn(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    assert comment_count, f"expected comments in the donor source for {name}"
    signature = rf"^(?:[^;{{}}#\n]+\n)?[^;{{}}#\n]*\b{name}\s*\([^;{{}}]*\)\s*\{{"
    if name.startswith("struct "):
        signature = rf"^{name}\s*\{{"
    match, = re.finditer(signature, source, flags=re.M)
    depth = 1
    for end in range(match.end(), len(source)):
        depth += (source[end] == "{") - (source[end] == "}")
        if depth == 0:
            suffix = ";" if name.startswith("struct ") else ""
            return source[match.start():end + 1] + suffix
    raise ValueError(f"unclosed definition: {name}")


root = Path(sys.argv[1])
cmn = root / "qca-wifi-host-cmn"
cld = root / "qcacld-3.0"
wmi = (cmn / "wmi/src/wmi_unified.c").read_text()
private = (cmn / "wmi/inc/wmi_unified_priv.h").read_text()
scheduler = (cmn / "scheduler/src/scheduler_core.c").read_text()
wma = (cld / "core/wma/src/wma_main.c").read_text()
hdd = (cld / "core/hdd/src/wlan_hdd_driver_ops.c").read_text()

preamble = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL,
       QDF_STATUS_E_NOMEM, QDF_STATUS_E_FAULT };
enum { QDF_MODULE_ID_TARGET_IF, QDF_MODULE_ID_WMA, QDF_MODULE_ID_HDD,
       QDF_MODULE_ID_HIF };
enum { DRIVER_MODULES_ENABLED = 1, SUSPEND_FAIL_INITIAL_WAKEUP };
enum { wmi_roam_synch_event_id, wmi_csa_handling_event_id };
enum { ROAM = 0x1234, OTHER = 0x5678, CSA = 0x2345 };
enum completion { HOLD, REJECT, INLINE_PROCESS, INLINE_FLUSH };
enum rx_result { PROCESSED, SHORT_HEADER, INVALID_TLV, NO_HANDLER };
enum wmi_rx_buff_type { WMI_RX_PROCESSED_BUFF, WMI_RX_RAW_BUFF };
enum { WMI_TLV_TARGET = 1 };
#define A_ERROR UINT32_MAX

typedef uint32_t WMI_CMD_HDR;
struct wmi_raw_event_buffer {
    void *evt_raw_buf, *evt_processed_buf;
};
struct wmi_ops {
    int (*wmi_check_and_pad_event)(void *, uint8_t *, uint32_t, uint32_t, void **);
    void (*wmi_free_allocated_event)(uint32_t, void **);
};

struct event { uint32_t id; };
typedef struct event *wmi_buf_t;
struct wmi_unified {
    uint32_t wmi_events[2];
    unsigned critical_events_in_flight;
    int target_type;
    void *scn_handle;
    const struct wmi_ops *ops;
    struct { enum wmi_rx_buff_type buff_type; } ctx[1];
    void (*event_handler[1])(void *, void *, uint32_t);
};
struct scheduler_msg {
    void *bodyptr;
    unsigned bodyval, type;
    QDF_STATUS (*callback)(struct scheduler_msg *);
    QDF_STATUS (*flush_callback)(struct scheduler_msg *);
};
struct scheduler_mq_type {
    struct scheduler_msg messages[4];
    unsigned next, end;
};
typedef struct { struct wmi_unified *wmi_handle; } t_wma_handle;
struct hdd_context {
    int driver_status;
    void *psoc;
    struct { unsigned suspends; } suspend_resume_stats;
};

static struct wmi_unified wmi_handle = { .wmi_events = { ROAM, CSA } };
static struct wmi_unified other_handle = { .wmi_events = { ROAM, CSA } };
static struct hdd_context hdd = { .driver_status = DRIVER_MODULES_ENABLED };
static struct scheduler_mq_type queue;
static unsigned increments, decrements, buffers, params_live, handled, posts;
static unsigned suspend_unwinds, failures;
static bool alloc_fail, wma_present = true, hdd_present = true, hif_present = true;
static int validate_status, hif_status, wake_status;
static unsigned handler_pending;
static enum completion completion;
static enum rx_result rx_result;
static struct wmi_unified *processing;
static t_wma_handle wma = { &wmi_handle };

#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_inc(p) (++increments, ++*(p))
#define qdf_atomic_dec(p) (assert(*(p) > 0), ++decrements, --*(p))
#define qdf_nbuf_data(b) ((uint8_t *)(b))
#define qdf_nbuf_len(b) (sizeof(*(b)))
#define QDF_TRACE(...) ((void)0)
#define WMI_GET_FIELD(b, hdr, field) (((struct event *)(b))->id)
#define wmi_err(...) ((void)0)
#define sched_debug(...) ((void)0)
#define hdd_debug(...) ((void)0)
#define hdd_err(...) ((void)0)
#define QDF_BUG(x) assert(x)
#define wmi_validate_handle(h) (!(h))

static wmi_buf_t event(uint32_t id)
{
    wmi_buf_t buf = malloc(sizeof(*buf));
    assert(buf);
    buf->id = id;
    buffers++;
    return buf;
}

static void qdf_nbuf_free(wmi_buf_t buf)
{
    assert(buffers);
    if (processing) {
        assert(processing->critical_events_in_flight == handler_pending);
        processing = NULL;
    }
    buffers--;
    free(buf);
}

static void *qdf_mem_malloc(size_t size)
{
    if (alloc_fail)
        return NULL;
    void *ptr = malloc(size);
    assert(ptr);
    params_live++;
    return ptr;
}

static void qdf_mem_free(void *ptr)
{
    assert(params_live);
    params_live--;
    free(ptr);
}

static void *cds_get_context(int module)
{
    switch (module) {
    case QDF_MODULE_ID_WMA: return wma_present ? &wma : NULL;
    case QDF_MODULE_ID_HDD: return hdd_present ? &hdd : NULL;
    case QDF_MODULE_ID_HIF: return hif_present ? &hdd : NULL;
    default: abort();
    }
}

static int wlan_hdd_validate_context(void *ctx) { return validate_status; }
static int hif_bus_suspend_noirq(void *ctx) { return hif_status; }
static int hif_bus_resume_noirq(void *ctx) { suspend_unwinds++; return 0; }
static int ucfg_pmo_psoc_is_target_wake_up_received(void *psoc) { return wake_status; }
static void wlan_hdd_inc_suspend_stats(void *ctx, int stat) { }

static void __wmi_control_rx(struct wmi_unified *owner, wmi_buf_t buf);
static void wmi_process_fw_event(struct wmi_unified *owner, wmi_buf_t buf);

static void wmi_ext_dbg_msg_event_record(struct wmi_unified *owner,
                                         uint8_t *data, uint32_t len)
{
    assert(!processing);
    processing = owner;
    assert(owner->critical_events_in_flight == handler_pending);
}

static uint8_t *qdf_nbuf_pull_head(wmi_buf_t buf, unsigned len)
{
    return rx_result == SHORT_HEADER ? NULL : qdf_nbuf_data(buf);
}

static int validate_tlv(void *owner, uint8_t *data, uint32_t len,
                        uint32_t id, void **parsed)
{
    *parsed = data;
    return rx_result == INVALID_TLV ? -EINVAL : 0;
}

static void free_tlv(uint32_t id, void **parsed) { *parsed = NULL; }

static uint32_t wmi_unified_get_event_handler_ix(struct wmi_unified *owner,
                                                 uint32_t id)
{
    return rx_result == NO_HANDLER ? A_ERROR : 0;
}

static void consume_event(void *owner, void *data, uint32_t len)
{
    assert(owner == processing && data);
    handled++;
}

static const struct wmi_ops ops = { validate_tlv, free_tlv };
static QDF_STATUS scheduler_post_message(int src, int dst, int queue_id,
                                         struct scheduler_msg *msg);

static struct scheduler_msg *scheduler_mq_get(struct scheduler_mq_type *mq)
{
    return mq->next == mq->end ? NULL : &mq->messages[mq->next++];
}

static void scheduler_core_msg_free(struct scheduler_msg *msg) { }
"""

fixtures = r"""
static void process_one(void)
{
    struct scheduler_msg *msg = scheduler_mq_get(&queue);
    assert(msg && msg->callback(msg) == QDF_STATUS_SUCCESS);
    scheduler_core_msg_free(msg);
}

static QDF_STATUS scheduler_post_message(int src, int dst, int queue_id,
                                         struct scheduler_msg *msg)
{
    posts++;
    assert(src == QDF_MODULE_ID_TARGET_IF && src == dst && dst == queue_id);
    if (completion == REJECT ||
        queue.end == sizeof(queue.messages) / sizeof(queue.messages[0]))
        return QDF_STATUS_E_NOMEM;
    queue.messages[queue.end++] = *msg;
    if (completion == INLINE_PROCESS)
        process_one();
    if (completion == INLINE_FLUSH)
        scheduler_flush_single_queue(&queue);
    return QDF_STATUS_SUCCESS;
}

static void check(const char *label, bool pass)
{
    printf("%s %s\n", pass ? "PASS" : "FAIL", label);
    failures += !pass;
}

static void reset_case(void)
{
    assert(!buffers && !params_live && queue.next == queue.end);
    queue = (struct scheduler_mq_type){0};
    wmi_handle.critical_events_in_flight = 0;
    other_handle.critical_events_in_flight = 0;
    increments = decrements = posts = handled = suspend_unwinds = 0;
    completion = HOLD;
    rx_result = PROCESSED;
}

static void test_completion(const char *label, enum completion order,
                            bool later_flush)
{
    reset_case();
    completion = order;
    handler_pending = 1;
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) ==
           (order == REJECT ? QDF_STATUS_E_FAULT : QDF_STATUS_SUCCESS));
    if (order == HOLD) {
        assert(increments == 1 && decrements == 0);
        assert(wlan_hdd_bus_suspend_noirq() == -EAGAIN);
        if (later_flush)
            scheduler_flush_single_queue(&queue);
        else
            process_one();
    }

    unsigned refused = 0;
    for (unsigned attempt = 0; attempt < 1000; attempt++)
        refused += wlan_hdd_bus_suspend_noirq() != 0;
    printf("  %s: %u/1000 refused after disposal, count %u\n", label,
           refused, wmi_critical_events_in_flight(&wmi_handle));
    check(label, !refused && increments == 1 && decrements == 1 &&
          handled == (order == INLINE_PROCESS || (order == HOLD && !later_flush)));
}

int main(void)
{
    wmi_handle.target_type = other_handle.target_type = WMI_TLV_TARGET;
    wmi_handle.ops = other_handle.ops = &ops;
    wmi_handle.scn_handle = &wmi_handle;
    other_handle.scn_handle = &other_handle;
    wmi_handle.event_handler[0] = other_handle.event_handler[0] = consume_event;
    test_completion("post rejected", REJECT, false);
    test_completion("queued then flushed by the drain callback", HOLD, true);
    test_completion("queued then synchronously processed", HOLD, false);
    test_completion("synchronous processing before post returns", INLINE_PROCESS, false);
    test_completion("flush before post returns", INLINE_FLUSH, false);

    reset_case();
    for (unsigned i = 0; i < sizeof(queue.messages) / sizeof(queue.messages[0]); i++)
        assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(OTHER)) == 0);
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(OTHER)) ==
           QDF_STATUS_E_FAULT);
    check("full queue rejection of noncritical event never counts",
          !increments && !decrements);
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) ==
           QDF_STATUS_E_FAULT);
    scheduler_flush_single_queue(&queue);
    check("full queue rejects roam without retaining a suspend blocker",
          increments == 1 && decrements == 1 && !buffers && !params_live &&
          wlan_hdd_bus_suspend_noirq() == 0);

    const char *rx_labels[] = {
        [SHORT_HEADER] = "processing releases count after short header",
        [INVALID_TLV] = "processing releases count after invalid TLV",
        [NO_HANDLER] = "processing releases count after missing handler",
    };
    for (enum rx_result result = SHORT_HEADER; result <= NO_HANDLER; result++) {
        reset_case();
        completion = INLINE_PROCESS;
        rx_result = result;
        handler_pending = 1;
        assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) == 0);
        check(rx_labels[result], increments == 1 && decrements == 1 &&
              !processing && !handled && !buffers && !params_live &&
              wlan_hdd_bus_suspend_noirq() == 0);
    }

    reset_case();
    alloc_fail = true;
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) ==
           QDF_STATUS_E_NOMEM);
    alloc_fail = false;
    check("allocation failure never counts or posts",
          !increments && !decrements && !posts && !buffers);

    for (enum completion order = HOLD; order <= INLINE_FLUSH; order++) {
        reset_case();
        completion = order;
        handler_pending = 0;
        assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(OTHER)) ==
               (order == REJECT ? QDF_STATUS_E_FAULT : QDF_STATUS_SUCCESS));
        if (order == HOLD)
            process_one();
        check("noncritical event never counts", !increments && !decrements &&
              wlan_hdd_bus_suspend_noirq() == 0);
    }

    reset_case();
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) == 0);
    assert(wmi_process_fw_event_sched_thread_ctx(&other_handle, event(ROAM)) == 0);
    assert(wmi_process_fw_event_sched_thread_ctx(&wmi_handle, event(ROAM)) == 0);
    handler_pending = 2;
    process_one();
    assert(wmi_critical_events_in_flight(&wmi_handle) == 1);
    assert(wmi_critical_events_in_flight(&other_handle) == 1);
    assert(wlan_hdd_bus_suspend_noirq() == -EAGAIN);
    scheduler_flush_single_queue(&queue);
    scheduler_flush_single_queue(&queue);
    check("mixed processing and repeated drain preserve per-handle ownership",
          increments == 3 && decrements == 3 && !buffers && !params_live &&
          wmi_critical_events_in_flight(&other_handle) == 0 &&
          wlan_hdd_bus_suspend_noirq() == 0);
    reset_case();

    struct scheduler_msg empty = {0};
    check("flush callback without payload rejects", wmi_discard_fw_event(&empty) ==
          QDF_STATUS_E_INVAL && !increments && !decrements);

    hdd_present = false;
    assert(wlan_hdd_bus_suspend_noirq() == -ENODEV);
    hdd_present = true;
    hdd.driver_status = 0;
    assert(wlan_hdd_bus_suspend_noirq() == 0);
    hdd.driver_status = DRIVER_MODULES_ENABLED;
    validate_status = -EIO;
    assert(wlan_hdd_bus_suspend_noirq() == -EIO);
    validate_status = 0;
    hif_present = false;
    assert(wlan_hdd_bus_suspend_noirq() == -EINVAL);
    hif_present = true;
    hif_status = -EBUSY;
    assert(wlan_hdd_bus_suspend_noirq() == -EBUSY && !suspend_unwinds);
    hif_status = 0;
    wake_status = -EAGAIN;
    assert(wlan_hdd_bus_suspend_noirq() == -EAGAIN && suspend_unwinds == 1);
    wake_status = -EIO;
    assert(wlan_hdd_bus_suspend_noirq() == -EIO && suspend_unwinds == 2);
    wake_status = 0;
    wma_present = false;
    assert(wlan_hdd_bus_suspend_noirq() == 0);
    wma_present = true;
    wma.wmi_handle = NULL;
    assert(wlan_hdd_bus_suspend_noirq() == 0);
    wma.wmi_handle = &wmi_handle;
    check("independent noirq exits and missing WMA/handle", true);
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
"""

functions = [
    extract(private, "struct wmi_process_fw_event_params"),
    extract(wmi, "wmi_critical_events_in_flight"),
    extract(wmi, "wmi_is_event_critical"),
]
if "wmi_release_fw_event_params(" in wmi:
    functions.append(extract(wmi, "wmi_release_fw_event_params"))
functions.extend(extract(wmi, name) for name in (
    "wmi_discard_fw_event", "wmi_process_fw_event_handler",
    "wmi_process_fw_event_sched_thread_ctx",
    "__wmi_control_rx", "wmi_process_fw_event",
))
functions.extend((
    extract(scheduler, "scheduler_flush_single_queue"),
    extract(wma, "wma_critical_events_in_flight"),
    extract(hdd, "wlan_hdd_bus_suspend_noirq"),
))

with tempfile.TemporaryDirectory(prefix="wmi-ownership-") as directory:
    source = Path(directory) / "ownership.c"
    binary = source.with_suffix("")
    source.write_text("\n".join((preamble, *functions, fixtures)))
    subprocess.run([
        os.environ.get("CC", "clang"), "-std=gnu11", "-Wall", "-Wextra",
        "-Werror", "-Wno-unused-parameter", "-g", "-fsanitize=address,undefined",
        "-fno-sanitize-recover=all", str(source), "-o", str(binary),
    ], check=True)
    sys.exit(subprocess.run([str(binary)]).returncode)
