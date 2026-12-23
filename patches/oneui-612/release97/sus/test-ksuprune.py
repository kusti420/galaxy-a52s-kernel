#!/usr/bin/env python3
"""test-ksuprune.py KernelSU/kernel : a bad or early packages.list must not erase root grants.

Compiles the real list parser, prune, boot-completed report and boot_event code of that
tree with stand-ins for the kernel and replays framework stop/start sequences.
Also takes the 5.4 layout (manager/throne_tracker.c, allowlist.c, throne_comm files).
"""
import re, subprocess as sp, sys, tempfile
from pathlib import Path

root = Path(sys.argv[1])


def read(*names):
    for n in names:
        if (root / n).exists():
            return (root / n).read_text()
    sys.exit(f'test-ksuprune: none of {names} in {root}')


def block(s, start):
    """Text from start through the brace block that opens after it."""
    i = s.index('{', start)
    depth = 0
    for j in range(i, len(s)):
        depth += {'{': 1, '}': -1}.get(s[j], 0)
        if not depth:
            return s[start:j + 1]
    raise ValueError(start)


def func(s, pattern, required=True):
    m = re.search(r'^(?:static\s+)?[\w ]+?[\s\*]' + pattern + r'\([^;]*?\)\s*\{', s, re.M)
    if not m:
        if required:
            sys.exit(f'test-ksuprune: {pattern} not found')
        return ''
    return block(s, m.start())


tt = read('manager/throne_tracker.c', 'throne_tracker.c')
al = read('policy/allowlist.c', 'allowlist.c')
be = read('runtime/boot_event.c', 'boot_event.c')
dp = read('supercall/dispatch.c', 'supercalls.c')

structs = ''.join(block(tt, tt.index(f'struct {n} {{')) + ';\n' for n in ('uid_data', 'track_throne_struct')
                  if f'struct {n} {{' in tt)
owner = ''
if 'ksu_framework_completed' in be:
    a = be.index('static DEFINE_MUTEX(ksu_framework_lock);')
    owner = be[a:be.index('bool ksu_framework_completed(void)')] + func(be, 'ksu_framework_completed')
parser = func(tt, 'is_uid_exist') + '\n' + func(tt, 'do_track_throne') + '\n' + func(tt, 'track_throne')
prune = func(al, 'ksu_prune_allowlist')
completed = func(be, 'on_boot_completed')
a = dp.index('case EVENT_BOOT_COMPLETED')
report = 'static void report_boot_completed(void)\n{\n switch (2) {\n ' + block(dp, a).replace(
    'EVENT_BOOT_COMPLETED', '2') + '\n break;\n }\n}\n'

src = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
typedef uint32_t u32;
#define KSU_MAX_PACKAGE_NAME 256
#define PER_USER_RANGE 100000
#define KSU_APP_PROFILE_PRESERVE_UID 9999
#define SYSTEM_PACKAGES_LIST_PATH "l"
#define SYSTEM_PACKAGES_LIST_TMP_PATH "l"
#define TRACK_THRONE_FROM_RENAMEAT 1
#define TRACK_THRONE_PRUNE_ONLY 2
#define TRACK_THRONE_FORCE_SYNCHRONOUS 4
#define GFP_KERNEL 0
#define O_RDONLY 0
#define pr_info(...) ((void)0)
#define pr_warn(...) ((void)0)
#define pr_err(...) ((void)0)

/* lists */
struct list_head { struct list_head *next, *prev; };
#define INIT_LIST_HEAD(h) ((h)->next = (h)->prev = (h))
static void list_add_tail(struct list_head *n, struct list_head *h)
{ n->prev = h->prev; n->next = h; h->prev->next = n; h->prev = n; }
static void list_del(struct list_head *n) { n->prev->next = n->next; n->next->prev = n->prev; }
static int list_empty(const struct list_head *h) { return h->next == h; }
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define list_for_each_entry(p, h, m) for (p = container_of((h)->next, __typeof__(*p), m); &p->m != (h); \
	p = container_of(p->m.next, __typeof__(*p), m))
#define list_for_each_entry_safe(p, n, h, m) for (p = container_of((h)->next, __typeof__(*p), m), \
	n = container_of(p->m.next, __typeof__(*p), m); &p->m != (h); p = n, n = container_of(n->m.next, __typeof__(*p), m))

/* allocation, with failure injection: fail_at counts down */
static int fail_at, live;
static void *kzalloc(size_t n, int f) { if (fail_at && !--fail_at) return NULL; live++; return calloc(1, n); }
static void kfree(const void *p) { if (p) live--; free((void *)p); }
static void strscpy(char *d, const char *s, size_t n) { snprintf(d, n, "%s", s); }
static int kstrtou32(const char *s, int base, u32 *r)
{ char *e; if (!*s) return -EINVAL; unsigned long v = strtoul(s, &e, base); if (*e) return -EINVAL; *r = v; return 0; }

/* /data/system/packages.list, with a read that fails from read_fail_at on */
struct file { int x; };
static struct file the_file;
static const char *content;
static long read_fail_at = -1;
static int open_files;
static struct file *filp_open(const char *p, int f, int m) { open_files++; return &the_file; }
static void filp_close(struct file *f, void *i) { open_files--; }
#define IS_ERR(p) (!(p))
#define PTR_ERR(p) (-2L)
static ssize_t ksu_kernel_read_compat(struct file *f, void *buf, size_t n, loff_t *pos)
{
	size_t len = strlen(content);
	if (read_fail_at >= 0 && *pos >= read_fail_at) return -EINTR;
	if ((size_t)*pos >= len) return 0;
	if (n > len - *pos) n = len - *pos;
	memcpy(buf, content + *pos, n); *pos += n; return n;
}
struct cred { int x; };
static struct cred ksu_cred_s, *ksu_cred = &ksu_cred_s;
#define override_creds(c) (c)
#define revert_creds(c) ((void)(c))

/* manager search */
static int manager_searches, manager_unregisters;
static void ksu_unregister_all_manager(void) { manager_unregisters++; }
static void search_manager(const char *p, int d, struct list_head *l) { manager_searches++; }
static void ksu_run_in_init_if_possible(void (*fn)(void *), void *d) { fn(d); }

/* grants */
struct app_profile { uid_t curr_uid; char key[KSU_MAX_PACKAGE_NAME]; };
struct hlist_node { int x; };
struct perm_data { struct hlist_node list; struct app_profile profile; bool present; };
static struct perm_data grants[8];
static int ngrants, allow_list_count, persists;
static struct perm_data *allow_list;
#define ksu_uid_policy_mutex 0
#define mutex_lock(x) ((void)0)
#define mutex_unlock(x) ((void)0)
#define DEFINE_MUTEX(n) int n __attribute__((unused))
#define hash_for_each_safe(t, i, tmp, np, m) for (i = 0; i < ngrants && (np = &grants[i], (void)tmp, 1); i++) if (np->present)
#define hlist_del_rcu(n) (container_of(n, struct perm_data, list)->present = false)
#define put_perm_data(p) ((void)0)
#define ksu_uid_policy_changed() ((void)0)
#define ksu_uid_policy_notify() ((void)0)
#define smp_mb() ((void)0)
static void ksu_persistent_allow_list(void) { persists++; }

/* processes: task 0 is init, the others come and go with the framework */
#define PF_EXITING 4
struct pid { int refs; };
struct cred_t { bool system_server; };
struct task_struct { unsigned flags; bool killed; struct cred_t cred; struct pid *pid; };
static struct task_struct tasks[8];
static int ntasks = 1;
#define for_each_process(p) for (int i_ = 0; i_ < ntasks && ((p) = &tasks[i_], 1); i_++)
#define __task_cred(p) (&(p)->cred)
#define is_system_server(c) ((c)->system_server)
#define __fatal_signal_pending(p) ((p)->killed)
#define rcu_read_lock() ((void)0)
#define rcu_read_unlock() ((void)0)
#define PIDTYPE_PID 0
static struct pid *get_task_pid(struct task_struct *p, int t) { p->pid->refs++; return p->pid; }
static void put_pid(struct pid *p) { if (p && !--p->refs) free(p); }
static void framework_stop(void) { for (int i = 1; i < ntasks; i++) { tasks[i].flags |= PF_EXITING; tasks[i].cred.system_server = false; } }
static void framework_start(void)
{
	struct pid *p = calloc(1, sizeof(*p)); p->refs = 1;
	assert(ntasks < 8);
	tasks[ntasks++] = (struct task_struct){ .cred = { true }, .pid = p };
}

static bool ksu_boot_completed, ksu_late_loaded;
#define ksu_selinux_hide_drop_backup_if_unused() ((void)0)
#define susfs_start_sdcard_monitor_fn() ((void)0)
static void track_throne(unsigned int flags);
''' + structs + owner + prune + '\n' + parser.replace('void track_throne(', 'static void track_throne(') + '\n' + completed + '\n' + report + r'''

#define L(p, u) p " " u " 0 /data/user/0/" p " default:targetSdkVersion=35 none 0 1 @system\n"
#define SHELL L("com.android.shell", "2000")
#define APPA L("a.kept", "10100")
#define APPB L("b.gone", "10101")
#define MGR L("m.manager", "10102")
static const char *full = SHELL APPA APPB MGR;
static const char *without_b = SHELL APPA MGR;

static int failures;
static void check(bool ok, const char *what) { if (!ok) { printf("FAIL: %s\n", what); failures++; } }
static void grant(uid_t uid, const char *key)
{ struct perm_data *g = &grants[ngrants++]; g->present = true; g->profile.curr_uid = uid; strcpy(g->profile.key, key); }
static bool has(const char *key)
{ for (int i = 0; i < ngrants; i++) if (grants[i].present && !strcmp(grants[i].profile.key, key)) return true; return false; }
static int count(void) { int n = 0; for (int i = 0; i < ngrants; i++) n += grants[i].present; return n; }
static void reset_grants(void)
{
	ngrants = 0; grant(2000, "com.android.shell"); grant(10100, "a.kept"); grant(10101, "b.gone");
	grant(KSU_APP_PROFILE_PRESERVE_UID, "$");
}
/* system_server renames a new packages.list into place */
static void list_written(const char *c) { content = c; track_throne(TRACK_THRONE_FORCE_SYNCHRONOUS); }

static void bad_list(const char *c, long fail_read, int fail_alloc, const char *what)
{
	char msg[160];
	reset_grants(); read_fail_at = fail_read; fail_at = fail_alloc;
	int unreg = manager_unregisters, p = persists;
	list_written(c);
	read_fail_at = -1; fail_at = 0;
	snprintf(msg, sizeof(msg), "%s: grants erased (%d of 4 left)", what, count());
	check(count() == 4 && persists == p, msg);
	snprintf(msg, sizeof(msg), "%s: managers unregistered", what);
	check(manager_unregisters == unreg, msg);
}

int main(void)
{
	/* first boot: nothing may be pruned before boot-completed */
	framework_start(); reset_grants();
	list_written(SHELL);
	check(count() == 4, "first boot: pruned before boot completed");
	check(manager_searches == 1, "first boot: no manager search");
	content = full; report_boot_completed();
	check(count() == 4, "boot completed with a full list: grant erased");

	/* positive: a real uninstall removes that grant only, manager search runs */
	int s = manager_searches;
	list_written(without_b);
	check(!has("b.gone") && count() == 3, "uninstall while up: grant not removed");
	check(has("$"), "default profile removed");
	check(manager_searches == s + 1, "no manager search on a list change");

	/* bad input while the framework is up */
	bad_list("", -1, 0, "empty list");
	bad_list("com.android.shell 2000 0 /data", -1, 0, "one cut line");
	bad_list(SHELL "a.kept 101", -1, 0, "cut inside the second line");
	bad_list(SHELL APPA "b.gone 10101 0 /da", -1, 0, "cut last line");
	bad_list(SHELL "garbage\n" APPA APPB, -1, 0, "line without uid");
	bad_list(SHELL "a.kept xx 0 /d\n" APPA, -1, 0, "uid not a number");
	bad_list(SHELL "a.kept\n10100 0 /d\n" APPB, -1, 0, "line split in two");
	bad_list(full, 0, 0, "dying writer, first read -EINTR");
	bad_list(full, strlen(SHELL), 0, "dying writer, -EINTR after the first line");
	bad_list(full, strlen(SHELL APPA) + 5, 0, "dying writer, -EINTR inside a line");
	bad_list(full, -1, 2, "allocation failure in the parser");

	/* framework restart without reboot */
	reset_grants(); content = full; report_boot_completed();
	framework_stop();
	list_written(SHELL);
	check(count() == 4, "framework down: grants erased");
	framework_start();
	list_written(SHELL APPA);
	check(count() == 4, "restarted, not yet completed: incomplete list pruned grants");
	s = manager_searches;
	list_written(without_b);
	check(has("b.gone"), "restarted, not yet completed: pruned");
	check(manager_searches == s + 1, "restarted: no manager search");
	s = manager_searches;
	report_boot_completed();
	check(!has("b.gone") && count() == 3, "uninstall made while pruning was not allowed: grant stays after boot-completed");
	check(manager_searches == s + 1, "boot-completed after a restart: no manager search");

	/* a system_server that is being killed is not a completed framework */
	reset_grants(); content = full; report_boot_completed();
	tasks[ntasks - 1].killed = true;
	list_written(SHELL);
	check(count() == 4, "system_server being killed: grants erased");

	/* crash restart: the old one is gone, the new one has not reported */
	framework_stop(); framework_start(); reset_grants();
	list_written(SHELL);
	check(count() == 4, "new system_server after a crash: grants erased");

	/* a reused uid does not keep the removed app's grant */
	content = SHELL APPA L("c.new", "10101") MGR; report_boot_completed();
	check(!has("b.gone"), "reused uid: the removed app's grant survived");

	/* no system_server can be identified: unknown state keeps the grants */
	framework_stop(); reset_grants(); content = SHELL; report_boot_completed(); list_written(SHELL);
	check(count() == 4, "no system_server: grants erased");

	/* track_throne itself without memory */
	framework_start(); reset_grants(); content = full; report_boot_completed();
	if (getenv("OOM_TTS")) { fail_at = 1; track_throne(TRACK_THRONE_FORCE_SYNCHRONOUS); fail_at = 0; check(count() == 4, "no memory: grants erased"); }

	check(open_files == 0, "a list file was left open");
	printf("%s: %d failed checks\n", failures ? "FAIL" : "PASS", failures);
	return !!failures;
}
'''

with tempfile.TemporaryDirectory() as t:
    exe = t + '/t'
    sp.run(['cc', '-g', '-Wno-unused', '-Wno-multichar', '-x', 'c', '-', '-o', exe], input=src, text=True, check=True)
    rc = sp.run([exe], env={'OOM_TTS': '1'} if 'if (!tts)' in tt else {}).returncode
sys.exit(bool(rc))
