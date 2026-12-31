#!/usr/bin/env python3
"""A buffer which two threads share is not released while the other one uses it.

Runs the real functions of the source with address sanitizer. The second thread arrives in the middle of a copy:
- the APF read which gives up while the answer of the firmware is copied, or whose answer comes later,
- new association elements while the old ones are copied into a roam command,
- the scan module takes the cancel request of P2P and releases it.
Then the same with planted mistakes, each of them has to be found.
Usage: test-buffer-owners.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qcacld-3.0"


def fn(path, name):
    text = (S / path).read_text(errors="replace")
    m = re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert m, name
    return m.group()


CM = "components/umac/mlme/connection_mgr/core/src/wlan_cm_roam_offload.c"
APF = "core/hdd/src/wlan_hdd_apf.c"
functions = "\n".join([fn(APF, "hdd_apf_read_memory_callback"), fn(APF, "hdd_apf_read_memory"),
                       fn(CM, "cm_update_driver_assoc_ies"), fn(CM, "cm_update_session_assoc_ie"),
                       fn("components/p2p/dispatcher/src/wlan_p2p_api.c", "wlan_p2p_abort_vdev_scan")])

HARNESS = r'''
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <time.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE = 16 };
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define NONE(...) do { } while (0)
#define hdd_enter NONE
#define hdd_exit NONE
#define hdd_err NONE
#define hdd_debug NONE
#define mlme_err NONE
#define sme_debug NONE
#define p2p_err NONE
#define qdf_mtrace NONE
#define QDF_TRACE_HEX_DUMP NONE
#define qdf_mem_malloc(n) calloc(1, n)
static int controls, failures;
static void check(bool ok, const char *what) { controls++; if (!ok) { failures++; printf("FAIL %s\n", what); } }

/* the copy waits until the other thread released a buffer, or for the time in which it could have done it */
static sem_t copying, released;
static bool meet;
static __thread bool second;
static void qdf_mem_free(void *p) { free(p); if (meet) sem_post(&released); }
static void qdf_mem_copy(void *to, const void *from, size_t n)
{
	struct timespec t;

	if (meet && second) {
		sem_post(&copying);
		clock_gettime(CLOCK_REALTIME, &t); t.tv_nsec += 300000000;
		if (t.tv_nsec >= 1000000000) { t.tv_nsec -= 1000000000; t.tv_sec++; }
		sem_timedwait(&released, &t);
	}
	memcpy(to, from, n);
}

/* APF */
#define NLMSG_HDRLEN 16
#define NLA_HDRLEN 4
#define APF_CONTEXT_MAGIC 0x4575354
#define MAX_APF_MEMORY_LEN 4096
enum { APF_SUBCMD = 1, APF_PROGRAM, APF_CURRENT_OFFSET, APF_PACKET_SIZE, QCA_WLAN_READ_PACKET_FILTER, WLAN_WAIT_TIME_APF_READ_MEM };
struct hdd_apf_context { int qdf_apf_event; bool apf_enabled; uint32_t magic; uint8_t *buf; uint32_t buf_len, offset; pthread_mutex_t lock; };
struct hdd_adapter { uint8_t vdev_id; struct hdd_apf_context apf_context; } adapter0;
struct hdd_context { void *wiphy; } hdd;
struct wmi_apf_read_memory_resp_event_params { uint32_t vdev_id, offset, length; bool more_data; uint8_t *data; };
struct wmi_apf_read_memory_params { uint8_t vdev_id; uint32_t addr_offset, length; };
struct nlattr { uint32_t v; };
struct sk_buff { int x; } skb0;
#define WLAN_HDD_GET_CTX(a) (&hdd)
#define wlan_hdd_validate_context(c) 0
#define hdd_validate_adapter(a) 0
#define hdd_get_adapter_by_vdev(c, v) (&adapter0)
#define hdd_adapter_get_mac_handle(a) 0
#define qdf_event_reset(e) (*(e) = 0)
#define qdf_event_set(e) (*(e) = 1)
#define qdf_spin_lock_bh pthread_mutex_lock
#define qdf_spin_unlock_bh pthread_mutex_unlock
#define nla_get_u32(a) ((a)->v)
#define nla_put_u32(s, t, v) 0
#define cfg80211_vendor_cmd_alloc_reply_skb(w, l) (&skb0)
#define kfree_skb(s) NONE()
#define cfg80211_vendor_cmd_reply(s) 0
enum { ANSWER, ANSWER_AT_TIMEOUT, NO_ANSWER, NOT_SENT } mode;
static uint8_t memory[256], reply[256];
static pthread_t thread;
static void hdd_apf_read_memory_callback(void *hdd_context, struct wmi_apf_read_memory_resp_event_params *evt);
#define sme_apf_read_work_memory(h, p, cb) (mode == NOT_SENT ? QDF_STATUS_E_FAILURE : QDF_STATUS_SUCCESS)
static void answer(uint32_t offset, uint32_t length, bool more)
{
	struct wmi_apf_read_memory_resp_event_params e = { 0, offset, length, more, memory + offset };

	hdd_apf_read_memory_callback(&hdd, &e);
}
static void *answer_thread(void *x) { second = true; answer(16, 64, false); return NULL; }
static int qdf_wait_for_event_completion(int *event, int ms)
{
	if (mode == ANSWER) {
		answer(16, 32, true); check(!*event, "APF: the first part does not end the read");
		answer(8, 8, false); answer(48, 33, false); check(!*event, "APF: parts outside of the buffer are refused");
		answer(48, 32, false);
		return *event ? QDF_STATUS_SUCCESS : QDF_STATUS_E_FAILURE;
	}
	if (mode == ANSWER_AT_TIMEOUT) {
		pthread_create(&thread, NULL, answer_thread, NULL);
		sem_wait(&copying);
	}
	return QDF_STATUS_E_FAILURE;
}
static int nla_put(struct sk_buff *s, int type, int len, const void *data) { memcpy(reply, data, len); return 0; }

/* association elements */
enum { DOT11F_IE_POWERCAPS_MAX_LEN = 2, DOT11F_IE_SUPPCHANNELS_MAX_LEN = 96, DOT11F_IE_RRMENABLEDCAP_MAX_LEN = 5, MIN_TX_PWR_CAP = 8,
	MAX_TX_PWR_CAP = 22, QCN_IE_VERSION_SUBATTR_ID = 1, QCN_IE_VERSION_SUBATTR_DATA_LEN, QCN_IE_VERSION_SUPPORTED,
	QCN_IE_SUBVERSION_SUPPORTED, WLAN_ELEMID_PWRCAP, WLAN_ELEMID_SUPPCHAN, WLAN_ELEMID_RRM, WLAN_ELEMID_VENDOR, WLAN_MLME_CM_ID };
struct element_info { uint32_t len; uint8_t *ptr; };
struct rso_config { struct element_info assoc_ie; pthread_mutex_t cm_rso_lock; } rso;
struct wlan_roam_scan_offload_params { uint32_t assoc_ie_length; uint8_t assoc_ie[1024]; };
struct wlan_mlme_psoc_ext_obj { struct { struct { bool enabled_11h; } gen; struct { bool rrm_enabled; } rrm_config;
	struct { bool qcn_ie_support; } sta; } cfg; } mlme;
struct wlan_objmgr_vdev { int refs; } vdev0;
struct wlan_objmgr_pdev { int x; } pdev0;
struct wlan_objmgr_psoc { int x; } psoc0;
#define wlan_vdev_get_id(v) 0
#define wlan_vdev_get_pdev(v) (&pdev0)
#define wlan_cm_get_rrm_cap_ie_data() NULL
#define wlan_get_operation_chan_freq(v) 5180
#define wlan_get_cfg_max_tx_power(p, d, f) 20
#define wlan_cm_append_assoc_ies NONE
#define wlan_add_supported_5Ghz_channels NONE
#define cm_esr_populate_version_ie NONE
#define wlan_cm_ese_populate_addtional_ies NONE
#define cm_update_ext_cap_ie_at_source NONE
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, i, r) (vdev0.refs++, &vdev0)
#define wlan_objmgr_vdev_release_ref(v, r) ((v)->refs--)
#define wlan_cm_get_rso_config(v) (&rso)
#define cm_roam_acquire_lock(v) pthread_mutex_lock(&rso.cm_rso_lock)
#define cm_roam_release_lock(v) pthread_mutex_unlock(&rso.cm_rso_lock)

/* P2P */
enum { QDF_P2P_DEVICE_MODE = 1, WLAN_UMAC_COMP_P2P, INVALID_SCAN_ID, WLAN_SCAN_CANCEL_VDEV_ALL };
struct scan_cancel_request { struct wlan_objmgr_vdev *vdev; struct { uint32_t requester, scan_id, vdev_id, req_type; } cancel_req; };
struct p2p_soc_priv_obj { uint32_t scan_req_id; } p2p_soc = { 77 };
static int cancelled, cancel_status;
#define wlan_vdev_mlme_get_opmode(v) QDF_P2P_DEVICE_MODE
#define wlan_vdev_get_psoc(v) 0
#define wlan_objmgr_psoc_get_comp_private_obj(p, c) (&p2p_soc)
static __attribute__((noipa)) void p2p_debug(const char *f, ...) { }
static int wlan_scan_cancel(struct scan_cancel_request *r) { cancelled += r->cancel_req.requester == 77 && r->vdev == &vdev0; free(r); return cancel_status; }
@FUNCTIONS@
static bool is_free(pthread_mutex_t *m)
{
	bool ok = !pthread_mutex_trylock(m);

	if (ok) pthread_mutex_unlock(m);
	return ok;
}
static int read_apf(int m)
{
	struct nlattr offset = { 16 }, size = { 64 }, *tb[8] = { 0 };

	tb[APF_CURRENT_OFFSET] = &offset; tb[APF_PACKET_SIZE] = &size; mode = m;
	return hdd_apf_read_memory(&adapter0, tb);
}
static struct wlan_roam_scan_offload_params command;
static void *fill_command(void *x) { second = true; cm_update_driver_assoc_ies(&psoc0, &vdev0, &rso, &mlme, &command); return NULL; }
static void set_elements(int byte, uint32_t len)
{
	uint8_t data[1200]; struct element_info e = { len, data };

	memset(data, byte, sizeof(data));
	cm_update_session_assoc_ie(&psoc0, 0, &e);
}
static bool is(const uint8_t *p, int byte, int n) { while (n--) if (*p++ != byte) return false; return true; }

int main(void)
{
	pthread_mutexattr_t a; int i;

	setbuf(stdout, NULL);
	for (i = 0; i < 256; i++) memory[i] = i;
	sem_init(&copying, 0, 0); sem_init(&released, 0, 0);
	pthread_mutexattr_init(&a); pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
	pthread_mutex_init(&adapter0.apf_context.lock, NULL); pthread_mutex_init(&rso.cm_rso_lock, &a);

	check(!read_apf(ANSWER) && !memcmp(reply, memory + 16, 64), "APF: the memory is read");
	check(read_apf(NOT_SENT) == -EINVAL, "APF: a request which was not sent"); answer(16, 64, false);
	check(read_apf(NO_ANSWER) == -ETIMEDOUT, "APF: no answer"); answer(16, 64, false);
	meet = true;
	check(read_apf(ANSWER_AT_TIMEOUT) == -ETIMEDOUT, "APF: the answer meets the timeout");
	pthread_join(thread, NULL); meet = false;
	check(!adapter0.apf_context.buf && is_free(&adapter0.apf_context.lock), "APF: nothing is left over");
	check(!read_apf(ANSWER) && !memcmp(reply, memory + 16, 64), "APF: the next read works");

	set_elements(1, 200); fill_command(NULL); second = false;
	check(command.assoc_ie_length == 200 && is(command.assoc_ie, 1, 200), "elements: they reach the command");
	cm_roam_acquire_lock(0); fill_command(NULL); second = false; cm_roam_release_lock(0);
	check(command.assoc_ie_length == 200, "elements: a caller which holds the lock");
	while (!sem_trywait(&copying)); while (!sem_trywait(&released));
	meet = true;
	pthread_create(&thread, NULL, fill_command, NULL); sem_wait(&copying);
	set_elements(2, 300);
	pthread_join(thread, NULL); meet = false;
	check(command.assoc_ie_length == 200 && is(command.assoc_ie, 1, 200), "elements: the command has the old ones, complete");
	fill_command(NULL); second = false;
	check(command.assoc_ie_length == 300 && is(command.assoc_ie, 2, 300), "elements: the new ones are kept");
	set_elements(3, 1100); fill_command(NULL); second = false;
	check(!command.assoc_ie_length, "elements: too long for the command");
	set_elements(4, 0);
	check(!rso.assoc_ie.ptr && !rso.assoc_ie.len, "elements: removed");
	pthread_create(&thread, NULL, (void *(*)(void *))is_free, &rso.cm_rso_lock);
	{ void *r; pthread_join(thread, &r); check((bool)(uintptr_t)r && !vdev0.refs, "elements: lock and reference are given back"); }

	for (cancel_status = 0; cancel_status <= QDF_STATUS_E_FAILURE; cancel_status += QDF_STATUS_E_FAILURE)
		wlan_p2p_abort_vdev_scan(&pdev0, &vdev0, NULL);
	check(cancelled == 2, "P2P: the scans are cancelled");
	printf("SUMMARY controls=%d failures=%d\n", controls, failures);
	return failures != 0;
}
'''


def run(code):
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        "-pthread", "-x", "c", "-", "-o", t + "/t"], input=HARNESS.replace("@FUNCTIONS@", code), text=True, check=True)
        try:
            p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return 1, "a lock is not given back\n"
    ran = "SUMMARY controls=" in p.stdout or "Sanitizer" in p.stderr or "runtime error" in p.stderr
    assert ran and (p.returncode or not p.stderr), p.stdout + p.stderr
    return p.returncode, p.stdout + "".join(re.findall(r"^(?:SUMMARY: \w+Sanitizer|.*runtime error).*\n", p.stderr, re.M))


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a buffer is used after its release")
lock, unlock = "\tqdf_spin_lock_bh(&context->lock);\n", "\tqdf_spin_unlock_bh(&context->lock);\n"
release = "\tcontext->magic = 0;\n\tif (context->buf) {\n\t\tqdf_mem_free(context->buf);\n\t\tcontext->buf = NULL;\n\t}\n"
mistakes = {
    "the APF buffer is released without the lock": (lock + release + unlock, release),
    "the APF buffer stays valid after a failure": ("\tcontext->magic = 0;\n\tif (context->buf) {", "\tif (context->buf) {"),
    "a refused APF part keeps the lock": ("< evt->length)) {\n\t" + unlock, "< evt->length)) {\n"),
    "the elements are copied without the lock": (
        "\tif (QDF_IS_STATUS_ERROR(cm_roam_acquire_lock(vdev)))\n\t\treturn;\n", "\tcm_roam_acquire_lock(vdev);\n\tcm_roam_release_lock(vdev);\n"),
    "the elements are replaced without the lock": (
        "\tif (QDF_IS_STATUS_ERROR(cm_roam_acquire_lock(vdev)))\n\t\tgoto rel_vdev_ref;\n", ""),
    "the scan request is read after it was handed over": ("p2p_debug(\"abort scan failed: %d\", status);",
                                                          "p2p_debug(\"abort scan failed: %d\", req->cancel_req.scan_id);"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    rc, out = run(functions.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
