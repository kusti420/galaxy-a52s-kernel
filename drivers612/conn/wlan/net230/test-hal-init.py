"""Inject allocation failures in the donor's actual attach and delayed init."""
from pathlib import Path
import subprocess
import sys
import tempfile

stub = r"""
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NOMEM, HAL_SRNG_ID_MAX=2,
       HAL_MAX_LMAC_RINGS, HAL_REG_WRITE_QUEUE_LEN };
struct hif_opaque_softc;
typedef void *qdf_device_t;
struct hal_soc {
    void *hif_handle, *dev_base_addr, *dev_base_addr_ce, *qdf_dev, *reg_write_wq;
    uint32_t *shadow_rdptr_mem_vaddr, *shadow_wrptr_mem_vaddr;
    uintptr_t shadow_rdptr_mem_paddr, shadow_wrptr_mem_paddr;
    struct { int initialized, ring_id; } srng_list[2];
    int register_window, target_type, *ops, *reg_write_queue, read_idx;
};
static int fail, calls, live, published, bugs, locks;
static void *alloc(size_t n) {
    if (++calls == fail) return NULL;
    live++;
    return calloc(1,n);
}
static void release(void *p) {
    if (!p) abort();
    live--;
    free(p);
}
#define qdf_mem_malloc alloc
#define qdf_mem_free release
#define qdf_mem_alloc_consistent(a,b,n,p) ((void *)(*(p)=(uintptr_t)alloc(n)))
#define qdf_mem_free_consistent(a,b,n,p,...) release(p)
#define qdf_mem_zero(p,n) memset(p,0,n)
#define qdf_alloc_high_prior_ordered_workqueue(name) alloc(1)
#define qdf_destroy_workqueue(a,p) release(p)
#define qdf_spinlock_create(...) locks++
#define qdf_spinlock_destroy(...) locks--
#define qdf_create_work(...)
#define qdf_atomic_set(...)
#define qdf_atomic_init(...)
#define hal_err(...)
#define QDF_TRACE(...)
#define QDF_BUG(x) bugs++
#define hif_get_dev_ba(x) NULL
#define hif_get_dev_ba_ce(x) NULL
#define hal_get_target_type(x) 0
#define hal_target_based_configure(x) published++
#define hal_reg_write_fail_history_init(x) published++
#define qdf_minidump_log(...) published++
#define QDF_IS_STATUS_ERROR(x) ((x)!=0)
"""
main = r"""
int main(int argc, char **argv) {
    fail = atoi(argv[1]);
    int total = atoi(argv[2]);
    struct hal_soc *h = hal_attach(NULL, NULL);
    if (fail)
        return h || live || published || bugs || locks || calls != fail;
    return !h || live != total || published != 3 || bugs || locks != 1 ||
        (total == 6 && (!h->reg_write_wq || !h->reg_write_queue));
}
"""

def function(src, start):
    i = src.index(start)
    return src[i:src.index('\n}', i)+2]+'\n'

def check(src):
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp)/'test'
        for total, prefix in [(6,'static '),(4,'static inline ')]:
            init = function(src, prefix+'QDF_STATUS hal_delayed_reg_write_init(')
            attach = function(src, 'void *hal_attach(')
            subprocess.run(['cc','-std=c11','-Werror','-x','c','-','-o',exe],
                           input=stub+init+attach+main, text=True, check=True)
            for fail in range(total+1):
                rc = subprocess.run([exe,str(fail),str(total)]).returncode
                if rc:
                    failures.append((total,fail,rc))
    return failures

if __name__ == '__main__':
    source = Path(sys.argv[1]).read_text()
    failures = check(source)
    print('HAL attach 12 paths, failures', failures)
    sys.exit(bool(failures))
