#!/usr/bin/env python3
"""test-roam-ie-lock.py ROOT: the association elements kept for roaming are replaced and copied under the roaming lock,
and the thread which holds that lock for a roaming state change can take it again.

Runs the real qdf_mutex_acquire/release, cm_roam_state_change, cm_update_session_assoc_ie and the copy in
cm_update_driver_assoc_ies in two threads: a new connection replaces the elements in the middle of the copy, and the copy
starts in the middle of the replacement; with the lock held before and without. A thread which never comes back is a
deadlock. Then with planted mistakes: a lock which cannot be taken twice has to hang, a missing lock has to be found.
Red without qcacld-0112. ROOT holds qcacld-3.0 and qca-wifi-host-cmn."""
import re, subprocess, sys, tempfile
from pathlib import Path
R = Path(sys.argv[1]); M = R/'qcacld-3.0/components/umac/mlme/connection_mgr'; Q = R/'qca-wifi-host-cmn/qdf'
off = M/'core/src/wlan_cm_roam_offload.c'; api = M/'dispatcher/src/wlan_cm_roam_api.c'

def fn(path, name):
    m = re.search(r'^(?:static )?\w[\w ]*[\n *]+' + name + r'\([^;{]*\)\n\{\n.*?^\}\n', path.read_text(), re.M | re.S)
    assert m, name
    return m[0]

ih = (Q/'linux/src/i_qdf_lock.h').read_text(); st = (Q/'inc/qdf_status.h').read_text()
lock = re.search(r'^enum \w*\s*\{\s*LOCK_RELEASED.*?^\};\n', ih, re.M | re.S)[0] + re.search(r'^struct qdf_lock_s \{.*?^\};\n', ih, re.M | re.S)[0]
lock += re.search(r'^#define LINUX_LOCK_COOKIE .*\n', ih, re.M)[0]
status = st[st.index('typedef enum {'):st.index('} QDF_STATUS;')] + '} QDF_STATUS;\n'
copy = fn(off, 'cm_update_driver_assoc_ies'); copy = copy[:copy.index('\tmax_tx_pwr_cap = wlan_get')] + '}\n'
real = [fn(Q/'linux/src/qdf_lock.c', 'qdf_mutex_acquire') + fn(Q/'linux/src/qdf_lock.c', 'qdf_mutex_release'),
        fn(api, 'cm_roam_acquire_lock') + fn(api, 'cm_roam_release_lock') + copy + fn(off, 'cm_update_session_assoc_ie')
        + '\n@SWITCH@\n' + fn(off, 'cm_roam_state_change')]
SRC = r'''
#define _GNU_SOURCE
#include <pthread.h>
#include <semaphore.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
struct mutex { pthread_mutex_t m; int locked; };
static void mutex_lock(struct mutex *m) { pthread_mutex_lock(&m->m); m->locked = 1; }
static void mutex_unlock(struct mutex *m) { m->locked = 0; pthread_mutex_unlock(&m->m); }
#define mutex_is_locked(m) ((m)->locked)
struct lock_stats { int x; };
@LOCK@
typedef struct qdf_lock_s qdf_mutex_t;
@STATUS@
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == QDF_STATUS_SUCCESS)
#define QDF_TRACE(...) ((void)0)
#define QDF_ASSERT(x) do { if (!(x)) { puts("assert"); exit(4); } } while (0)
#define BEFORE_LOCK(...) ((void)0)
#define AFTER_LOCK(...) ((void)0)
#define BEFORE_UNLOCK(...) ((void)0)
#define in_interrupt() 0
static __thread struct { int pid; } task;
#define current (&task)
@MUTEX@
#define mlme_err(...) ((void)0)
#define mlme_debug(...) ((void)0)
#define sme_debug(...) ((void)0)
enum { DOT11F_IE_POWERCAPS_MAX_LEN = 2, MIN_TX_PWR_CAP, MAX_TX_PWR_CAP, DOT11F_IE_SUPPCHANNELS_MAX_LEN = 100, QCN_IE_VERSION_SUBATTR_ID,
	QCN_IE_VERSION_SUBATTR_DATA_LEN, QCN_IE_VERSION_SUPPORTED, QCN_IE_SUBVERSION_SUPPORTED, WLAN_MLME_CM_ID, WLAN_MLME_NB_ID };
enum roam_offload_state { WLAN_ROAM_DEINIT, WLAN_ROAM_INIT, WLAN_ROAM_RSO_ENABLED, WLAN_ROAM_RSO_STOPPED, WLAN_ROAMING_IN_PROG, WLAN_ROAM_SYNCH_IN_PROG };
struct element_info { uint32_t len; uint8_t *ptr; };
struct rso_config { qdf_mutex_t cm_rso_lock; struct element_info assoc_ie; };
struct wlan_objmgr_psoc { int x; }; struct wlan_objmgr_pdev { int x; }; struct wlan_objmgr_vdev { int x; }; struct wlan_mlme_psoc_ext_obj { int x; };
struct wlan_roam_scan_offload_params { uint32_t assoc_ie_length; uint8_t assoc_ie[1024]; };
static struct rso_config rso; static struct wlan_objmgr_psoc the_psoc; static struct wlan_objmgr_pdev the_pdev; static struct wlan_objmgr_vdev the_vdev;
static struct wlan_roam_scan_offload_params mode;
#define wlan_vdev_get_id(v) 0
#define wlan_vdev_get_pdev(v) (&the_pdev)
#define wlan_vdev_is_up(v) QDF_STATUS_SUCCESS
#define wlan_objmgr_get_vdev_by_id_from_pdev(p, i, d) (&the_vdev)
#define wlan_objmgr_get_vdev_by_id_from_psoc(p, i, d) (&the_vdev)
#define wlan_objmgr_vdev_release_ref(v, d) ((void)0)
#define wlan_cm_get_rso_config(v) (&rso)
#define wlan_cm_get_rrm_cap_ie_data() NULL
#define cm_handle_mlo_rso_state_change(...) QDF_STATUS_SUCCESS
#define qdf_mem_malloc malloc
#define qdf_mem_free free
static sem_t go, done; static int race; /* 1: replace during the copy, 2: copy during the replacement */
static void other(const char *what) {
	struct timespec t;
	sem_post(&go); clock_gettime(CLOCK_REALTIME, &t); t.tv_nsec += 200000000; if (t.tv_nsec >= 1000000000) { t.tv_sec++; t.tv_nsec -= 1000000000; }
	if (!sem_timedwait(&done, &t)) { printf("not excluded: %s\n", what); fflush(stdout); _exit(2); }
}
static void qdf_mem_copy(void *d, const void *s, uint32_t n) {
	if (d == mode.assoc_ie && race == 1) { race = 0; other("the elements are replaced and freed during the copy"); }
	memcpy(d, s, n);
}
static void cm_update_ext_cap_ie_at_source(struct wlan_objmgr_psoc *p, struct element_info *e) {
	if (race == 2) { race = 0; other("the copy runs during the replacement"); }
}
static void cm_update_driver_assoc_ies(struct wlan_objmgr_psoc *, struct wlan_objmgr_vdev *, struct rso_config *, struct wlan_mlme_psoc_ext_obj *, struct wlan_roam_scan_offload_params *);
#define STUB(n, ...) static QDF_STATUS n(struct wlan_objmgr_pdev *p, uint8_t v, uint8_t r __VA_ARGS__) { return QDF_STATUS_SUCCESS; }
STUB(cm_roam_switch_to_deinit) STUB(cm_roam_switch_to_init) STUB(cm_roam_switch_to_rso_stop, , bool *s, bool t) STUB(cm_roam_switch_to_roam_start) STUB(cm_roam_switch_to_roam_sync)
@CODE@
static bool nested;
static void do_copy(void) {
	if (nested) cm_roam_state_change(&the_pdev, 0, WLAN_ROAM_RSO_ENABLED, 0, NULL, false);
	else cm_update_driver_assoc_ies(&the_psoc, &the_vdev, &rso, NULL, &mode);
}
static void do_replace(int fill) {
	static __thread uint8_t b[700]; struct element_info e = { fill * 100, b };
	memset(b, fill, sizeof(b)); cm_update_session_assoc_ie(&the_psoc, 0, &e);
}
static int mode_race;
static void *second(void *x) { task.pid = 2; sem_wait(&go); if (mode_race == 1) do_replace(6); else do_copy(); sem_post(&done); return x; }
static void whole(int want) {
	uint32_t i;
	if (mode.assoc_ie_length != want * 100u) { printf("length %u instead of %d\n", mode.assoc_ie_length, want * 100); exit(5); }
	for (i = 0; i < mode.assoc_ie_length; i++) if (mode.assoc_ie[i] != want) { puts("torn elements"); exit(5); }
}
static void late(int s) { static const char m[] = "deadlock\n"; if (write(1, m, sizeof(m) - 1)) {} _exit(3); }
int main(void) {
	signal(SIGALRM, late); task.pid = 1;
	pthread_mutex_init(&rso.cm_rso_lock.m_lock.m, NULL); rso.cm_rso_lock.cookie = LINUX_LOCK_COOKIE; rso.cm_rso_lock.state = LOCK_RELEASED;
	for (int n = 0; n < 2; n++) for (int r = 0; r < 3; r++) {
		pthread_t t; alarm(5); nested = n; mode_race = r; memset(&mode, 0, sizeof(mode));
		do_replace(3); sem_init(&go, 0, 0); sem_init(&done, 0, 0);
		if (!r) { do_copy(); whole(3); }
		else { pthread_create(&t, NULL, second, NULL); race = r;
			if (r == 1) do_copy(); else do_replace(6);
			pthread_join(t, NULL); whole(r == 1 ? 3 : 6); do_copy(); whole(6); }
		if (rso.cm_rso_lock.refcount || rso.cm_rso_lock.state != LOCK_RELEASED || rso.cm_rso_lock.m_lock.locked) { puts("lock left held"); exit(6); }
	}
	free(rso.assoc_ie.ptr);
	puts("replace and copy excluded in both orders, the holder takes the lock again, 6 cases");
	return 0;
}
'''.replace('#include <unistd.h>', '#include <unistd.h>\n#include <signal.h>')
SWITCH = 'static QDF_STATUS cm_roam_switch_to_rso_enable(struct wlan_objmgr_pdev *p, uint8_t v, uint8_t r) { cm_update_driver_assoc_ies(&the_psoc, &the_vdev, &rso, NULL, &mode); return QDF_STATUS_SUCCESS; }'

def run(mutex, code):
    with tempfile.TemporaryDirectory() as t:
        s = SRC.replace('@LOCK@', lock).replace('@STATUS@', status).replace('@MUTEX@', mutex).replace('@CODE@', code.replace('@SWITCH@', SWITCH))
        subprocess.run(['cc', '-g', '-w', '-fsanitize=address', '-pthread', '-x', 'c', '-o', t + '/t', '-'], input=s, text=True, check=True)
        r = subprocess.run([t + '/t'], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

def cut(s, a, b=''):
    assert a in s, a
    return s.replace(a, b)

rc, out = run(*real); print(out, end='')
if rc: sys.exit(rc)
rc, out = run(cut(real[0], '\t\t(lock->state == LOCK_ACQUIRED)) {\n\t\tlock->refcount++;', '\t\t0) {\n\t\tlock->refcount++;'), real[1])
assert rc == 3 and 'deadlock' in out, ('lock which cannot be taken twice', rc, out); print('planted: a lock which cannot be taken twice: deadlock found')
for f in ('cm_update_driver_assoc_ies', 'cm_update_session_assoc_ie'):
    body = re.search(r'^(?:static )?void ' + f + r'\([^;{]*\)\n\{\n.*?^\}\n', real[1], re.M | re.S)[0]
    m = cut(cut(body, 'cm_roam_acquire_lock(vdev)', 'QDF_STATUS_SUCCESS'), 'cm_roam_release_lock(vdev)', '(void)0')
    rc, out = run(real[0], real[1].replace(body, m)); assert rc == 2, (f, rc, out); print('planted:', f, 'without the lock: found')
