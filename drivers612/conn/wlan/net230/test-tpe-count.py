"""test-tpe-count.py QCACLD_DIR: runs the real PSD count lines for all 8 values of the received count. Red without qcacld-0038."""
import re, subprocess as sp, sys, tempfile
from pathlib import Path
s = (Path(sys.argv[1])/'core/mac/src/pe/lim/lim_process_sme_req_messages.c').read_text()
fn = re.search(r'^static uint8_t lim_get_num_tpe_octets\(.*?^}\n', s, re.S | re.M)[0]
i = s.index('single_tpe = tpe_ies[psd_index];'); body = s[s.index('num_octets =', i):s.index('ch_params.ch_width = session->ch_width;', i)]
body = body.replace('vdev_mlme->reg_tpc_obj.num_pwr_levels', 'levels')
c = '''#include <stdint.h>
#include <stdio.h>
#define QDF_ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
''' + fn + '''int main(void) { static const int want[] = {0, 1, 2, 4, 8, 8, 8, 8}; int bad = 0;
for (int n = 0; n < 8; n++) { struct { uint8_t max_tx_pwr_count:3; uint8_t tx_power[8]; } single_tpe = { .max_tx_pwr_count = n }; uint8_t num_octets, levels;
''' + body + '''
int ok = num_octets == want[n] && levels == want[n]; bad += !ok; printf("%s count %d -> %d levels\\n", ok ? "ok " : "RED", n, num_octets); } return !!bad; }'''
with tempfile.TemporaryDirectory() as t:
    Path(t, 't.c').write_text(c); sp.run(['clang', '-Wall', '-Werror', '-o', t+'/t', t+'/t.c'], check=True); sys.exit(sp.run([t+'/t']).returncode)
