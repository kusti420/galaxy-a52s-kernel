#!/usr/bin/env python3
"""test-tx-cookie.py ROOT: a TX completion with a bad cookie is dropped, and the packet before it is not taken again.

Runs the real loop of dp_tx_comp_handler, dp_tx_comp_get_params_from_hal_desc_li, dp_tx_desc_find and
dp_tx_desc_claim_release on completion rings with every kind of bad cookie (page, offset, pool, foreign descriptor) at every
place, from the hardware and from the firmware. Every good packet is released once, nothing else is touched. Then with
planted mistakes: the descriptor pointer kept from the previous pass, alone and with the user check gone as well.
Red without cmn-0906. ROOT holds qca-wifi-host-cmn."""
import re, subprocess, sys, tempfile
from pathlib import Path
D = Path(sys.argv[1])/'qca-wifi-host-cmn/dp/wifi3.0'

def fn(path, name, optional=False):
    m = re.search(r'^(?:static |inline )*\w[\w ]*[\n *]+' + name + r'\([^;{]*\)\n\{\n.*?^\}\n', (D/path).read_text(), re.M | re.S)
    assert m or optional, name
    return m[0] if m else ''

loop = fn('dp_tx.c', 'dp_tx_comp_handler')
if 'rcu_read_lock();' in loop:   # the part cut off below: the section ends once, after the list is processed, and no way out skips it
    a, p, e = loop.index('rcu_read_lock();'), loop.index('dp_tx_comp_process_desc_list('), loop.index('rcu_read_unlock();')
    assert a < p < e and loop.count('rcu_read_lock();') == loop.count('rcu_read_unlock();') == 1 and 'return' not in loop[a:e], 'RCU section of dp_tx_comp_handler'
loop = loop[:loop.index('\tdp_srng_access_end(int_ctx, soc, hal_ring_hdl);')] + '\tfinish(head_desc);\n\treaders = 0;\n\treturn num_processed;\n}\n'
get = fn('li/dp_li_tx.c', 'dp_tx_comp_get_params_from_hal_desc_li')
claim = fn('dp_tx_desc.h', 'dp_tx_desc_claim_release', True)
find = fn('dp_tx_desc.h', 'dp_tx_desc_find')
# cmn-0128, 0141: the completion fields are applied after the claim, and a freed pool keeps its descriptors for RCU readers
params = re.search(r'^struct dp_tx_comp_params \{\n.*?^\};\n', (D/'dp_types.h').read_text(), re.M | re.S)
comp = fn('dp_tx_desc.h', 'dp_tx_comp_claim', True)
assert bool(params) == bool(comp)
defs = '\n'.join(re.findall(r'^#define DP_TX_MAGIC_PATTERN_\w+\s+\w+', (D/'dp_types.h').read_text(), re.M)
                 + re.findall(r'^#define DP_TX_DESC_ID_\w+\s+\w+', (D/'dp_tx_desc.h').read_text(), re.M)
                 + re.findall(r'^#define DP_TX_DESC_FLAG_\w+\s+\w+$', (D/'dp_tx.h').read_text(), re.M))
SRC = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
@DEFS@
typedef void *hal_ring_handle_t;
@PARAMS@
struct dp_pdev { int is_pdev_down, pdev_id; };
struct dp_tx_desc_s { struct dp_tx_desc_s *next; uint32_t magic, id; uint16_t flags, peer_id; uint8_t vdev_id, tx_status, pool_id, buffer_src; struct dp_pdev *pdev; int comp; };
#define MAX_TXDESC_POOLS 6
struct dp_tx_desc_mem { struct { void **cacheable_pages; uint32_t num_element_per_page, num_pages; } pages; int elem_size; };
struct dp_tx_desc_pool_s { struct dp_tx_desc_mem *mem; struct { void **cacheable_pages; uint32_t num_element_per_page, num_pages; } desc_pages; int elem_size; };
struct dp_intr { int dp_intr_id; }; struct dp_srng { int x; };
struct dp_soc { struct dp_tx_desc_pool_s tx_desc[MAX_TXDESC_POOLS]; void *hal_soc, *hif_handle; struct dp_srng tx_comp_ring[1];
	struct { void (*tx_comp_get_params_from_hal_desc)(struct dp_soc *, void *, struct dp_tx_desc_s **@PTYPE@); void (*dp_tx_process_htt_completion)(struct dp_soc *, struct dp_tx_desc_s *@PTYPE@, uint8_t *, uint8_t); } arch_ops; };
enum { HAL_TX_COMP_RELEASE_SOURCE_TQM, HAL_TX_COMP_RELEASE_SOURCE_FW = 3, HAL_TX_COMP_RELEASE_SOURCE_REO = 9, WBM_INT_ERROR_ALL = 0, HAL_TX_COMP_HTT_STATUS_LEN = 16, DP_TX_NAPI_BUDGET_DIV_MASK = 0 };
#define DP_INVALID_VDEV_ID 0xff
#define qdf_likely(x) (x)
#define qdf_unlikely(x) (x)
#define LOG(...) ((void)0)
#define dp_err LOG
#define dp_err_rl LOG
#define dp_tx_comp_info_rl LOG
#define dp_tx_comp_alert LOG
static void bad(const char *w) { printf("BAD %s\n", w); fflush(stdout); _Exit(1); }
#define QDF_BUG(x) do { if (!(x)) bad("forced crash"); } while (0)
#define qdf_assert_always(x) QDF_BUG(x)
#define cmpxchg(p, o, n) __sync_val_compare_and_swap(p, o, n)
static int exceptions, seen[2][8], readers;
#define rcu_read_lock() (readers++)
#define rcu_read_unlock() (readers--)
#define rcu_dereference_raw(x) ({ if (readers != 1) bad("descriptor looked up outside of the RCU section"); (x); })
#define qdf_unlikely(x) (x)
struct dp_tx_desc_s; static bool dp_tx_desc_claim_lost(struct dp_tx_desc_s *d) { bad("no packet was given up here"); return false; }
#define DP_STATS_INC(s, f, n) do { if (strstr(#f, "exception")) exceptions++; } while (0)
#define DP_HIST_INIT()
#define DP_HIST_PACKET_COUNT_INC(x) ((void)0)
static struct comp { uint32_t cookie; int source; } ring[8]; static int head, tail;
#define hal_srng_get_num_entries(a, b) 8
#define dp_tx_comp_get_loop_pkt_limit(s) 100
#define dp_srng_test_and_update_nf_params(...) 0
#define dp_srng_access_start(...) 0
#define hal_srng_dst_num_valid(...) (head - tail)
#define dp_srng_dst_inv_cached_descs(...) ((void)0)
#define dp_srng_dst_get_next(...) (tail < head ? &ring[tail++] : NULL)
#define hal_tx_comp_get_buffer_source(h, c) (((struct comp *)(c))->source)
#define hal_dump_comp_desc(c) ((void)0)
#define hal_get_wbm_internal_error(...) 1
#define hal_tx_comp_get_buffer_type(c) 0
#define dp_handle_wbm_internal_error(...) ((void)0)
#define hal_tx_comp_get_desc_id(c) (((struct comp *)(c))->cookie)
#define hal_tx_comp_get_peer_id(c) 7
#define hal_tx_comp_get_htt_desc(...) ((void)0)
#define hal_tx_comp_desc_sync(...) ((void)0)
#define hal_tx_comp_get_tx_status(c) 0
#define dp_tx_desc_check_corruption(d) ((void)0)
#define dp_tx_comp_free_buf(...) ((void)0)
#define dp_tx_comp_loop_pkt_limit_hit(...) false
static void release(struct dp_tx_desc_s *d) { seen[d->pool_id][d->id]++; }
#define dp_tx_desc_release(d, p) release(d)
@CLAIM@
@FIND@
@GET@
static void htt(struct dp_soc *s, struct dp_tx_desc_s *d@PARG@, uint8_t *st, uint8_t r) { @HTTCLAIM@ release(d); }
static void finish(struct dp_tx_desc_s *d) { int n = 0; for (; d; d = d->next) { release(d); if (++n > 8) bad("endless list"); } }
@LOOP@
static struct dp_soc soc; static struct dp_pdev pdev; static struct dp_tx_desc_s *mem[2][2];
#define ID(pool, page, off) ((uint32_t)(pool) << DP_TX_DESC_ID_POOL_OS | (page) << DP_TX_DESC_ID_PAGE_OS | (off))
int main(void) {
	static const uint32_t wrong[] = { ID(0, 2, 0), ID(0, 1023, 31), ID(0, 0, 4), ID(0, 1, 31), ID(2, 0, 0), ID(3, 1, 1), ID(1, 1, 3) };
	struct dp_intr intr = { 0 }; int cases = 0;
	soc.arch_ops.tx_comp_get_params_from_hal_desc = dp_tx_comp_get_params_from_hal_desc_li; soc.arch_ops.dp_tx_process_htt_completion = htt;
	for (int p = 0; p < 2; p++) {
		void **pg = malloc(2 * sizeof(*pg)); soc.tx_desc[p].desc_pages.cacheable_pages = pg; soc.tx_desc[p].desc_pages.num_pages = 2;
		soc.tx_desc[p].desc_pages.num_element_per_page = 4; soc.tx_desc[p].elem_size = sizeof(struct dp_tx_desc_s);
		static struct dp_tx_desc_mem mems[2]; mems[p].pages.cacheable_pages = pg; mems[p].pages.num_pages = 2; mems[p].pages.num_element_per_page = 4; mems[p].elem_size = sizeof(struct dp_tx_desc_s); soc.tx_desc[p].mem = &mems[p];
		for (int i = 0; i < 2; i++) pg[i] = mem[p][i] = calloc(4, sizeof(struct dp_tx_desc_s));
	}
	/* three completions, each good or one of the bad ones (or no TX completion at all), from hardware or firmware */
	for (int k = 0; k < 9 * 9 * 9 * 8; k++) {
		int want[2][8] = { { 0 } }, kind[3] = { k % 9, k / 9 % 9, k / 81 % 9 }, fw = k / 729;
		memset(seen, 0, sizeof(seen)); exceptions = 0; head = tail = 0;
		for (int p = 0; p < 2; p++) for (int j = 0; j < 8; j++)
			mem[p][j / 4][j % 4] = (struct dp_tx_desc_s){ .magic = DP_TX_MAGIC_PATTERN_INUSE, .id = j, .pool_id = p, .pdev = &pdev, .flags = DP_TX_DESC_FLAG_ALLOCATED | DP_TX_DESC_FLAG_QUEUED_TX | (j & 1 ? DP_TX_DESC_FLAG_SIMPLE : 0) };
		mem[1][1][3].pool_id = 0; /* memory of another pool */
		for (int i = 0; i < 3; i++) {
			int id = i * 3; /* descriptors 0, 3 and 6 */
			ring[head] = (struct comp){ ID(i & 1, id / 4, id % 4), fw >> i & 1 ? HAL_TX_COMP_RELEASE_SOURCE_FW : HAL_TX_COMP_RELEASE_SOURCE_TQM };
			if (!kind[i]) want[i & 1][id]++;
			else if (kind[i] == 8) ring[head].source = HAL_TX_COMP_RELEASE_SOURCE_REO;
			else ring[head].cookie = wrong[kind[i] - 1];
			head++;
		}
		dp_tx_comp_handler(&intr, &soc, NULL, 0, 100);
		if (tail != head) bad("completions left");
		for (int p = 0; p < 2; p++) for (int j = 0; j < 8; j++) if (seen[p][j] != want[p][j]) { printf("case %d: packet %d/%d released %d times instead of %d\n", k, p, j, seen[p][j], want[p][j]); bad("release"); }
		if (exceptions) bad("a bad cookie reached the descriptor of the packet before it");
		cases++;
	}
	printf("%d rings: every good packet released once, every bad cookie dropped\n", cases);
	return 0;
}
'''

def run(get, claim, htt=None):
    with tempfile.TemporaryDirectory() as t:
        s = SRC
        for a, b in (('@DEFS@', defs), ('@CLAIM@', claim + comp), ('@PARAMS@', params[0] if params else ''), ('@PTYPE@', ', struct dp_tx_comp_params *' if params else ''), ('@PARG@', ', struct dp_tx_comp_params *par' if params else ''), ('@FIND@', find), ('@GET@', get), ('@LOOP@', loop),
                     ('@HTTCLAIM@', ('if (!dp_tx_comp_claim(d, par, HAL_TX_COMP_RELEASE_SOURCE_FW)) { exceptions++; return; }' if comp else 'if (!dp_tx_desc_claim_release(d)) { exceptions++; return; }') if claim else '')): s = s.replace(a, b)
        subprocess.run(['cc', '-g', '-w', '-fsanitize=address', '-x', 'c', '-o', t + '/t', '-'], input=s, text=True, check=True)
        r = subprocess.run([t + '/t'], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + '\n'.join(l for l in r.stderr.splitlines() if 'ERROR' in l or '#0' in l or '#1' in l)

rc, out = run(get, claim); print(out.strip())
if rc: sys.exit(1)
assert get.count('*r_tx_desc = NULL;') == 2
stale = get.replace('\t*r_tx_desc = NULL;\n', '', 1)
rc, out = run(stale, claim); assert rc and 'before it' in out, out; print('planted: pointer kept from the pass before: found')
free = re.sub(r'\n\{\n.*\n\}\n', '\n{\n\treturn true;\n}\n', claim, flags=re.S); assert free != claim
rc, out = run(stale, free); assert rc and 'released 2 times' in out, out; print('planted: and nobody checks the user: found, released twice')
