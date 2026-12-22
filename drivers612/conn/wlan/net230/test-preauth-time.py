#!/usr/bin/env python3
"""Run the LIM preauth list operations extracted from a prepared qcacld-3.0."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

lim = Path(sys.argv[1]) / 'core/mac/src/pe/lim'
src = (lim / 'lim_security_utils.c').read_text()
callers = [(lim / name).read_text() for name in
           ('lim_assoc_utils.c', 'lim_process_auth_frame.c')]
old_stamp = 'auth_node->timestamp = qdf_mc_timer_get_system_ticks();'
writes = [s.count(old_stamp) for s in callers]
if [s.count('lim_add_pre_auth_node(mac_ctx, auth_node);') for s in callers] != [1, 5]:
    sys.exit('unexpected preauth insertion paths')
if writes not in ([1, 5], [0, 0]) or sum(s.count('auth_node->timestamp') for s in callers) != sum(writes):
    sys.exit('mixed preauth clocks')


def extract(pattern):
    found = re.findall(pattern, src, re.M | re.S)
    if len(found) != 1:
        sys.exit(f'expected one match for {pattern}, found {len(found)}')
    return found[0]


code = r'''
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
enum { eLIM_MLM_AUTHENTICATED_STATE = 1, eSIR_OPEN_SYSTEM = 2 };
struct tLimPreAuthNode {
    int mlmState, authType;
    unsigned long timestamp;
    struct tLimPreAuthNode *next;
};
struct mac_context {
    struct { struct tLimPreAuthNode *pLimPreAuthList; int gLimNumPreAuthContexts; } lim;
};
typedef unsigned long qdf_time_t;
static unsigned long fake_jiffies;
#define qdf_system_ticks() fake_jiffies
#define qdf_system_msecs_to_ticks(ms) (((ms) + 3UL) / 4)
#define qdf_system_time_after(a,b) ((long)((b) - (a)) < 0)
#define qdf_mc_timer_get_system_ticks() ((uint32_t)(fake_jiffies * 4UL) / 10)
static void lim_release_pre_auth_node(struct mac_context *mac, struct tLimPreAuthNode *n)
{
    assert(n->mlmState == 1 && n->authType == 2);
    n->mlmState = -1;
    mac->lim.gLimNumPreAuthContexts--;
}
'''
code += extract(r'^#define LIM_OPENAUTH_TIMEOUT[^\n]+') + '\n'
code += extract(r'^void lim_add_pre_auth_node\(.*?^}') + '\n'
code += extract(r'^uint8_t\s+lim_delete_open_auth_pre_auth_node\(.*?^}') + '\n'
code += '''
static void insert(struct mac_context *mac, struct tLimPreAuthNode *auth_node) {
''' + (old_stamp if writes[0] else '') + '''
    lim_add_pre_auth_node(mac, auth_node);
}
'''
code += r'''
int main(void)
{
    /* HZ=250. Cross both the old u32 ms boundary and a native tick wrap. */
    unsigned long starts[] = {10000, (1UL << 30) - 125, -125UL};
    unsigned long ages[] = {0, 375, 1249, 1250, 1251, 1253, 2500};
    unsigned failures = 0;
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 7; j++) {
            struct mac_context mac = {0};
            struct tLimPreAuthNode n = {.mlmState=1, .authType=2};
            fake_jiffies = starts[i];
            insert(&mac, &n);
            fake_jiffies += ages[j];
            bool expired = ages[j] > 1250;
            bool result = lim_delete_open_auth_pre_auth_node(&mac);
            if (result != expired || mac.lim.pLimPreAuthList != (expired ? NULL : &n)
                || mac.lim.gLimNumPreAuthContexts != !expired) {
                printf("FAIL start=%lu age=%lu ms expired=%d\n", starts[i], ages[j]*4, result);
                failures++;
            }
        }
    struct mac_context mac = {0};
    struct tLimPreAuthNode n[5] = {{0}};
    assert(!lim_delete_open_auth_pre_auth_node(&mac));
    fake_jiffies = 10000;
    for (int i = 0; i < 5; i++) {
        n[i].mlmState = i != 1;
        n[i].authType = i == 3 ? 0 : 2;
        insert(&mac, &n[i]);
    }
    fake_jiffies += 2500;
    assert(lim_delete_open_auth_pre_auth_node(&mac));
    assert(mac.lim.gLimNumPreAuthContexts == 2);
    assert(mac.lim.pLimPreAuthList == &n[3] && n[3].next == &n[1] && !n[1].next);
    assert(!lim_delete_open_auth_pre_auth_node(&mac));
    printf("21 ages, empty/mixed/repeat list checks, %u failures\n", failures);
    return failures != 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'preauth'
    subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
