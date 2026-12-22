"""Replay two clear-on-read samples through the IPA 4.11 tether cache and query."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

src = (Path(sys.argv[1]) if len(sys.argv) > 1 else
       Path(__file__).parent / 'src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_hw_stats.c')
hw = src.read_text()
mapping = src.with_name('ipa_utils.c').read_text()
header = src.with_name('ipa_i.h').read_text()
get = hw.split('int ipa_get_teth_stats(void)\n{', 1)[1].split('free_stats:', 1)[0]
if 'cmd.clear_after_read = true;' not in get:
    raise ValueError('expected clear-on-read hardware command')
decls = get[:get.index('int ret;')]
loop = get[get.index('/* reset prod_stats cache */'):get.rindex('ret = 0;')]
query = hw[hw.index('int ipa_query_teth_stats('):hw.index('int ipa_reset_teth_stats(')]
entries = re.findall(r'\[IPA_4_11\]\[(IPA_CLIENT_\w+)\]\s*=\s*\{\s*true,[^{}]*'
                     r'\{\s*(\d+),', mapping)
pipes = dict(entries)
for ep, names in [('0', ['USB_PROD', 'TEST_PROD', 'TEST1_PROD']),
                  ('19', ['USB_CONS', 'TEST3_CONS']),
                  ('3', ['WLAN1_PROD']), ('18', ['WLAN1_CONS'])]:
    if any(pipes['IPA_CLIENT_' + name] != ep for name in names):
        raise ValueError('unexpected IPA 4.11 endpoint aliases')

code = '\n'.join(re.findall(r'^#define IPA(?:3_MAX_NUM_PIPES|5_PIPES_NUM)\s+\d+',
                            header, re.M)) + '\n'
code += 'enum ipa_client_type {' + ','.join(pipes) + ', IPA_CLIENT_MAX };\n'
code += 'static const int endpoints[] = {' + ','.join(pipes.values()) + '};\n'
code += r'''
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#define IPADBG_LOW(...)
#define IPAERR(...)
#define IPA_EP_NOT_ALLOCATED -1
#define IPA_CLIENT_IS_PROD(x) (endpoints[x] < 9)
#define N IPA5_PIPES_NUM
#define ipahal_get_ep_reg_idx(x) ((x) / 32)
#define ipahal_get_ep_bit(x) (1U << ((x) % 32))
static int ipa3_get_max_num_pipes(void) { return IPA3_MAX_NUM_PIPES; }
static int ipa_get_ep_mapping(int x) { return endpoints[x]; }
#define FIELDS uint64_t num_ipv4_bytes, num_ipv4_pkts, num_ipv6_bytes, num_ipv6_pkts
struct ipa_quota_stats { FIELDS; };
struct ipahal_stats_tethering { FIELDS; };
struct ipa_quota_stats_all { struct ipa_quota_stats client[N]; };
struct ipa_hw_stats_teth { struct ipa_quota_stats_all prod_stats[N], prod_stats_sum[N]; };
static struct hardware {
    bool enabled, teth_stats_enabled;
    struct ipa_hw_stats_teth teth;
} hw = {.enabled=true, .teth_stats_enabled=true};
static struct context { struct hardware *hw_stats; } ctx = {&hw}, *ipa3_ctx = &ctx;
static struct { unsigned prod_bitmask[2], cons_bitmask[N][2]; } masks, *init = &masks;
static struct { struct ipahal_stats_tethering stats[N][N]; } sample, *stats_all = &sample;
static void refresh(void) {
    struct ipa_hw_stats_teth *sw_stats = &hw.teth;
    struct ipahal_stats_tethering *stats;
    struct ipa_quota_stats *quota_stats;
''' + decls + loop + '}' + query + r'''
static int errors;
static void check(int pass, int prod, int cons, bool current,
                  struct ipa_quota_stats got, uint64_t expected) {
    if (got.num_ipv4_bytes != expected * 1000000000ULL ||
        got.num_ipv4_pkts != expected ||
        got.num_ipv6_bytes != expected * 2000000000ULL ||
        got.num_ipv6_pkts != expected * 3) {
        fprintf(stderr, "sample %d %d->%d %s got %llu/%llu/%llu/%llu expected base %llu\n",
            pass, prod, cons, current ? "current" : "sum",
            (unsigned long long)got.num_ipv4_bytes, (unsigned long long)got.num_ipv4_pkts,
            (unsigned long long)got.num_ipv6_bytes, (unsigned long long)got.num_ipv6_pkts,
            (unsigned long long)expected);
        errors++;
    }
}
int main(void) {
    const int routes[][2] = {
        {IPA_CLIENT_USB_PROD, IPA_CLIENT_Q6_WAN_CONS},
        {IPA_CLIENT_WLAN1_PROD, IPA_CLIENT_Q6_WAN_CONS},
        {IPA_CLIENT_Q6_WAN_PROD, IPA_CLIENT_USB_CONS},
        {IPA_CLIENT_Q6_WAN_PROD, IPA_CLIENT_WLAN1_CONS}
    };
    memset(hw.teth.prod_stats, 0xff, sizeof(hw.teth.prod_stats));
    for (int pass = 1; pass <= 2; pass++) {
        memset(&sample, 0, sizeof(sample));
        for (int k = 0; k < 4; k++) {
            int p = endpoints[routes[k][0]], c = endpoints[routes[k][1]];
            masks.prod_bitmask[0] |= 1U << p;
            masks.cons_bitmask[p][0] |= 1U << c;
            uint64_t n = (k + 1) * (pass == 1 ? 7 : 11);
            sample.stats[p][c] = (struct ipahal_stats_tethering){
                n * 1000000000ULL, n, n * 2000000000ULL, n * 3};
        }
        sample.stats[0][19].num_ipv4_pkts = 123; /* disabled pair */
        refresh();
        for (int k = 0; k < 4; k++) {
            int client = routes[k][0], p = endpoints[client], c = endpoints[routes[k][1]];
            for (int current = 0; current <= 1; current++) {
                struct ipa_quota_stats_all out = {0};
                if (ipa_query_teth_stats(client, &out, current)) return 2;
                check(pass, p, c, current, out.client[c],
                      (k + 1) * (pass == 1 ? 7 : (current ? 11 : 18)));
                if (client == IPA_CLIENT_USB_PROD)
                    check(pass, p, 19, current, out.client[19], 0);
            }
        }
    }
    if (errors) return 1;
    puts("PASS IPA 4.11 USB aliases + WLAN controls, two samples, four fields, current/sum, masked pair");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'cache'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
