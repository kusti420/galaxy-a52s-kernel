"""Run the FastRPC map lifetime code against host stubs under ASan.

Run python3 test_dma_handle_maps.py [DIRECTORY WITH adsprpc.c]
The map, argument, send, wait and completion functions are taken from the driver.
dma-buf, the SMMU, the DSP link and the scheduler are simulated. The stubs fail
when a DSP call is made under map_mutex. Every case ends with a process exit and
must leave no map and no dma-buf reference behind. The locks are real: the
threads_ cases run a response against its collector, also under
ThreadSanitizer. They do not cover the flags the wait loop reads without a lock.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

here = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
src = (here / 'adsprpc.c').read_text()


def function(name, optional=False):
    m = re.search(r'^static [^;{}()]*\b' + name + r'\([^;{}]*\)\n\{', src, re.M)
    if not m:
        assert optional, name
        return ''
    return src[m.start():src.index('\n}', m.start()) + 3]


def block(start, end='\n};\n'):
    i = src.index(start)
    return src[i:src.index(end, i) + len(end)]


def macro(name):
    m = re.search(r'^#define ' + name + r'\b(?:.*\\\n)*.*\n', src, re.M)
    assert m, name
    return m.group(0)


code = r'''
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <linux/ioctl.h>
typedef uint64_t u64; typedef uint32_t u32; typedef int64_t s64; typedef uint8_t u8;
#define __user
#define pr_err(...) ((void)0)
#define pr_warn(...) ((void)0)
#define pr_info(...) ((void)0)
#define pr_debug(...) ((void)0)
#define fallthrough ((void)0)
#define timespec64 timespec
#define ERESTARTSYS 512
#define PAGE_SHIFT 12
#define PAGE_SIZE 4096UL
#define PAGE_MASK (~(PAGE_SIZE - 1))
#define ALIGN(x, a) (((x) + (a) - 1) & ~((__typeof__(x))(a) - 1))
static bool IS_ERR_OR_NULL(const void *p) { return !p || (unsigned long)p >= (unsigned long)-4095; }
#define PTR_ERR(p) ((long)(p))
#define READ_ONCE(x) (*(volatile __typeof__(x) *)&(x))
#define GFP_KERNEL 0
#define kzalloc(n, f) calloc(1, n)
#define kfree free
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
struct hlist_node { struct hlist_node *next, **pprev; };
struct hlist_head { struct hlist_node *first; };
struct list_head { struct list_head *next, *prev; };
static void INIT_HLIST_NODE(struct hlist_node *n) { n->next = NULL; n->pprev = NULL; }
static bool hlist_unhashed(struct hlist_node *n) { return !n->pprev; }
static void hlist_del_init(struct hlist_node *n)
{
	if (!n->pprev)
		return;
	*n->pprev = n->next;
	if (n->next)
		n->next->pprev = n->pprev;
	INIT_HLIST_NODE(n);
}
static void hlist_add_head(struct hlist_node *n, struct hlist_head *h)
{
	assert(!n->pprev);
	n->next = h->first;
	if (h->first)
		h->first->pprev = &n->next;
	h->first = n;
	n->pprev = &h->first;
}
#define hlist_for_each_entry_safe(p, n, h, m) \
	for (n = (h)->first; \
	     n && (p = container_of(n, __typeof__(*p), m), n = n->next, 1); )
/* a lock has to be balanced and not taken twice by one thread */
struct mutex { pthread_mutex_t m; int owner; };
typedef struct mutex spinlock_t;
static __thread int self;
static int next_thread;
static bool held(struct mutex *l) { return self && __atomic_load_n(&l->owner, __ATOMIC_RELAXED) == self; }
static void lock(struct mutex *l)
{
	if (!self)
		self = __atomic_add_fetch(&next_thread, 1, __ATOMIC_RELAXED);
	assert(!held(l));
	pthread_mutex_lock(&l->m);
	__atomic_store_n(&l->owner, self, __ATOMIC_RELAXED);
}
static void unlock(struct mutex *l)
{
	assert(held(l));
	__atomic_store_n(&l->owner, 0, __ATOMIC_RELAXED);
	pthread_mutex_unlock(&l->m);
}
#define mutex_lock(m) lock(m)
#define mutex_unlock(m) unlock(m)
#define spin_lock(l) lock(l)
#define spin_unlock(l) unlock(l)
#define spin_lock_irqsave(l, f) (lock(l), (void)(f))
#define spin_unlock_irqrestore(l, f) (unlock(l), (void)(f))
typedef struct { s64 v; } atomic64_t;
static s64 atomic64_inc_return(atomic64_t *a) { return __atomic_add_fetch(&a->v, 1, __ATOMIC_SEQ_CST); }
static s64 atomic64_read(atomic64_t *a) { return __atomic_load_n(&a->v, __ATOMIC_RELAXED); }
typedef struct { int v; } atomic_t;
#define atomic_read(a) __atomic_load_n(&(a)->v, __ATOMIC_RELAXED)
#define atomic_add(n, a) __atomic_add_fetch(&(a)->v, n, __ATOMIC_SEQ_CST)
#define atomic_sub(n, a) __atomic_sub_fetch(&(a)->v, n, __ATOMIC_SEQ_CST)
static void INIT_LIST_HEAD(struct list_head *h) { h->next = h->prev = h; }
static void list_add_tail(struct list_head *n, struct list_head *h)
{
	n->next = h; n->prev = h->prev; h->prev->next = n; h->prev = n;
}
static void list_del_init(struct list_head *n)
{
	n->prev->next = n->next; n->next->prev = n->prev; INIT_LIST_HEAD(n);
}
#define list_for_each_entry_safe(p, n, h, m) \
	for (p = container_of((h)->next, __typeof__(*p), m); \
	     &p->m != (h) && (n = container_of(p->m.next, __typeof__(*p), m), 1); p = n)
#define preempt_disable() ((void)0)
#define preempt_enable() ((void)0)
#define udelay(n) ((void)0)
#define rmb() ((void)0)
#define dma_rmb() ((void)0)
#define wake_up_interruptible(q) ((void)0)
/* nothing else runs: a wait that is not over yet never ends */
#define wait_event_interruptible(q, c) (assert(c), 0)
typedef int wait_queue_head_t;
struct completion { int done; };
static void complete(struct completion *c) { __atomic_add_fetch(&c->done, 1, __ATOMIC_RELEASE); }
static bool try_wait_for_completion(struct completion *c)
{
	if (!__atomic_load_n(&c->done, __ATOMIC_ACQUIRE))
		return false;
	__atomic_sub_fetch(&c->done, 1, __ATOMIC_ACQUIRE);
	return true;
}
static void wait_for_completion(struct completion *c) { assert(try_wait_for_completion(c)); }
static int wait_for_completion_interruptible(struct completion *c) { wait_for_completion(c); return 0; }
static void ktime_get_real_ts64(struct timespec *t) { }
typedef uint64_t dma_addr_t;
struct scatterlist { dma_addr_t addr; size_t len; };
struct sg_table { struct scatterlist *sgl; int nents; };
#define sg_dma_address(s) ((s)->addr)
#define sg_dma_len(s) ((s)->len)
#define for_each_sg(l, s, n, i) for (i = 0, s = l; i < (n); i++, s++)
struct device { int x; };
struct dma_buf { int refs, fd; };
struct dma_buf_attachment { unsigned long dma_map_attrs; struct dma_buf *buf; };
struct ion_handle;
static int buffers, attached;
#define BAD_FD 999
static struct dma_buf *dma_buf_get(int fd)
{
	struct dma_buf *b;

	if (fd == BAD_FD)
		return (void *)-EBADF;
	b = calloc(1, sizeof(*b)); b->fd = fd; buffers++;
	return b;
}
static void dma_buf_put(struct dma_buf *b) { buffers--; free(b); }
static int fail_attach;
static struct dma_buf_attachment *dma_buf_attach(struct dma_buf *b, struct device *d)
{
	struct dma_buf_attachment *a;

	if (fail_attach)
		return (void *)-ENOMEM;
	a = calloc(1, sizeof(*a)); a->buf = b; attached++;
	return a;
}
static void dma_buf_detach(struct dma_buf *b, struct dma_buf_attachment *a) { attached--; free(a); }
static struct sg_table *dma_buf_map_attachment(struct dma_buf_attachment *a, int dir)
{
	struct sg_table *t = calloc(1, sizeof(*t) + sizeof(struct scatterlist));

	t->sgl = (void *)&t[1]; t->nents = 1;
	t->sgl->addr = (uint64_t)a->buf->fd << 20; t->sgl->len = 65536;
	return t;
}
static void dma_buf_unmap_attachment(struct dma_buf_attachment *a, struct sg_table *t, int dir) { free(t); }
#define dma_buf_begin_cpu_access(...) ((void)0)
#define dma_buf_end_cpu_access(...) ((void)0)
#define dma_buf_begin_cpu_access_partial(...) ((void)0)
#define dma_buf_end_cpu_access_partial(...) ((void)0)
static int fastrpc_dma_buf_get_flags(struct dma_buf *b, unsigned long *f) { *f = 1; return 0; }
#define dma_buf_get_flags fastrpc_dma_buf_get_flags
#define DMA_BIDIRECTIONAL 0
#define DMA_TO_DEVICE 1
#define DMA_FROM_DEVICE 2
#define DMA_ATTR_SKIP_CPU_SYNC 1
#define DMA_ATTR_DELAYED_UNMAP 2
#define DMA_ATTR_EXEC_MAPPING 4
#define DMA_ATTR_SKIP_ZEROING 8
#define DMA_ATTR_NO_KERNEL_MAPPING 16
#define ION_FLAG_CACHED 1
#define ION_FLAG_SECURE (1UL << 31)
#define PERM_READ 4
#define PERM_WRITE 2
#define PERM_EXEC 1
#define VMID_HLOS 3
static int hyp_assign_phys(u64 p, u64 s, int *a, int b, int *c, int *d, int e) { return 0; }
static s64 getnstimediff(struct timespec *t) { return 0; }
static bool msm_minidump_enabled(void) { return false; }
static void dma_free_attrs(struct device *d, size_t s, void *v, dma_addr_t p, unsigned long a) { }
#define trace_fastrpc_dma_free(...) ((void)0)
#define trace_fastrpc_dma_map(...) ((void)0)
#define trace_fastrpc_dma_unmap(...) ((void)0)
#define trace_fastrpc_dma_alloc(...) ((void)0)
#define trace_fastrpc_context_free(...) ((void)0)
#define trace_fastrpc_context_complete(...) ((void)0)
#define trace_fastrpc_rpmsg_send(...) ((void)0)
#define trace_fastrpc_rpmsg_response(...) ((void)0)
#define trace_fastrpc_perf_counters(...) ((void)0)
#define dev_name(d) "host"
struct vm_area_struct { uintptr_t vm_start; };
static struct vm_area_struct host_vma;
static struct task { void *mm; int pid; char comm[4]; } task, *current = &task;
#define mmap_read_lock(m) ((void)0)
#define mmap_read_unlock(m) ((void)0)
#define down_read(m) ((void)0)
#define up_read(m) ((void)0)
#define find_vma(m, a) (host_vma.vm_start = (a) & PAGE_MASK, &host_vma)
static unsigned long copy_from_user(void *d, const void *s, size_t n) { memcpy(d, s, n); return 0; }
static int fail_copy;
static unsigned long copy_to_user(void *d, const void *s, size_t n)
{
	if (fail_copy)
		return n;
	memcpy(d, s, n);
	return 0;
}
#define VERIFY(err, val) do { if (!(val)) { (err) = (err) == 0 ? -1 : (err); } } while (0)
#include "adsprpc_shared.h"
'''
# older sources keep these beside the driver code, newer ones in the header
header = (here / 'adsprpc_shared.h').read_text()
for name in ('FASTRPC_DMAHANDLE_NOMAP', 'FASTRPC_MAP_DMA_HANDLE', 'BALIGN', 'M_FDLIST',
             'M_CRCLIST', 'M_KERNEL_PERF_LIST', 'M_DSP_PERF_LIST', 'DEBUG_PRINT_SIZE_LIMIT',
             'FASTRPC_CTX_MAGIC', 'FASTRPC_CTX_MAX', 'SESSION_ID_INDEX', 'PERF_END', 'PERF',
             'GET_COUNTER', 'FASTRPC_STATIC_HANDLE_MAX', 'GET_TABLE_IDX_FROM_CTXID',
             'FASTRPC_CTX_TABLE_IDX_POS', 'FASTRPC_CTX_TABLE_IDX_MASK',
             'ADSP_DOMAIN_ID', 'NUM_CHANNELS', 'CONTEXT_PD_CHECK', 'FASTRPC_RSP_VERSION2',
             'FASTRPC_CTX_JOBID_POS', 'FASTRPC_EARLY_WAKEUP_POLL', 'FASTRPC_POLL_TIME',
             'FASTRPC_POLL_TIME_WITHOUT_PREEMPT', 'FASTRPC_USER_EARLY_HINT_TIMEOUT'):
    if re.search(r'^#define ' + name + r'\b', src, re.M):
        code += macro(name)
    else:
        assert re.search(r'^#define\s+' + name + r'\b|\b' + name + r'\b', header), name
code += block('enum fastrpc_msg_type {') + block('enum fastrpc_buf_type {') + block('enum fastrpc_perfkeys {')
code += r'''
struct fastrpc_file; struct fastrpc_apps;
struct fastrpc_perf { uint64_t count; };
struct fastrpc_ctx_lst { struct hlist_head pending, interrupted; uint32_t num_active_ctxs; struct list_head async_queue; };
struct fastrpc_smmu { struct device *dev; int cb, enabled, faults, secure, coherent; };
struct fastrpc_session_ctx { struct device *dev; struct fastrpc_smmu smmu; int used; };
struct fastrpc_buf { void *virt; uint64_t phys; size_t size; };
struct rpmsg_device { void *ept; };
struct smq_invoke_ctx;
struct fastrpc_channel_ctx {
	int vmid, secure; uint64_t ssrcount; struct mutex smd_mutex, rpmsg_mutex;
	struct rpmsg_device *rpdev; spinlock_t ctxlock; struct smq_invoke_ctx *ctxtable[1024];
};
struct fastrpc_apps {
	struct fastrpc_channel_ctx *channel; spinlock_t hlock; struct hlist_head maps;
	struct device *dev; size_t max_size_limit; int duplicate_rsp_err_cnt;
};
static struct fastrpc_channel_ctx gcinfo[NUM_CHANNELS];
static struct fastrpc_apps gfa = {.channel = gcinfo, .max_size_limit = 1 << 30};
struct fastrpc_file {
	spinlock_t hlock; struct hlist_head maps; struct fastrpc_ctx_lst clst;
	struct fastrpc_session_ctx *sctx, *secsctx; struct fastrpc_apps *apps;
	uint32_t profile; int cid, tgid, pd, sessionid, dsp_proc_init; uint64_t ssrcount;
	struct mutex map_mutex, internal_map_mutex; atomic64_t rsp_seq;
	spinlock_t aqlock; atomic_t async_queue_job_count; wait_queue_head_t async_wait_queue; int file_close;
};
'''
code += block('struct overlap {') + block('struct smq_invoke_ctx {') + block('struct fastrpc_mmap {')
code += macro('K_COPY_FROM_USER') + macro('K_COPY_TO_USER')
if 'K_COPY_TO_USER_WITHOUT_ERR' not in header:
    code += macro('K_COPY_TO_USER_WITHOUT_ERR')
code += r'''
static int fail_alloc;
static int fastrpc_buf_alloc(struct fastrpc_file *fl, size_t size, unsigned long a,
			     uint32_t f, int type, struct fastrpc_buf **out)
{
	if (fail_alloc)
		return -ENOBUFS;
	*out = calloc(1, sizeof(**out));
	(*out)->virt = aligned_alloc(4096, ALIGN(size, 4096UL));
	(*out)->phys = 1 << 30; (*out)->size = size;
	return 0;
}
static void fastrpc_buf_free(struct fastrpc_buf *b, int cache)
{
	if (b)
		free(b->virt);
	free(b);
}
static int fastrpc_alloc_cma_memory(dma_addr_t *p, void **v, size_t s, unsigned long a) { return -ENOMEM; }
static int fastrpc_minidump_add_region(struct fastrpc_mmap *m) { return 0; }
static int fastrpc_minidump_remove_region(struct fastrpc_mmap *m) { return 0; }
static int fastrpc_session_alloc(struct fastrpc_channel_ctx *c, int s, struct fastrpc_session_ctx **o) { return -EUSERS; }
static void fastrpc_pm_awake(struct fastrpc_file *fl, int s) { }
static void fastrpc_update_invoke_count(uint32_t h, uint64_t *c, struct timespec64 *t) { }
static int get_cid_from_rpdev(struct rpmsg_device *d) { return 3; }
#define fastrpc_update_rxmsg_buf(...) ((void)0)
static int64_t get_timestamp_in_ns(void) { return 0; }
#define fastrpc_update_txmsg_buf(...) ((void)0)
static struct fastrpc_file *user;
#define dsp_call() assert(!held(&user->map_mutex))
static int fail_send, fail_dsp;
static int rpmsg_send(void *e, void *m, int n) { dsp_call(); return fail_send; }
static int fastrpc_mem_map_to_dsp(struct fastrpc_file *fl, int fd, int off, uint32_t fl2,
	uintptr_t va, uint64_t phys, size_t size, uintptr_t *raddr)
{ dsp_call(); *raddr = 0x5000 + fd; return fail_dsp; }
static int fastrpc_mem_unmap_to_dsp(struct fastrpc_file *fl, int fd, uint32_t f,
	uintptr_t va, uint64_t phys, size_t size) { dsp_call(); return fail_dsp; }
static void fastrpc_mmap_add_global(struct fastrpc_mmap *m) { abort(); }
'''
for name in ('buf_page_start', 'buf_page_offset', 'buf_page_size', 'buf_num_pages',
             'ptr_to_uint64', 'uint64_to_ptr'):
    text = re.search(r'^static inline [^;{}()]*\b' + name + r'\([^)]*\)\n\{.*?\n\}\n', src, re.M | re.S)
    code += text.group(0) if text else ''
for name, optional in (('fastrpc_mmap_add', 0), ('fastrpc_mmap_find', 0), ('fastrpc_mmap_remove', 0),
                       ('fastrpc_mmap_free', 0), ('fastrpc_mmap_create', 0),
                       ('fastrpc_ctx_rsp_seq', 1), ('fastrpc_ctx_put_dma_handles', 1),
                       ('fastrpc_return_dma_handle', 1), ('fastrpc_ctx_end_dma_handles', 1),
                       ('context_free', 0), ('fastrpc_queue_completed_async_job', 0),
                       ('context_notify_user', 0), ('fastrpc_notify_users', 0),
                       ('fastrpc_rpmsg_callback', 0), ('get_args', 0), ('put_args', 0), ('inv_args', 0),
                       ('poll_on_early_response', 0), ('fastrpc_wait_for_response', 0),
                       ('fastrpc_wait_for_completion', 0), ('fastrpc_wait_on_async_queue', 0),
                       ('context_save_interrupted', 0), ('context_restore_interrupted', 0),
                       ('fastrpc_context_list_dtor', 0),
                       ('fastrpc_invoke_send', 0), ('fastrpc_internal_munmap_fd', 0),
                       ('fastrpc_internal_mem_map', 0), ('fastrpc_internal_mem_unmap', 0)):
    code += function(name, optional)
exit_loop = function('fastrpc_file_free')
exit_loop = exit_loop[exit_loop.index('\tmutex_lock(&fl->map_mutex);'):]
exit_loop = exit_loop[:exit_loop.index('\tmutex_unlock(&fl->map_mutex);\n') + 33]
code += '''
static void process_exit(struct fastrpc_file *fl)
{
	struct fastrpc_mmap *map = NULL, *lmap = NULL;
	struct hlist_node *n = NULL;

''' + exit_loop + '}\n'
code += r'''
static struct device dev;
static struct rpmsg_device link;
static struct fastrpc_session_ctx session = {.dev = &dev, .smmu = {.dev = &dev, .cb = 1, .enabled = 1}};
static struct fastrpc_file file = {.sctx = &session, .apps = &gfa, .dsp_proc_init = 1, .cid = 3};

static int mapped(void)
{
	struct fastrpc_mmap *m;
	struct hlist_node *n;
	int count = 0;

	hlist_for_each_entry_safe(m, n, &file.maps, hn) {
		assert(m->refs > 0);
		count++;
	}
	return count;
}

static uint64_t jobs;
/* what context_alloc prepares, for nbufs output buffers and nh handles */
static struct smq_invoke_ctx *begin(int nbufs, int nh, const int *fds, void *va)
{
	int i, n = nbufs + nh;
	struct smq_invoke_ctx *c = calloc(1, sizeof(*c) + n * (sizeof(void *) * 2 +
		sizeof(remote_arg_t) + sizeof(int) * 2 + sizeof(struct overlap)));

	c->fl = &file; c->sc = REMOTE_SCALARS_MAKEX(0, 2, 0, nbufs, nh, 0);
	c->maps = (void *)&c[1];
	c->overps = (void *)&c->maps[n];
	c->lpra = (void *)&c->overps[n];
	c->overs = (void *)&c->lpra[n];
	c->fds = (void *)&c->overs[n];
	c->attrs = (void *)&c->fds[n];
	for (i = 0; i < n; i++) {
		c->fds[i] = fds[i];
		c->overs[i].raix = i;
		c->overps[i] = &c->overs[i];
		if (i < nbufs) {
			c->lpra[i].buf.pv = va;
			c->lpra[i].buf.len = 64;
			c->overs[i].mend = (uintptr_t)va + 64;
			c->overs[i].mstart = (uintptr_t)va;
			c->attrs[i] = FASTRPC_ATTR_NOVA;
		}
	}
	c->magic = FASTRPC_CTX_MAGIC;
	for (i = 0; gcinfo[3].ctxtable[i]; i++)
		assert(i < FASTRPC_CTX_MAX - 1);
	gcinfo[3].ctxtable[i] = c;
	c->ctxid = (++jobs << FASTRPC_CTX_JOBID_POS) | (i << FASTRPC_CTX_TABLE_IDX_POS);
	hlist_add_head(&c->hn, &file.clst.pending);
	file.clst.num_active_ctxs++;
	return c;
}
static struct smq_invoke_ctx *start(int nh, const int *fds) { return begin(0, nh, fds, NULL); }
static int args(struct smq_invoke_ctx *c) { return get_args(0, c); }
/* the page list tells the DSP where each handle is */
static void send_ok(struct smq_invoke_ctx *c)
{
	int i, n = REMOTE_SCALARS_LENGTH(c->sc);
	struct smq_phy_page *p;

	assert(!args(c));
	p = smq_phy_page_start(c->sc, smq_invoke_buf_start(c->rpra, c->sc));
	for (i = 0; i < n; i++)
		assert(c->fds[i] == -1 || (p[i].addr & 0xffffffff) == (uint64_t)c->fds[i] << 20);
	assert(!fastrpc_invoke_send(c, 0, 100));
}
static uint64_t *fdlist(struct smq_invoke_ctx *c)
{
	int n = REMOTE_SCALARS_LENGTH(c->sc);

	return (void *)(smq_phy_page_start(c->sc, smq_invoke_buf_start(c->rpra, c->sc)) + n);
}
static void respond(struct smq_invoke_ctx *c, int fd)
{
	if (fd)
		fdlist(c)[0] = fd;
	context_notify_user(c, 0, NORMAL_RESPONSE, 0);
}
static int collect(struct smq_invoke_ctx *c) { int e = put_args(0, c, NULL); context_free(c); return e; }
static void done(struct smq_invoke_ctx *c, int fd) { respond(c, fd); assert(!collect(c)); }
static int user_map(int fd, int attr)
{
	struct fastrpc_ioctl_mem_map m = {0};

	m.m.fd = fd; m.m.length = 4096; m.m.attrs = attr; m.m.flags = FASTRPC_MAP_FD;
	return fastrpc_internal_mem_map(&file, &m);
}
static int user_unmap(int fd)
{
	struct fastrpc_ioctl_mem_unmap m = {0};

	m.um.fd = fd; m.um.length = 4096; m.um.vaddr = 0x5000 + fd;
	return fastrpc_internal_mem_unmap(&file, &m);
}
#define FDS(...) ((const int[]){__VA_ARGS__})

static void same_handle_twice_then_bad(void)
{
	struct smq_invoke_ctx *a = start(3, FDS(5, 5, BAD_FD));

	assert(args(a)); context_free(a); assert(mapped() == 0);
}
static void held_by_other_invoke(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(2, FDS(5, BAD_FD));

	send_ok(a);
	assert(args(b)); context_free(b); assert(mapped() == 1);
	done(a, 5); assert(mapped() == 0);
}
static void held_by_dsp(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(2, FDS(5, BAD_FD));

	send_ok(a); done(a, 0); assert(mapped() == 1);
	assert(args(b)); context_free(b); assert(mapped() == 1);
	a = start(0, NULL); send_ok(a); done(a, 5); assert(mapped() == 0);
}
static void bad_handle_first(void)
{
	struct smq_invoke_ctx *a = start(3, FDS(BAD_FD, 5, 6));

	assert(args(a)); context_free(a); assert(mapped() == 0);
}
static void all_good(void)
{
	struct smq_invoke_ctx *a = start(4, FDS(5, 6, 5, -1));

	send_ok(a); assert(mapped() == 2);
	fdlist(a)[1] = 6; done(a, 5); assert(mapped() == 0);
}
static void dsp_keeps_handle(void)
{
	struct smq_invoke_ctx *a;
	int i;

	for (i = 0; i < 5; i++) {
		a = start(1, FDS(5)); send_ok(a); done(a, 0); assert(mapped() == 1);
	}
	assert(user_unmap(5)); assert(mapped() == 1);
	a = start(1, FDS(6)); send_ok(a); done(a, 5); assert(mapped() == 1);
}
static void return_while_second_in_flight(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(1, FDS(5));

	send_ok(a); send_ok(b);
	done(a, 5); assert(mapped() == 1);
	done(b, 5); assert(mapped() == 0);
}
static void return_between_args_and_send(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(1, FDS(5));

	send_ok(a); assert(!args(b));
	done(a, 5); assert(mapped() == 1);
	assert(!fastrpc_invoke_send(b, 0, 100)); done(b, 5); assert(mapped() == 0);
}
/* the DSP answers A, then returns the fd with B, but B's thread runs first */
static void return_collected_before_older_response(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(0, NULL);

	send_ok(a); send_ok(b); respond(a, 0); respond(b, 5);
	assert(!collect(b)); assert(mapped() == 1);
	assert(!collect(a)); assert(mapped() == 0);
}
/* B returns the fd, then the DSP takes it again for A, whose thread runs first */
static void older_return_keeps_newer_hold(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(0, NULL);

	send_ok(b); send_ok(a); respond(b, 5); respond(a, 0);
	assert(!collect(a)); assert(!collect(b)); assert(mapped() == 1);
	a = start(0, NULL); send_ok(a); done(a, 5); assert(mapped() == 0);
}
static void user_mapping_outlives_return(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	assert(!user_map(5, 0)); send_ok(a);
	assert(user_unmap(5));
	done(a, 5); assert(mapped() == 1);
	assert(!user_unmap(5)); assert(mapped() == 0);
}
static void failed_unmap_keeps_map(void)
{
	assert(!user_map(5, 0));
	fail_dsp = -EIO; assert(user_unmap(5)); fail_dsp = 0; assert(mapped() == 1);
	assert(!user_unmap(5)); assert(mapped() == 0);
}
static void buffer_ends_before_handle(void)
{
	struct smq_invoke_ctx *a = begin(1, 0, FDS(5), NULL), *b = start(1, FDS(5));

	send_ok(a); send_ok(b); assert(mapped() == 1);
	done(a, 0); assert(mapped() == 1);
	done(b, 5); assert(mapped() == 0);
}
static void keep_map(void)
{
	struct fastrpc_ioctl_munmap_fd u = {.fd = 5, .len = 4096};

	assert(!user_map(5, FASTRPC_ATTR_KEEP_MAP));
	assert(user_unmap(5));
	assert(!fastrpc_internal_munmap_fd(&file, &u)); assert(mapped() == 1);
	assert(!user_unmap(5)); assert(mapped() == 0);
}
static void failed_keep_map(void)
{
	fail_attach = 1; assert(user_map(5, FASTRPC_ATTR_KEEP_MAP)); fail_attach = 0;
	assert(mapped() == 0);
}
static void failure_after_handles(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	fail_alloc = 1; assert(args(a)); fail_alloc = 0; context_free(a); assert(mapped() == 0);
}
static void failed_send(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	assert(!args(a)); fail_send = -EAGAIN;
	assert(fastrpc_invoke_send(a, 0, 100)); fail_send = 0;
	context_free(a); assert(mapped() == 0);
}
static void failed_copy_out(void)
{
	char out[64];
	struct smq_invoke_ctx *a = begin(1, 1, FDS(-1, 5), out);

	assert(!args(a)); assert(!fastrpc_invoke_send(a, 0, 100));
	fail_copy = 1; respond(a, 5); assert(collect(a) == -EFAULT); fail_copy = 0;
	assert(mapped() == 0);
}
static void unknown_fd_returned(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	assert(!user_map(7, 0)); send_ok(a);
	fdlist(a)[1] = 7; fdlist(a)[2] = 5; done(a, 5); assert(mapped() == 1);
	assert(!user_unmap(7)); assert(mapped() == 0);
}
static void restart_without_response(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	send_ok(a); a->is_work_done = true; a->retval = -ECONNRESET;
	assert(!collect(a)); assert(mapped() == 1);
}
static void interrupted_then_restored(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(1, FDS(5));

	/* the context keeps its handles while its thread is away */
	send_ok(a); send_ok(b); done(b, 5); assert(mapped() == 1);
	done(a, 5); assert(mapped() == 0);
}
static void exit_with_leftovers(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(2, FDS(5, 6)), *c = start(1, FDS(8));

	assert(!user_map(7, FASTRPC_ATTR_KEEP_MAP));
	send_ok(a); done(a, 0); send_ok(b); assert(!args(c)); assert(mapped() == 4);
	/* fastrpc_context_list_dtor */
	context_free(b); context_free(c);
}

/* a response message from the DSP, through the driver callback */
static int answer(uint64_t ctxid, int retval, int flags)
{
	struct smq_invoke_rspv2 r = {.ctx = ctxid, .retval = retval, .flags = flags,
				     .version = FASTRPC_RSP_VERSION2};

	return fastrpc_rpmsg_callback(&link, &r, sizeof(r), NULL, 0);
}
static struct smq_invoke_ctx *start_async(int nbufs, int nh, const int *fds, void *va)
{
	struct smq_invoke_ctx *c = begin(nbufs, nh, fds, va);

	c->asyncjob.isasyncjob = 1;
	return c;
}
static int async_result(void)
{
	struct fastrpc_ioctl_async_response r = {0};

	assert(!fastrpc_wait_on_async_queue(&r, &file));
	return r.result;
}
/* the DSP says in memory that it is done, the invoke ends without a message */
static void polled(struct smq_invoke_ctx *c)
{
	int interrupted = 0;
	bool work_done = false;

	*(uint32_t *)((uint32_t *)(fdlist(c) + M_FDLIST) + M_CRCLIST) = FASTRPC_EARLY_WAKEUP_POLL;
	fastrpc_wait_for_completion(c, &interrupted, 0, 0, &work_done);
	assert(work_done && !interrupted);
}
static void return_fd(int fd) { struct smq_invoke_ctx *c = start(0, NULL); send_ok(c); done(c, fd); }

/* A answers early, B leaves the fd to the DSP, then A really ends and returns it */
static void early_response_returns_later(void)
{
	struct smq_invoke_ctx *a = start(0, NULL), *b = start(1, FDS(5));

	send_ok(a); send_ok(b);
	assert(!answer(a->ctxid, 0, EARLY_RESPONSE));
	respond(b, 0); assert(!collect(b)); assert(mapped() == 1);
	fdlist(a)[0] = 5; assert(!answer(a->ctxid, 0, COMPLETE_SIGNAL));
	assert(!collect(a)); assert(mapped() == 0);
}
static void async_error_returns_fd(void)
{
	char out[64] = {0};
	struct smq_invoke_ctx *a = start_async(1, 1, FDS(-1, 5), out);

	assert(!args(a)); assert(!fastrpc_invoke_send(a, 0, 100));
	memset((void *)(uintptr_t)a->lrpra[0].buf.pv, 0xaa, 64);
	fdlist(a)[0] = 5; assert(!answer(a->ctxid, -5, NORMAL_RESPONSE));
	assert(async_result() == -5); assert(mapped() == 0); assert(!out[0] && !out[63]);
}
static void async_error_keeps_handle(void)
{
	struct smq_invoke_ctx *a = start_async(0, 1, FDS(5), NULL);

	send_ok(a); assert(!answer(a->ctxid, -5, NORMAL_RESPONSE));
	assert(async_result() == -5); assert(mapped() == 1);
	return_fd(5); assert(mapped() == 0);
}
static void async_success_returns_fd(void)
{
	char out[64] = {0};
	struct smq_invoke_ctx *a = start_async(1, 1, FDS(-1, 5), out);

	assert(!args(a)); assert(!fastrpc_invoke_send(a, 0, 100));
	memset((void *)(uintptr_t)a->lrpra[0].buf.pv, 0xaa, 64);
	fdlist(a)[0] = 5; assert(!answer(a->ctxid, 0, NORMAL_RESPONSE));
	assert(async_result() == 0); assert(mapped() == 0); assert(out[0] && out[63]);
}
static void polled_returns_own_handle(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	send_ok(a); assert(!answer(a->ctxid, 0, EARLY_RESPONSE));
	fdlist(a)[0] = 5; polled(a); assert(!collect(a)); assert(mapped() == 0);
}
/*
 * No final response before the collection: the early number does not end the
 * newer hold of B. This is no general promise, see final_after_poll_counts.
 */
static void polled_without_final_keeps_newer_hold(void)
{
	struct smq_invoke_ctx *a = start(0, NULL), *b = start(1, FDS(5));
	uint64_t id = a->ctxid;

	send_ok(a); send_ok(b);
	assert(!answer(id, 0, EARLY_RESPONSE));
	respond(b, 0); assert(!collect(b));
	fdlist(a)[0] = 5; polled(a); assert(!collect(a)); assert(mapped() == 1);
	/* the final message finds no invoke any more */
	assert(answer(id, 0, COMPLETE_SIGNAL)); assert(gfa.duplicate_rsp_err_cnt == 1);
	assert(mapped() == 1);
	return_fd(5); assert(mapped() == 0);
}
/*
 * The final message comes before A is collected, so its number counts. The driver
 * cannot tell whether A listed the fd before or after B took it: if before, the
 * hold of B ends here although the DSP still has the fd.
 */
static void final_after_poll_counts(void)
{
	struct smq_invoke_ctx *a = start(0, NULL), *b = start(1, FDS(5));

	send_ok(a); send_ok(b);
	assert(!answer(a->ctxid, 0, EARLY_RESPONSE));
	respond(b, 0); assert(!collect(b));
	fdlist(a)[0] = 5; polled(a); assert(!answer(a->ctxid, 0, COMPLETE_SIGNAL));
	assert(!collect(a)); assert(mapped() == 0);
}
static void hint_is_no_response(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	send_ok(a); assert(!answer(a->ctxid, 0, USER_EARLY_SIGNAL)); assert(!atomic64_read(&file.rsp_seq));
	done(a, 5); assert(mapped() == 0);
}
/* what a dead DSP left in the list does not end the hold of B */
static void restart_ignores_fd_list(void)
{
	struct smq_invoke_ctx *a = start(0, NULL), *b = start(1, FDS(5));

	send_ok(b); done(b, 0); send_ok(a); fdlist(a)[0] = 5;
	fastrpc_notify_users(&file); assert(a->retval == -ECONNRESET);
	assert(!collect(a)); assert(mapped() == 1);
	return_fd(5); assert(mapped() == 0);
}
/* B returned the fd before the restart, in both orders of collection */
static void restart_keeps_own_hold(void)
{
	int first;

	for (first = 0; first < 2; first++) {
		struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(0, NULL);

		send_ok(b); send_ok(a); respond(b, 5);
		fastrpc_notify_users(&file);
		assert(!collect(first ? a : b)); assert(!collect(first ? b : a));
		assert(mapped() == 1);
		return_fd(5); assert(mapped() == 0);
	}
}
/* a restart also ends an async invoke that has no arguments yet */
static void restart_async_without_args(void)
{
	start_async(0, 1, FDS(5), NULL);
	fastrpc_notify_users(&file);
	assert(async_result() == -ECONNRESET); assert(mapped() == 0);
}
static void restart_async_keeps_hold(void)
{
	struct smq_invoke_ctx *a = start_async(0, 1, FDS(5), NULL);

	send_ok(a); fdlist(a)[0] = 5; fastrpc_notify_users(&file);
	assert(async_result() == -ECONNRESET); assert(mapped() == 1);
	return_fd(5); assert(mapped() == 0);
}
static void sync_error_returns_fd(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));

	send_ok(a); fdlist(a)[0] = 5; assert(!answer(a->ctxid, -5, NORMAL_RESPONSE));
	assert(!collect(a)); assert(mapped() == 0);
}
static void repeated_and_unknown_fd(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5));
	int i;

	send_ok(a);
	for (i = 0; i < M_FDLIST; i++)
		fdlist(a)[i] = i % 3 == 2 ? 77 : 5;
	respond(a, 0); assert(!collect(a)); assert(mapped() == 0);
}
static void two_maps_same_fd(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(1, FDS(5));

	send_ok(a); done(a, 0); assert(!user_map(5, 0)); assert(mapped() == 2);
	send_ok(b); done(b, 5); assert(mapped() == 1);
	assert(!user_unmap(5)); assert(mapped() == 0);
}
static void nomap_handle(void)
{
	struct smq_invoke_ctx *a = start(2, FDS(5, 5));

	a->attrs[0] = a->attrs[1] = FASTRPC_ATTR_NOMAP;
	send_ok(a); done(a, 5); assert(mapped() == 0);
}
static void real_interrupt_restore_dtor(void)
{
	struct smq_invoke_ctx *a = start(1, FDS(5)), *b = start(1, FDS(5)), *r = NULL;
	struct fastrpc_ioctl_invoke_async inv = {0};

	send_ok(a); context_save_interrupted(a); send_ok(b); done(b, 5); assert(mapped() == 1);
	inv.inv.sc = a->sc; assert(!context_restore_interrupted(&file, &inv, &r)); assert(r == a);
	context_save_interrupted(a); a = start(1, FDS(6)); send_ok(a);
	fastrpc_context_list_dtor(&file); assert(mapped() == 2);
}

struct message { uint64_t ctxid; int flags; pthread_barrier_t *go; };
static void *dsp_thread(void *p)
{
	struct message *m = p;

	pthread_barrier_wait(m->go);
	answer(m->ctxid, 0, m->flags);	/* fails if the invoke is gone already */
	return NULL;
}
/* the final message arrives while the invoke is being collected */
static void collect_against(struct smq_invoke_ctx *a, int flags)
{
	pthread_barrier_t go;
	struct message m = {a->ctxid, flags, &go};
	pthread_t t;

	pthread_barrier_init(&go, NULL, 2);
	assert(!pthread_create(&t, NULL, dsp_thread, &m));
	pthread_barrier_wait(&go);
	assert(!collect(a));
	assert(!pthread_join(t, NULL));
	pthread_barrier_destroy(&go);
}
static void threads_final_against_polled(void)
{
	int i;

	for (i = 0; i < 2000; i++) {
		struct smq_invoke_ctx *a = start(1, FDS(6)), *b = start(1, FDS(5));

		send_ok(a); send_ok(b);
		assert(!answer(a->ctxid, 0, EARLY_RESPONSE));
		respond(b, 0); assert(!collect(b));
		fdlist(a)[1] = 5; fdlist(a)[0] = 6; polled(a);
		collect_against(a, COMPLETE_SIGNAL);
		/* 5 is back or, without the final number, still held */
		assert(mapped() <= 1);
		return_fd(5); assert(mapped() == 0);
	}
}
static void threads_response_against_restart(void)
{
	int i;

	for (i = 0; i < 2000; i++) {
		struct smq_invoke_ctx *a = start(1, FDS(5));

		send_ok(a); fdlist(a)[0] = 5;
		fastrpc_notify_users(&file);
		collect_against(a, NORMAL_RESPONSE);
		assert(mapped() <= 1);
		return_fd(5); assert(mapped() == 0);
	}
}

#define T(f) {#f, f}
static struct { const char *name; void (*run)(void); } tests[] = {
	T(same_handle_twice_then_bad), T(held_by_other_invoke), T(held_by_dsp), T(bad_handle_first),
	T(all_good), T(dsp_keeps_handle), T(return_while_second_in_flight),
	T(return_between_args_and_send), T(return_collected_before_older_response),
	T(older_return_keeps_newer_hold), T(user_mapping_outlives_return), T(failed_unmap_keeps_map),
	T(buffer_ends_before_handle), T(keep_map), T(failed_keep_map), T(failure_after_handles),
	T(failed_send), T(failed_copy_out), T(unknown_fd_returned), T(restart_without_response),
	T(interrupted_then_restored), T(exit_with_leftovers),
	T(early_response_returns_later), T(async_error_returns_fd), T(async_error_keeps_handle),
	T(async_success_returns_fd), T(polled_returns_own_handle),
	T(polled_without_final_keeps_newer_hold), T(final_after_poll_counts), T(hint_is_no_response),
	T(restart_ignores_fd_list), T(restart_keeps_own_hold), T(restart_async_without_args),
	T(restart_async_keeps_hold), T(sync_error_returns_fd), T(repeated_and_unknown_fd),
	T(two_maps_same_fd), T(nomap_handle), T(real_interrupt_restore_dtor),
	T(threads_final_against_polled), T(threads_response_against_restart),
};

int main(int argc, char **argv)
{
	int i, n = sizeof(tests) / sizeof(*tests);

	if (argc < 2) {
		for (i = 0; i < n; i++)
			puts(tests[i].name);
		return 0;
	}
	user = &file;
	INIT_LIST_HEAD(&file.clst.async_queue);
	gcinfo[3].rpdev = &link;
	tests[atoi(argv[1])].run();
	process_exit(&file);
	assert(!mapped());
	assert(!file.clst.num_active_ctxs);
	assert(!buffers && !attached);
	return 0;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path / 'linux').mkdir()
    (path / 'linux/types.h').write_text(
        '#include_next <linux/types.h>\n#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n')
    (path / 'test.c').write_text(code)
    if os.environ.get('KEEP'):
        Path(os.environ['KEEP']).write_text(code)
    env = dict(os.environ, ASAN_OPTIONS='detect_leaks=1:color=never', TSAN_OPTIONS='halt_on_error=1:color=never')
    failed = count = 0
    for sanitizer in ('address', 'thread'):
        binary = path / sanitizer
        subprocess.run(['clang', '-g', '-w', '-pthread', '-fsanitize=' + sanitizer,
                        '-I', str(path), '-I', str(here), str(path / 'test.c'), '-o', str(binary)],
                       check=True)
        names = subprocess.check_output([binary], text=True, env=env).split()
        assert len(names) >= 41
        for i, name in enumerate(names):
            if sanitizer == 'thread' and not name.startswith('threads_'):
                continue
            r = subprocess.run([binary, str(i)], text=True, capture_output=True, env=env)
            why = re.findall(r'SUMMARY: .*|Assertion .*|runtime error: .*', r.stderr) or r.stderr.splitlines()
            print('ok  ' if not r.returncode else 'FAIL', name, *([sanitizer] if sanitizer == 'thread' else []),
                  *([] if not r.returncode else why[:1]))
            failed += bool(r.returncode)
            count += 1
    # the host cannot reorder like the DSP link, so this one looks at the source
    good = re.search(r'if \(\*poll == FASTRPC_EARLY_WAKEUP_POLL\) \{(?:\s|/\*.*?\*/)*dma_rmb\(\);[^{}]*\bbreak;',
                     function('poll_on_early_response'), re.S)
    print('ok  ' if good else 'FAIL', 'poll_word_before_other_dsp_memory', 'source order')
    failed += not good
    count += 1
    print(f'{count} cases, {failed} failed')
sys.exit(1 if failed else 0)
