#!/usr/bin/env python3
"""Replay real multi-segment TX loop and HP helpers against a simulated TCL ring."""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).read_text()


def function(start):
    pos = source.index(start)
    return source[pos:source.index("\n}", pos)+2] + "\n"


prefix = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <assert.h>
typedef void *qdf_nbuf_t;
typedef int QDF_STATUS;
enum {dp_tx_frm_me, dp_tx_frm_tso, dp_tx_frm_sg, QDF_STATUS_SUCCESS=0,
      QDF_STATUS_E_FAILURE=1, DP_TX_QUEUE_MASK=3, TX_HW_ENQUEUE=0};
#define QDF_IS_STATUS_ERROR(x) ((x)!=0)
#define dp_tx_me_free_buf(...)
#define qdf_nbuf_unmap(...)
#define qdf_nbuf_free(...)
#define dp_tx_tso_seg_history_add(...)
#define dp_tx_tso_unmap_segment(...)
#define qdf_nbuf_inc_users(...)
#define dp_info(...)
#define dp_tx_get_tid(...)
#define dp_tx_comp_free_buf(...)
#define HTT_TX_TCL_METADATA_VALID_HTT_SET(...)
#define DP_TX_DESC_FLAG_ME 1
#define DP_TX_DESC_FLAG_TO_FW 2
struct dp_tx_desc_s {struct ext {void *me_buffer;} *msdu_ext_desc; int flags;};
struct dp_tx_queue {int ring_id, desc_pool_id;};
struct seg {struct seg *next; void *nbuf; struct {void *vaddr;} frags[1];};
struct dp_tx_msdu_info_s {
    struct dp_tx_queue tx_queue;
    int frm_type, skip_hp_update, exception_fw, tid;
    unsigned num_seg;
    union {struct {struct seg *curr_seg;} tso_info, sg_info;} u;
};
struct cdp_tid_tx_stats {int swdrop_cnt[1];};
struct dp_vdev;
struct dp_soc {struct {int (*tx_hw_enqueue)(struct dp_soc *,struct dp_vdev *,
        struct dp_tx_desc_s *,uint16_t,void *,struct dp_tx_msdu_info_s *);} arch_ops;};
struct dp_pdev {struct dp_soc *soc; struct {struct {struct cdp_tid_tx_stats tid_tx_stats[4][1];} tid_stats;} stats;};
struct dp_vdev {struct dp_pdev *pdev; int htt_tcl_metadata;};
static int prep, hw, index_now, pending, hidden, writes, allocated;
static struct dp_tx_desc_s desc;
static struct dp_tx_desc_s *prepare(void) {
    ++index_now;
    if (prep & (1<<index_now)) return NULL;
    ++allocated;
    return &desc;
}
#define dp_tx_prepare_desc(...) prepare()
#define dp_tx_desc_release(...) (--allocated)
static void publish(void) { pending -= hidden; allocated -= hidden; hidden=0; ++writes; }
static int enqueue(struct dp_soc *s, struct dp_vdev *v, struct dp_tx_desc_s *d,
                   uint16_t meta,void *arg,struct dp_tx_msdu_info_s *m) {
    if (hw & (1<<index_now)) return QDF_STATUS_E_FAILURE;
    ++pending; ++hidden;
    if (!m->skip_hp_update) publish();
    return 0;
}
static void dp_flush_tcp_hp(struct dp_soc *soc, uint8_t ring) {
    assert(ring == 2);
    publish();
}
"""
main = r"""
int main(void) {
    struct dp_soc soc = {.arch_ops={enqueue}};
    struct dp_pdev pdev = {.soc=&soc};
    struct dp_vdev vdev = {.pdev=&pdev};
    int cases=0, leaks=0;
    for (unsigned n=1,limit=3; n<=8; n++,limit*=3) {
        for (unsigned mask=0; mask<limit; mask++) {
            struct seg segments[8]={0};
            struct dp_tx_msdu_info_s m={.frm_type=dp_tx_frm_tso,.num_seg=n,
                .tx_queue={.ring_id=2},.u.tso_info={segments}};
            prep=hw=pending=hidden=writes=allocated=0;
            index_now=-1;
            unsigned pattern=mask;
            for (unsigned i=0;i<n;i++,pattern/=3) {
                if (i+1<n) segments[i].next=&segments[i+1];
                if (pattern%3==1) prep|=1<<i;
                if (pattern%3==2) hw|=1<<i;
            }
            dp_tx_send_msdu_multiple(&vdev,&m,&m);
            assert(index_now==(int)n-1);
            if (!mask) assert(writes==1);
            if (prep==(1<<n)-1) assert(!writes);
            if (pending || allocated || hidden) {
                if (!leaks) printf("first failure segments=%u prep=%x hw=%x pending=%d\n",n,prep,hw,pending);
                ++leaks;
            }
            ++cases;
        }
    }
    printf("TCL deferred publication: %d failures of %d cases\n",leaks,cases);
    return leaks!=0;
}
"""
code = (prefix + "static inline void\n" + function("dp_tx_is_hp_update_required(uint32_t")
        + "static inline void\n" + function("dp_tx_check_and_flush_hp(struct")
        + function("qdf_nbuf_t dp_tx_send_msdu_multiple(") + main)
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "tail"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
