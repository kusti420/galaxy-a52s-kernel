"""Compile the actual IPCI and delayed register worker against stubbed PLD/MMIO.
Argument is the staged qca-wifi-host-cmn directory. Host only, serial execution.
"""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()


def extract(file, first, last):
    src = (root / file).read_text()
    print(file, hashlib.sha256(src.encode()).hexdigest(), flush=True)
    if src.count(first) != 1 or src.count(last) != 1:
        raise ValueError(f'Unexpected function inventory in {file}')
    start = src.index(first)
    return src[start:src.index('\n}', src.index(last, start)) + 2] + '\n'


hif = extract('hif/src/ipcie/if_ipci.c', 'int hif_prevent_link_low_power_states(',
              'void hif_allow_link_low_power_states(')
hal = 'hal/wifi3.0/hal_srng.c'
worker = extract(hal, 'static void hal_reg_write_work(', 'static void hal_reg_write_work(')
consume = extract(hal, 'static uint32_t\nhal_process_reg_write_q_elem(',
                  'static uint32_t\nhal_process_reg_write_q_elem(')
pld = '../qcacld-3.0/core/pld/src/'
ipci = extract(pld+'pld_ipci.h', 'static inline int pld_ipci_prevent_l1(struct device *dev)\n{\n\treturn icnss_prevent_l1(dev);',
               'return icnss_prevent_l1(dev);')
dispatch = extract(pld+'pld_common.c', '\nint pld_prevent_l1(struct device *dev)\n{',
                   '\nint pld_prevent_l1(struct device *dev)\n{')
prefix = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>
#define HIF_IPCI 1
#define HAL_REG_WRITE_QUEUE_LEN 8
#define HAL_SRNG_SRC_RING 1
#define HIF_EP_VOTE_ACCESS_DISABLE 0
#define EP_WAKE_RESET_DELAY_TIMEOUT_MS 10
#define EP_WAKE_DELAY_TIMEOUT_MS 10
#define EP_VOTE_POLL_TIME_CNT 2
#define ENOTSUPP 524
#define HIF_GET_SOFTC(h) (&(h)->s)
#define HIF_GET_IPCI_SOFTC(s) (&(s)->ipci)
#define qdf_atomic_read(p) (*(p))
#define qdf_atomic_dec(p) (--*(p))
#define qdf_atomic_sub(n,p) (*(p)-=(n))
#define qdf_likely(v) (v)
#define qdf_udelay(...)
#define qdf_sleep_us(...)
#define qdf_system_ticks_to_msecs(...) (++ticks)
#define qdf_get_log_timestamp() (++ticks)
#define qdf_log_timestamp_to_usecs(v) (v)
#define qdf_get_cpu() 0
#define qdf_rmb()
#define hif_info_high(...)
#define hif_err_rl(...)
#define hal_reg_write_fill_sched_delay_hist(...)
#define hal_reg_write_need_delay(...) false
#define hal_verbose_debug(...)
#define qdf_trace_dp_del_reg_write(...)
#define SRNG_LOCK(p) (++*(p))
#define SRNG_UNLOCK(p) (--*(p))

struct hif_ipci_softc { int ep_awake_reset_fail, prevent_l1_fail, ep_awake_set_fail; bool prevent_l1; };
struct device { int bus; };
enum { PLD_BUS_TYPE_IPCI, PLD_BUS_TYPE_PCIE, PLD_BUS_TYPE_PCIE_FW_SIM,
       PLD_BUS_TYPE_IPCI_FW_SIM, PLD_BUS_TYPE_SNOC_FW_SIM, PLD_BUS_TYPE_SNOC,
       PLD_BUS_TYPE_SDIO, PLD_BUS_TYPE_USB };
#define pld_get_bus_type(d) PLD_BUS_TYPE_IPCI
#define pld_pcie_prevent_l1(d) (-EINVAL)
#define pr_err(...)
struct device_stub { struct device *dev; };
struct hif_softc {
    int ep_vote_access, dp_ep_vote_access;
    struct device_stub *qdf_dev;
    struct hif_ipci_softc ipci;
};
struct hif_opaque_softc { struct hif_softc s; };
struct hal_srng {
    int ring_dir, ring_id, reg_write_in_progress, lock, last_dequeue_time;
    struct { int dequeues; } wstats;
    union {
        struct { uint32_t hp, *hp_addr; } src_ring;
        struct { uint32_t tp, *tp_addr; } dst_ring;
    } u;
};
struct hal_reg_write_q_elem {
    int work_scheduled_time, cpu_id, valid, enqueue_time, dequeue_time, dequeue_val;
    uint32_t *addr;
    struct hal_srng *srng;
};
struct hal_soc {
    struct hif_opaque_softc *hif_handle;
    struct hal_reg_write_q_elem reg_write_queue[HAL_REG_WRITE_QUEUE_LEN];
    int read_idx, active_work_cnt;
    struct { struct { int q_depth, max_q_depth, prevent_l1_fails, dequeues; } wstats; } stats;
};
static int votes, releases, busy, writes, awake, ticks, invalid;
static int pld_is_pci_ep_awake(struct device *dev) { return awake; }
static int icnss_prevent_l1(struct device *dev) {
    votes++;
    if (busy) return -EBUSY;
    awake = 1;
    return 0;
}
static void pld_allow_l1(struct device *dev) { releases++; awake = 0; }
static void hal_write_address_32_mb(struct hal_soc *hal, uint32_t *addr, uint32_t val, bool flag) {
    if (!awake || hal->active_work_cnt <= 0) invalid++;
    writes++;
    *addr = val;
}
"""
main = r"""
static int trial(int n, int denied, int src) {
    struct device_stub dev = {0};
    struct hif_opaque_softc h = {.s = {.qdf_dev=&dev, .ep_vote_access=1}};
    struct hal_soc hal = {.hif_handle=&h, .read_idx=7, .active_work_cnt=n};
    struct hal_srng rings[8] = {0};
    uint32_t regs[8] = {0};
    hal.stats.wstats.q_depth = n;
    busy = denied;
    votes = releases = writes = awake = ticks = invalid = 0;
    for (int i=0; i<n; i++) {
        struct hal_srng *s = &rings[i];
        s->ring_id=i;
        s->reg_write_in_progress=1;
        s->ring_dir=(src+i)%2;
        if (s->ring_dir) {
            s->u.src_ring.hp_addr=&regs[i];
            s->u.src_ring.hp=i+11;
        } else {
            s->u.dst_ring.tp_addr=&regs[i];
            s->u.dst_ring.tp=i+11;
        }
        hal.reg_write_queue[(7+i)%8]=(struct hal_reg_write_q_elem){
            .valid=1, .srng=s, .addr=&regs[i]
        };
    }
    hal_reg_write_work(&hal);
    int fail = invalid || votes != !!n || releases != (n && !denied) ||
        awake || h.s.ipci.prevent_l1 || writes != (denied ? 0 : n) ||
        hal.active_work_cnt || hal.stats.wstats.q_depth || hal.read_idx != (7+n)%8;
    for (int i=0; i<n; i++)
        fail |= rings[i].reg_write_in_progress || rings[i].lock ||
            hal.reg_write_queue[(7+i)%8].valid || regs[i] != (denied ? 0 : i+11);
    if (fail)
        printf("FAIL busy=%d first_src=%d n=%d writes=%d invalid=%d active=%d depth=%d releases=%d\n",
               denied,src,n,writes,invalid,hal.active_work_cnt,hal.stats.wstats.q_depth,releases);
    if (!fail && denied && n) {
        /* Reuse the same ring and worker after a successful new vote. */
        struct hal_reg_write_q_elem *e = &hal.reg_write_queue[hal.read_idx];
        *e = (struct hal_reg_write_q_elem){.valid=1, .srng=rings, .addr=regs};
        rings[0].reg_write_in_progress = 1;
        hal.active_work_cnt = hal.stats.wstats.q_depth = 1;
        busy = 0;
        hal_reg_write_work(&hal);
        fail = invalid || votes != 2 || releases != 1 || writes != 1 ||
            regs[0] != 11 || awake || h.s.ipci.prevent_l1 || e->valid ||
            rings[0].reg_write_in_progress || rings[0].lock || hal.active_work_cnt ||
            hal.stats.wstats.q_depth || hal.read_idx != n%8;
        if (fail) printf("FAIL reuse n=%d first_src=%d\n", n, src);
    }
    return !!fail;
}
int main(void) {
    int failed=0;
    for (int busy_case=0; busy_case<=1; busy_case++)
        for (int src=0; src<=1; src++)
            for (int n=0; n<=8; n++)
                failed += trial(n,busy_case,src);
    printf("IPCI/HAL: %d/36 failed\n",failed);
    return failed != 0;
}
"""
if len(sys.argv) == 3:
    # Drive the real early-crash fast path. Reuse models the next ready boot.
    prevent = extract(Path(sys.argv[2]).resolve(), 'int icnss_prevent_l1(',
                      'int icnss_prevent_l1(')
    a = prefix.index('static int icnss_prevent_l1(')
    b = prefix.index('static void pld_allow_l1(', a)
    prefix = prefix[:a] + r"""
#include <assert.h>
struct icnss_priv { int state; bool legacy_ipc_transport, power_slot_ssr; };
static struct icnss_priv station;
static struct icnss_priv *get_priv(void) {
    votes++;
    station = (struct icnss_priv){busy ? 3 : 2, true, busy};
    return &station;
}
#define dev_get_drvdata(dev) get_priv()
#define ICNSS_PD_RESTART 1
#define ICNSS_MODE_ON 2
#define test_bit(bit,p) (*(p)&(bit))
#define spin_lock_irqsave(l,f) ((f)=0)
#define spin_unlock_irqrestore(l,f) assert(!(f))
#define icnss_send_smp2p(p,m,e) ((p)->power_slot_ssr ? -EBUSY : (awake=1,0))
""" + prevent + prefix[b:]

with tempfile.TemporaryDirectory(dir=Path.home() / 'agents') as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run(['cc', '-std=c11', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=prefix+ipci+dispatch+hif+consume+worker+main, text=True, check=True)
    sys.exit(subprocess.run([exe], timeout=5).returncode)
