"""test-fils-group-key.py ROOT: a group key that no key slot can hold ends the FILS association. Red without qcacld-0046.
ROOT holds qcacld-3.0 and qca-wifi-host-cmn: the patched work folder, or drivers/staging of the 5.4 kernel."""
import re, sys
from pathlib import Path
from lenhost import *
R = Path(sys.argv[1]); L = R/'qcacld-3.0/core/mac/src/pe'
hdr = (L/'include/lim_fils_defs.h').read_text(); glob = (R/'qca-wifi-host-cmn/umac/cmn_services/crypto/inc/wlan_crypto_global_def.h').read_text()
defs = '\n'.join(re.findall(r'(?m)^#define (?:KDE_|GTK_|IGTK_|IPN_|DATA_TYPE_|MAX_IGTK_|MAX_GTK_)\w*\s+\S.*$', hdr) + re.findall(r'(?m)^#define WLAN_CRYPTO_(?:KEY|MIC)BUF_SIZE\s.*$', glob))
run(defs + r'''
#ifndef DATA_TYPE_GTK
#define DATA_TYPE_GTK 1
#define DATA_TYPE_IGTK 9
#endif
#define pe_err NOLOG
struct mac_context { int x; };
struct pe_fils_session { uint8_t gtk_len, gtk[MAX_GTK_LEN], igtk_len, igtk[MAX_IGTK_LEN], ipn[IPN_LEN]; };
#define lim_check_if_vendor_oui_match(m, oui, n, ie, len) ((ie)[0] == 0xdd && !memcmp((ie) + 2, oui, n))
''' + fn(L/'lim/lim_process_fils.c', 'lim_parse_kde_elements') + r'''
static uint8_t l[600]; static int n;
static void kde(int type, int off, int key) { uint8_t h[] = {0xdd, 4 + off + key, 0, 0x0f, 0xac, type}; memcpy(l + n, h, 6); memset(l + n + 6, 0, off); memset(l + n + 6 + off, 0x5a, key); n += 6 + off + key; }
static void parse(int want, int len) { struct pe_fils_session f = {0}; int r = lim_parse_kde_elements(NULL, &f, box(l, n), n); CHECK(!r == want); if (want) { CHECK(f.gtk_len == len); for (int i = 0; i < len; i++) CHECK(f.gtk[i] == 0x5a); } }
int main(void) {
    T("valid: group keys of 1 to 48 bytes", for (int i = 1; i <= 48; i++) { n = 0; kde(1, GTK_OFFSET, i); parse(1, i); });
    T("valid: group key and management key", kde(1, GTK_OFFSET, 16); kde(9, IGTK_OFFSET, 16); parse(1, 16););
    T("valid: no group key is refused", kde(9, IGTK_OFFSET, 16); parse(0, 0););
    T("valid: empty group key is refused", kde(1, GTK_OFFSET, 0); parse(0, 0););
    T("group key of 49 bytes is refused", kde(1, GTK_OFFSET, 49); parse(0, 0););
    T("group keys of 50 to 247 bytes are refused", for (int i = 50; i <= 247; i++) { n = 0; kde(1, GTK_OFFSET, i); parse(0, 0); });
    T("long group key after a good one is refused", kde(1, GTK_OFFSET, 16); kde(1, GTK_OFFSET, 64); parse(0, 0););
    return !!bad; }
''')
