"""test-tdls-lengths.py ROOT: the extended capabilities of a TDLS peer, which chooses their length. Red without qcacld-0044.
ROOT holds qcacld-3.0: the patched work folder, or drivers/staging of the 5.4 kernel.
The 6.12 driver has two copies of the code (old and new cfg80211), the 5.4 driver (2.0.8.x) has one."""
import re, sys
from pathlib import Path
from lenhost import *
Q = Path(sys.argv[1])/'qcacld-3.0'; src = (Q/'os_if/tdls/src/wlan_cfg80211_tdls.c').read_text()
# by driver, not by content: a copy that no longer looks like the good one must be a fault, not a shorter test
want = 1 if re.search(r'QWLAN_VERSIONSTR\s+"([^"]*)"', (Q/'core/mac/inc/qwlan_version.h').read_text())[1].startswith('2.0.8.') else 2
tdls = re.findall(r'\tif \(params->ext_capab_len\)\n.*?;\n', src, re.S)
writes = len(re.findall(r'qdf_mem_copy\(req_info->extn_capability,', src))
if (len(tdls), writes) != (want, want): sys.exit(f'RED copies: this driver has {want}, found {len(tdls)} with the expected check and {writes} writes')
run('''struct prm { uint8_t *ext_capab; uint8_t ext_capab_len; }; struct inf { uint8_t extn_capability[8]; };
''' + ''.join(f'static void td{i}(struct inf *req_info, struct prm *params) {{\n{t}}}\n' for i, t in enumerate(tdls)) + r'''
static void tdl(void (*t)(struct inf *, struct prm *), int len) { uint8_t b[12] = {1, 2, 3, 4, 5, 6, 7, 8, 9}; struct inf i = {0}; struct prm p = { box(b, len), len }; t(&i, &p); for (int k = 0; k < 8; k++) CHECK(i.extn_capability[k] == (k < len ? b[k] : 0)); }
int main(void) {
''' + ''.join(f'''    T("valid: copy {i}, 8 bytes", tdl(td{i}, 8););
    T("valid: copy {i}, 10 bytes", tdl(td{i}, 10););
    T("copy {i}, 5 bytes", tdl(td{i}, 5););
    T("copy {i}, 1 byte", tdl(td{i}, 1););
''' for i in range(len(tdls))) + '    return !!bad; }\n')
