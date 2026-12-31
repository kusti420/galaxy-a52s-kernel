#!/usr/bin/env python3
"""Lengths that an access point chooses: FILS wrapped data, FILS keys and
multi-BSSID beacons (cmn-0901, cmn-0902, qcacld-0042), and FILS attributes that
come more than once (qcacld-0045). Short vendor elements: cmn-0904.

usage: test-ap-lengths.py ROOT [--only fils|key|scan] [--cases valid|length|fuzz|tail|repeat]
ROOT holds qcacld-3.0 and qca-wifi-host-cmn: the patched work folder, or
drivers/staging of the 5.4 kernel. The functions are cut out of the driver and
run under the address and undefined behaviour sanitizers (not for shifts: a
BSSID set size above 31 gives a senseless BSSID, not a bad access). Valid frames must
still be accepted, with the exact result; bad ones must not read or write
outside their buffers.
"""
import argparse
import hashlib
import hmac
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile

ap = argparse.ArgumentParser()
ap.add_argument('root', type=pathlib.Path)
ap.add_argument('--only', choices=('fils', 'key', 'scan'))
ap.add_argument('--cases', choices=('valid', 'length', 'fuzz', 'tail', 'repeat'))
args = ap.parse_args()
CMN, QCA = args.root/'qca-wifi-host-cmn', args.root/'qcacld-3.0'
failed = 0


def func(text, name, last=False):
    """The definition of a function, whichever way its first lines are broken."""
    found = []
    for m in re.finditer(r'^[^\n]*\b' + name + r'\(', text, re.M):
        brace, semi = text.find('\n{', m.start()), text.find(';', m.start())
        if brace < 0 or 0 <= semi < brace:
            continue
        a = m.start()
        while True:
            line = text[text.rfind('\n', 0, a-1)+1:a-1]
            if not line.strip() or line.rstrip().endswith(('*/', '}')) or line.startswith('#'):
                break
            a = text.rfind('\n', 0, a-1)+1
        found.append(text[a:text.index('\n}\n', brace)+3])
    return found[-1 if last else 0] if found else None


def need(text, *names):
    out = []
    for n in names:
        f = func(text, n)
        if not f:
            sys.exit(f'{n} not found: review this test')
        out.append(f)
    return '\n'.join(out)


def block(text, kind, name):
    m = re.search(r'^' + kind + ' ' + name + r' \{.*?^\}[^;\n]*;', text, re.M | re.S)
    if not m:
        sys.exit(f'{kind} {name} not found: review this test')
    return m[0] + '\n'


def defines(text, *names):
    out = ''
    for n in names:
        m = re.search(r'^#define ' + n + r'\s+\(?(\d+)\)?', text, re.M)
        if not m:
            sys.exit(f'#define {n} not found: review this test')
        out += f'#define {n} {m[1]}\n'
    return out


COMMON = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_FAILURE, QDF_STATUS_E_INVAL, QDF_STATUS_E_NOMEM };
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define QDF_MAC_ADDR_SIZE 6
#define qdf_packed __attribute__((packed))
typedef size_t qdf_size_t;
typedef struct { int unused; } qdf_list_t;
static inline void drop(const char *f, ...) { (void)f; }
#define pe_debug(...) drop(__VA_ARGS__)
#define pe_err(...) drop(__VA_ARGS__)
#define mlme_err(...) drop(__VA_ARGS__)
#define mlme_debug(...) drop(__VA_ARGS__)
#define sme_err(...) drop(__VA_ARGS__)
#define sme_debug(...) drop(__VA_ARGS__)
#define scm_err(...) drop(__VA_ARGS__)
#define scm_err_rl(...) drop(__VA_ARGS__)
#define scm_debug(...) drop(__VA_ARGS__)
#define scm_debug_rl(...) drop(__VA_ARGS__)
/* like the driver: zeroed, and no buffer for a size of zero */
static void *qdf_mem_malloc(size_t n) { return n ? calloc(1, n) : NULL; }
#define qdf_mem_free free
#define qdf_mem_copy(d, s, n) memcpy(d, s, n)
#define qdf_mem_zero(d, n) memset(d, 0, n)
#define qdf_mem_cmp(a, b, n) memcmp(a, b, n)
static size_t unhex(const char *s, uint8_t *out) {
	size_t n = 0; unsigned v;
	for (; s[0] && s[1] && sscanf(s, "%2x", &v) == 1; s += 2) out[n++] = v;
	return n;
}
'''


def build(tmp, name, code):
    c, exe = tmp/f'{name}.c', tmp/name
    c.write_text(code)
    r = subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-g', '-w', '-fno-builtin',
                        '-Werror=implicit-function-declaration', '-fsanitize=address,undefined',
                        '-fno-sanitize=alignment,shift,signed-integer-overflow', '-fwrapv', '-fno-sanitize-recover=undefined',
                        '-o', exe, c], text=True, capture_output=True)
    if r.returncode:
        sys.exit(f'{name}: does not compile\n{r.stderr[:3000]}')
    return exe


def run(exe, *a, stdin=None, leaks=1):
    env = dict(os.environ, ASAN_OPTIONS=f'abort_on_error=0:detect_leaks={leaks}:allocator_may_return_null=1')
    r = subprocess.run([exe, *map(str, a)], text=True, errors='replace', capture_output=True, input=stdin, env=env, timeout=280)
    if r.returncode:
        why = [l for l in r.stderr.splitlines() if 'ERROR' in l or 'runtime error' in l or 'Assertion' in l]
        return None, (why or [f'exit {r.returncode}'])[0][:150]
    return r.stdout, ''


def check(name, ok, why=''):
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + why if why and not ok else ''}")


def wants(part, cases):
    return args.only in (None, part) and args.cases in (None, cases)


# ---------------------------------------------------------------- FILS wrapped data
def fils(tmp):
    src = (QCA/'core/mac/src/pe/lim/lim_process_fils.c').read_text()
    hdr = (QCA/'core/mac/src/pe/include/lim_fils_defs.h').read_text()
    glob = (CMN/'umac/cmn_services/crypto/inc/wlan_crypto_global_def.h').read_text()
    names = re.findall(r'^#define (SIR_FILS_EAP_TLV_\w+) \d', hdr, re.M)
    code = COMMON + defines(hdr, 'FILS_SHA256_128_AUTH_TAG', 'FILS_SHA256_256_AUTH_TAG',
                            'SINGLE_ELEMENT_HASH_CNT', *names)
    code += r'''
#define FILS_EAP_TLV_MAX_DATA_LEN 255
#define SIR_FILS_NONCE_LENGTH 16
#define HMAC_SHA256_CRYPTO_TYPE "hmac(sha256)"
#define test_bit(n, p) (!!(*(p) & (1UL << (n))))
static uint16_t lim_get_u16(uint8_t *p) { return p[0] | p[1] << 8; }
static uint16_t lim_get_u16_be(uint8_t *p) { return p[0] << 8 | p[1]; }
static uint32_t lim_get_u32(uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
''' + block(glob, 'enum', 'fils_erp_cryptosuite') + block(hdr, 'struct', 'fils_eap_tlv') + \
        block(hdr, 'struct', 'fils_auth_rsp_info') + r'''
struct pe_fils_session { struct fils_auth_rsp_info auth_info; uint16_t sequence_number; uint8_t fils_rik[32]; uint32_t fils_rik_len; };
struct pe_session { struct pe_fils_session *fils_info; };
static uint8_t digest[32]; static uint32_t hashed; static int hash_error, keys;
static int qdf_get_hmac_hash(uint8_t *type, uint8_t *key, uint32_t keylen, uint8_t cnt, uint8_t *addr[], uint32_t *len, int8_t *hash) {
	volatile uint8_t sum = 0; assert(cnt == 1);
	for (uint32_t i = 0; i < len[0]; i++) sum += addr[0][i];
	hashed = len[0]; if (hash_error) return -EINVAL;
	memcpy(hash, digest, 32); return 0;
}
static void lim_generate_rmsk_data(struct pe_session *s) { keys++; }
static void lim_generate_pmk(struct pe_session *s) { keys++; }
static void lim_generate_pmkid(struct pe_session *s) { keys++; }
''' + need(src, 'lim_get_auth_tag_len', 'lim_process_fils_eap_tlv', 'lim_process_auth_wrapped_data') + r'''
/* each input line: exact|array ok|broken HASH DATA; "array" is the driver's own zeroed 255 byte buffer */
int main(void) {
	static char line[4096], mode[8], err[8], hash[80], data[2048];
	while (fgets(line, sizeof(line), stdin)) {
		uint8_t raw[1024]; data[0] = 0;
		assert(sscanf(line, "%7s %7s %79s %2047s", mode, err, hash, data) >= 3);
		size_t n = unhex(data, raw), room = mode[0] == 'a' ? 255 : n;
		uint8_t *buf = calloc(1, room ? room : 1), *use = room ? buf : buf + 1; memcpy(use, raw, n);
		struct pe_fils_session f = { .sequence_number = 7, .fils_rik_len = 32 }; struct pe_session s = { &f };
		unhex(hash, digest); hash_error = err[0] == 'b'; hashed = keys = 0;
		QDF_STATUS r = lim_process_auth_wrapped_data(&s, use, n);
		printf("%s %u %d %.*s\n", r ? "refused" : "accepted", hashed, keys, f.auth_info.keylength, f.auth_info.keyname ? (char *)f.auth_info.keyname : "");
		free(f.auth_info.keyname); free(f.auth_info.domain_name); free(buf);
	}
	return 0;
}
'''
    exe = build(tmp, 'fils', code)
    rik = b'r'*32
    head = lambda flags=0, seq=7: bytes([2, 1, 0, 0, 2, flags]) + seq.to_bytes(2, 'big')
    tlv = lambda t, d: bytes([t, len(d)]) + d

    def frame(tlvs, suite=2, tag=16, **k):
        d = head(**k) + tlvs + bytes([suite])
        return d + hmac.new(rik, d, hashlib.sha256).digest()[:tag], hmac.new(rik, d, hashlib.sha256).digest()

    def one(data, digest=bytes(32), mode='exact', err='ok'):
        out, why = run(exe, stdin=f'{mode} {err} {digest.hex()} {data.hex()}\n')
        return out.rstrip('\n') if out is not None else why
    nai = tlv(1, b'user@example.org')
    if wants('fils', 'valid'):
        good = {'name only': nai, 'no attributes': b'', 'all attributes': nai + tlv(2, b'\1\2\3\4') + tlv(3, b'\5\6\7\x08') +
                tlv(4, b'example.org') + tlv(5, b'\2\3') + tlv(6, b'x'*20)}
        for n in range(1, 229):
            good[f'name of {n} bytes'] = tlv(1, b'n'*n)
        bad = []
        for name, t in good.items():
            d, h = frame(t)
            want = f'accepted {len(d)-16} 3'
            for mode in ('exact', 'array'):
                got = one(d, h, mode) if len(good) < 20 or mode == 'exact' and not name.startswith('name of') else None
                if got is not None and not got.startswith(want):
                    bad.append(f'{name}: {got}')
        rows = [(name, *frame(t)) for name, t in good.items()]
        out, why = run(exe, stdin=''.join(f'exact ok {h.hex()} {d.hex()}\n' for _, d, h in rows))
        lines = out.splitlines() if out is not None else []
        if len(lines) != len(rows):
            bad.append(why or 'missing answers')
        bad += [f'{r[0]}: {l}' for r, l in zip(rows, lines) if not l.startswith(f'accepted {len(r[1])-16} 3')]
        check(f'fils: {len(good)} valid answers accepted, tag over everything before it', not bad, str(bad[:2]))
        d, h = frame(nai)
        for name, got in (('wrong tag', one(d[:-1] + bytes([d[-1] ^ 1]), h)), ('R bit', one(*frame(nai, flags=0x80))),
                          ('old sequence', one(*frame(nai, seq=6)))):
            check(f'fils: {name} still refused', got.startswith('refused') and ' 3 ' not in got, got)
    if wants('fils', 'repeat'):
        for name, t in (('name', nai + tlv(1, b'last')), ('domain', tlv(1, b'last') + tlv(4, b'a.example') + tlv(4, b'b.example'))):
            got = one(*frame(t))
            check(f'fils: repeated {name} attribute, the last one counts and nothing leaks', got.startswith('accepted') and got.endswith(' last'), got)
        got = one(head() + tlv(1, b'n')*77 + bytes(16))
        check('fils: an answer without a valid tag leaks nothing', got.startswith('refused'), got)
    if wants('fils', 'length'):
        d, h = frame(nai)
        got = {one((head() + bytes([2]) + bytes(16))[:n]) for n in range(0, 25)}
        check('fils: every length below the shortest valid answer refused', got <= {'refused 0 0 '}, str(got))
        got = one(head() + bytes([2]) + bytes(10), h, 'array')
        check('fils: a short tag of zeros does not pass as verified', got.startswith('refused'), got)
        got = one(head() + bytes([2]), h, 'array')
        check('fils: a missing tag does not pass as verified', got.startswith('refused'), got)
        for suite in (0, 1, 3, 9, 255):
            got = one(*frame(b'', suite=suite))
            check(f'fils: cryptosuite {suite} with a 16 byte tag refused', got.startswith('refused'), got)
        got = one(head() + tlv(1, b'n'*30)[:20] + bytes(16), h)
        check('fils: attribute longer than the data refused', got.startswith('refused'), got)
        d, h = frame(nai)
        got = one(d[:-16] + bytes(16), h, err='broken')
        check('fils: failed hash calculation is not a match', got.startswith('refused'), got)
    if wants('fils', 'fuzz'):
        rnd, rows = random.Random(260), []
        for _ in range(40000):
            d = bytearray(frame(nai + tlv(rnd.randrange(8), bytes(rnd.randrange(30))))[0])
            for _ in range(rnd.randrange(1, 5)):
                d[rnd.randrange(len(d))] = rnd.choice((0, 1, 2, 3, 16, 17, 254, 255, rnd.randrange(256)))
            rows.append(f'exact ok {bytes(32).hex()} {bytes(d[:rnd.randrange(len(d)+1)]).hex()}\n')
        out, why = run(exe, stdin=''.join(rows))
        check('fils: 40000 damaged answers, no bad access and no leak', out is not None and 'accepted' not in out, why or 'accepted')


# ---------------------------------------------------------------- FILS keys
def key(tmp):
    glob = (CMN/'umac/cmn_services/crypto/inc/wlan_crypto_global_def.h').read_text()
    new = CMN/'umac/mlme/connection_mgr/core/src/wlan_cm_util.c'
    is612 = new.exists()
    src = (new if is612 else QCA/'core/sme/src/csr/csr_api_roam.c').read_text(errors='replace')
    name = 'cm_store_fils_key' if is612 else 'csr_roam_store_fils_key'
    code = COMMON + defines(glob, 'WLAN_CRYPTO_KEYBUF_SIZE', 'WLAN_CRYPTO_MICBUF_SIZE') + r'''
#define WLAN_CRYPTO_WAPI_IV_SIZE 16
#define WLAN_CRYPTO_TID_SIZE 17
typedef int qdf_spinlock_t; typedef uint32_t wlan_cm_id; typedef uint8_t tSirMacAddr[6]; typedef int eCsrEncryptionType;
enum wlan_crypto_cipher_type { WLAN_CRYPTO_CIPHER_AES_CCM = 4, WLAN_CRYPTO_CIPHER_MAX = 30, WLAN_CRYPTO_CIPHER_NONE };
enum { WLAN_CRYPTO_PARAM_UCAST_CIPHER, WLAN_CRYPTO_PARAM_MCAST_CIPHER };
#define QDF_HAS_PARAM(v, b) ((v) & (1 << (b)))
struct qdf_mac_addr { uint8_t bytes[6]; };
struct wlan_objmgr_vdev { int id; };
struct cnx_mgr { struct wlan_objmgr_vdev *vdev; };
#define CM_PREFIX_FMT ""
#define CM_PREFIX_REF(a, b) a, b
#define QDF_MAC_ADDR_FMT "%p"
#define QDF_MAC_ADDR_REF(a) (a)
#define wlan_vdev_get_id(v) ((v)->id)
''' + block(glob, 'struct', 'wlan_crypto_key') + r'''
static struct wlan_crypto_key *slot[4];
static int wlan_crypto_get_param(struct wlan_objmgr_vdev *v, int p) { return 1 << WLAN_CRYPTO_CIPHER_AES_CCM; }
static int csr_encr_to_cipher_type(int t) { return WLAN_CRYPTO_CIPHER_AES_CCM; }
static struct wlan_crypto_key *wlan_crypto_get_key(struct wlan_objmgr_vdev *v, uint8_t i) { return slot[i]; }
static QDF_STATUS wlan_crypto_save_key(struct wlan_objmgr_vdev *v, uint8_t i, struct wlan_crypto_key *k) { slot[i] = k; return 0; }
''' + need(src, name) + r'''
int main(int argc, char **argv) {
	struct wlan_objmgr_vdev v = {0}; struct cnx_mgr c = { &v }; uint8_t k[255], mac[6] = {2, 0, 0, 0, 0, 1};
	int from = atoi(argv[1]), to = atoi(argv[2]), room = sizeof(slot[0]->keyval);
	for (int i = 0; i < 255; i++) k[i] = i + 1;
	for (int again = 0; again < 2; again++) for (int n = from; n <= to; n++) for (int uni = 0; uni < 2; uni++) {
		int id = uni ? 0 : 2;
		if (!again) { free(slot[id]); slot[id] = NULL; }
		CALL;
		if (n > room) { assert(!slot[id] || slot[id]->keylen <= room); continue; }
		assert(slot[id] && slot[id]->keylen == n && !memcmp(slot[id]->keyval, k, n) && !memcmp(slot[id]->macaddr, mac, 6));
	}
	free(slot[0]); free(slot[2]); printf("%d\n", room); return 0;
}
'''.replace('CALL', 'cm_store_fils_key(&c, uni, id, n, k, (struct qdf_mac_addr *)mac, 0)' if is612 else
            'csr_roam_store_fils_key(&v, uni, id, n, k, &mac, 0)')
    exe = build(tmp, 'key', code)
    if wants('key', 'valid'):
        out, why = run(exe, 1, 48)
        check('key: every key of 1 to 48 bytes stored (WEP 5 and 13, CCMP and GCMP 16 and 32, TKIP 32)', out == '48\n', why or str(out))
    if wants('key', 'length'):
        out, why = run(exe, 49, 255)
        check('key: keys of 49 to 255 bytes do not leave the key buffer', out is not None, why)


# ---------------------------------------------------------------- multi-BSSID beacons
def scan(tmp):
    src = (CMN/'umac/scan/dispatcher/src/wlan_scan_utils_api.c').read_text()
    pub = (CMN/'umac/scan/dispatcher/inc/wlan_scan_public_structs.h').read_text()
    ieee = (CMN/'umac/cmn_services/cmn_defs/inc/wlan_cmn_ieee80211.h').read_text()
    code = COMMON + '\n'.join(re.findall(r'^#define (?:\w+_POS\w*|\w*MIN_\w*LEN|\w*LEAST_LEN|MAX_SUBELEM_LEN|OUI_LEN|FIXED_LENGTH|CAP_INFO_LEN) \d+$', pub, re.M))
    code += '\nenum {' + ','.join(sorted(set(re.findall(r'^\s+(WLAN_(?:EXTN_)?ELEMID_\w+\s*=\s*\d+)', ieee, re.M)))) + '};\n'
    code += 'union wlan_capability { uint16_t value; } qdf_packed; struct wlan_objmgr_pdev; struct mgmt_rx_event_params;\n'
    code += ''.join(block(ieee, 'struct', s) for s in ('wlan_frame_hdr', 'ie_header', 'wlan_bcn_frame'))
    code += block(pub, 'struct', 'scan_mbssid_info') + block(pub, 'enum', 'nontx_profile_reasoncode') + block(pub, 'struct', 'non_inheritance_ie')
    code += r'''
static int quiet;
static QDF_STATUS util_scan_gen_scan_entry(struct wlan_objmgr_pdev *pdev, uint8_t *frame, qdf_size_t len, uint32_t sub,
	struct mgmt_rx_event_params *rx, struct scan_mbssid_info *info, qdf_list_t *list) {
	volatile uint8_t sum = 0;
	for (size_t i = 0; i < len; i++) sum += frame[i];
	if (quiet) return 0;
	for (int i = 16; i < 22; i++) printf("%02x", frame[i]);
	printf(" ");
	for (size_t i = 36; i < len; i++) printf("%02x", frame[i]);
	printf("\n"); return 0;
}
'''
    code += need(src, 'util_is_noninh_ie', 'util_scan_find_noninheritance_ie', 'util_scan_find_ie', 'util_gen_new_bssid', 'util_parse_noninheritance_list')
    # the build has no WLAN_FEATURE_11BE_MLO: the second definition is the one in use
    for n in ('util_is_ml_ie', 'util_handle_rnr_ie_for_mbssid', 'util_oui_header_len'):
        code += '\n' + (func(src, n, last=True) or '')
    code += '\n' + need(src, 'util_gen_new_ie', 'util_handle_nontx_prof', 'util_scan_is_split_prof_found', 'util_scan_parse_mbssid')
    code += r'''
int main(int argc, char **argv) {
	static char line[8192]; quiet = argc > 1;
	while (fgets(line, sizeof(line), stdin)) {
		static uint8_t raw[4096]; size_t n = unhex(line, raw); uint8_t *f = malloc(n); memcpy(f, raw, n);
		util_scan_parse_mbssid(NULL, f, n, 0, NULL, NULL); free(f);
	}
	return 0;
}
'''
    exe = build(tmp, 'scan', code)
    BSS = bytes.fromhex('02112233 4450'.replace(' ', ''))
    ie = lambda i, d=b'': bytes([i, len(d)]) + d
    ext = lambda i, d=b'': ie(255, bytes([i]) + d)
    ssid = lambda s: ie(0, s)
    cap, idx = ie(83, b'\x11\x04'), lambda n: ie(85, bytes([n]))
    noninh = lambda ids=(), exts=(): ext(56, bytes([len(ids), *ids, len(exts), *exts]))
    rsn = lambda a: ie(48, bytes.fromhex('0100000fac040100000fac040100000fac') + bytes([a]) + b'\0\0')
    wmm = ie(221, bytes.fromhex('0050f2020101') + b'\0'*18)
    wps = ie(221, bytes.fromhex('0050f204104a0001'))
    rates, he = ie(1, b'\x82\x84\x8b\x96'), ext(35, b'h'*21)
    sub = lambda *e: ie(0, b''.join(e))
    mb = lambda *subs, bits=3: ie(71, bytes([bits]) + b''.join(subs))
    beacon = lambda *e: bytes.fromhex('80000000ffffffffffff') + BSS + BSS + b'\0\0' + b'\0'*8 + b'\x64\0\x11\x04' + b''.join(e)

    def bssid(n, bits=3):
        m = (1 << bits) - 1
        return BSS[:5] + bytes([BSS[5] & ~m | ((BSS[5] & m) + n) % (1 << bits)])

    def got(frame):
        out, why = run(exe, stdin=frame.hex() + '\n')
        return (out if out is not None else 'BAD ACCESS ' + why)

    def expect(name, frame, *entries):
        want = ''.join(f'{b.hex()} {b"".join(e).hex()}\n' for b, e in entries)
        out = got(frame)
        check('scan: ' + name, out == want, out if out.startswith('BAD') else f'got {out!r} want {want!r}')
    p1 = (cap, ssid(b'guest'), idx(1))
    if wants('scan', 'valid'):
        expect('one profile inherits everything', beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1)), he, wmm),
               (bssid(1), (ssid(b'guest'), rates, rsn(2), he, wmm)))
        expect('two profiles, own security, vendor and HE elements',
               beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1, rsn(8)), sub(cap, ssid(b''), idx(2), wmm, ext(35, b'own'))), he, wmm),
               (bssid(1), (ssid(b'guest'), rates, rsn(8), he, wmm)), (bssid(2), (ssid(b''), rates, rsn(2), ext(35, b'own'), wmm)))
        expect('profile without inheritance of security and HE', beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1, noninh((48,), (35,)))), he, wmm),
               (bssid(1), (ssid(b'guest'), rates, wmm)))
        expect('empty lists in the non-inheritance element', beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1, noninh())), he, wmm),
               (bssid(1), (ssid(b'guest'), rates, rsn(2), he, wmm)))
        expect('two vendor elements of one maker stay apart', beacon(ssid(b'main'), rates, mb(sub(*p1, wmm)), wps, wmm),
               (bssid(1), (ssid(b'guest'), rates, wps, wmm)))
        expect('profile split over two elements', beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1)), mb(sub(rsn(8))), wmm),
               (bssid(1), (ssid(b'guest'), rates, rsn(8), wmm)))
        expect('shortest vendor element that has a type, last in the beacon', beacon(ssid(b'main'), rates, mb(sub(*p1, wmm)), ie(221, b'\0\x50\xf2\2\1')),
               (bssid(1), (ssid(b'guest'), rates, wmm)))
        for bits in range(1, 9):
            expect(f'BSSID set of {1 << bits}', beacon(ssid(b'main'), rates, mb(sub(*p1), bits=bits), wmm),
                   (bssid(1, bits), (ssid(b'guest'), rates, wmm)))
    if wants('scan', 'tail'):
        expect('last element of a profile that the beacon itself does not have', beacon(ssid(b'main'), rates, mb(sub(*p1, rsn(8))), wmm),
               (bssid(1), (ssid(b'guest'), rates, wmm, rsn(8))))
    if wants('scan', 'length'):
        expect('empty extension element does not hide the non-inheritance element',
               beacon(ssid(b'main'), rates, rsn(2), mb(sub(*p1, ie(255), ie(56, b'\1'*5), noninh((48,)))), wmm),
               (bssid(1), (ssid(b'guest'), rates, wmm, ie(255), ie(56, b'\1'*5))))
        for n in range(1, 5):
            out = got(beacon(ssid(b'main'), rates, mb(sub(*p1, wmm)), ie(221, b'\0\x50\xf2\2'[:n])))
            check(f'scan: vendor element of {n} bytes at the end of the beacon', out.startswith(bssid(1).hex()) and wmm.hex() in out, out)
        expect('empty extension element is not compared by its neighbour',
               beacon(ssid(b'main'), rates, ie(255), ie(59, b'\x51\x51'), mb(sub(*p1, ext(59, b'6g'), rates)), wmm),
               (bssid(1), (ssid(b'guest'), rates, ie(255), ie(59, b'\x51\x51'), wmm, ext(59, b'6g'))))
        expect('empty extension element is not excluded by its neighbour',
               beacon(ssid(b'main'), rates, ie(255), ie(59, b'\x51\x51'), mb(sub(*p1, noninh((), (59,)))), wmm),
               (bssid(1), (ssid(b'guest'), rates, ie(255), ie(59, b'\x51\x51'), wmm)))
        out = got(beacon(ssid(b'main'), rates, mb(sub(*p1, noninh((), (59,)))), wmm, ie(255)))
        check('scan: empty extension element at the end of the beacon', out.startswith(bssid(1).hex()), out)
        out = got(beacon(ssid(b'main'), rates, mb(sub(*p1, ie(255))), he, wmm))
        check('scan: empty extension element at the end of a profile', out.startswith(bssid(1).hex()), out)
        expect('empty extension element of a profile does not replace the one of the beacon',
               beacon(ssid(b'main'), rates, mb(sub(*p1, ie(255), ie(35, b'\1'))), he, wmm),
               (bssid(1), (ssid(b'guest'), rates, he, wmm, ie(255), ie(35, b'\1'))))
        tiny = ie(221, b'\0\x90\x4c\x33')
        expect('vendor element of 4 bytes at the end of the beacon is kept', beacon(ssid(b'main'), rates, mb(sub(*p1, wmm)), tiny),
               (bssid(1), (ssid(b'guest'), rates, tiny, wmm)))
        expect('vendor element of 4 bytes at the end of a profile replaces nothing', beacon(ssid(b'main'), rates, mb(sub(*p1, tiny)), wmm),
               (bssid(1), (ssid(b'guest'), rates, wmm, tiny)))
        expect('the same vendor element of 4 bytes in the beacon and the profile comes once', beacon(ssid(b'main'), rates, mb(sub(*p1, tiny)), tiny),
               (bssid(1), (ssid(b'guest'), rates, tiny)))
        expect('next part after a rejected first part', beacon(ssid(b'main'), rates, mb(sub(ie(1, b'\2\4'))), mb(sub(rsn(8))), mb(sub(*p1)), wmm),
               (bssid(1), (ssid(b'guest'), rates, wmm)))
    if wants('scan', 'fuzz'):
        rnd, rows = random.Random(261), []
        parts = [rates, rsn(2), he, wmm, wps, ie(255), ie(221, b'\0'), ie(59, b'\x51'), noninh((48,), (35,)), rsn(8), ext(35, b'own'), ie(56, b'\1')]
        for _ in range(60000):
            pick = lambda k: b''.join(rnd.choice(parts) for _ in range(rnd.randrange(k)))
            prof = lambda: sub(b''.join(rnd.choice((cap, ssid(b'g'), idx(rnd.randrange(4)), b'')) for _ in range(2)) if rnd.random() < .3 else b''.join(p1), pick(4))
            f = bytearray(beacon(ssid(b'main'), pick(4), *(mb(*(prof() for _ in range(rnd.randrange(3)))) + pick(2) for _ in range(rnd.randrange(1, 4))), pick(3)))
            for _ in range(rnd.randrange(4)):
                f[rnd.randrange(36, len(f))] = rnd.choice((0, 1, 2, 3, 71, 83, 85, 255, rnd.randrange(256)))
            rows.append(bytes(f[:rnd.randrange(40, len(f)+1)] if rnd.random() < .4 else f).hex() + '\n')
        out, why = run(exe, 'quiet', stdin=''.join(rows))
        check('scan: 60000 damaged beacons, no bad access and no leak', out is not None, why)


with tempfile.TemporaryDirectory(prefix='ap-lengths-') as t:
    for part, f in (('fils', fils), ('key', key), ('scan', scan)):
        if args.only in (None, part):
            f(pathlib.Path(t))
print('PASS' if not failed else f'{failed} FAILED')
sys.exit(bool(failed))
