#!/usr/bin/env python3
"""a PMK without a PMKID (PSK roam) must not put an all-zero PMKID into the RSN IE"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth or not need, name
    return found[nth] if len(found) > nth else ""


COMMON = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM };
#define QDF_IS_STATUS_ERROR(s) ((s) != 0)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == 0)
#define QDF_MAC_ADDR_FMT "%s"
#define QDF_MAC_ADDR_REF(a) ""
#define qdf_mem_malloc(n) calloc(1, n)
#define qdf_mem_free free
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
static int bad, cases;
#define check(c, ...) do { cases++; if (!(c)) { bad = 1; printf("FAIL "); printf(__VA_ARGS__); puts(""); } } while (0)
"""

text = fn("qca-wifi-host-cmn/umac/cmn_services/crypto/src/wlan_crypto_global_api.c", "wlan_crypto_build_rsnie_with_pmksa")
tail = text[text.index("add_rsn_caps:"):]
zero = re.search(r"\tstatic const uint8_t no_pmkid.*\n", text)
code = "static uint8_t *build(struct wlan_crypto_params *crypto_params, uint8_t *iebuf, uint8_t *frm, struct wlan_crypto_pmksa *pmksa)\n{\n" \
    + (zero[0] if zero else "") + tail
HARNESS = r'''
#define PMKID_LEN 16
#define WLAN_CRYPTO_RSN_CAP_MFP_ENABLED 0x80
struct wlan_crypto_pmksa { uint8_t pmkid[16]; };
struct wlan_crypto_params { uint16_t rsn_caps; };
#define WLAN_CRYPTO_ADDSHORT(f, v) do { (f)[0] = (v) & 255; (f)[1] = (v) >> 8; (f) += 2; } while (0)
#define HAS_MGMT_CIPHER(c, x) ((x) == 1)
#define RSN_ADD_CIPHER_TO_SUITE(f, x) (memset(f, 0xC, 4), (f) += 4)
enum { WLAN_CRYPTO_CIPHER_AES_CMAC = 1, WLAN_CRYPTO_CIPHER_AES_GMAC, WLAN_CRYPTO_CIPHER_AES_CMAC_256, WLAN_CRYPTO_CIPHER_AES_GMAC_256 };
@CODE@
int main(void)
{
	for (int mfp = 0; mfp < 2; mfp++) for (int k = 0; k < 4; k++) {
		uint8_t ie[64] = { 48 }, want[64] = { 48 }, *w = want + 2;
		struct wlan_crypto_params c = { mfp ? 0x80 : 0x0c }; struct wlan_crypto_pmksa p = { { 0 } };
		if (k == 2) memset(p.pmkid, 0x5a, 16);
		if (k == 3) p.pmkid[15] = 1;
		*w++ = c.rsn_caps; *w++ = 0;
		if (k > 1) { *w++ = 1; *w++ = 0; memcpy(w, p.pmkid, 16); w += 16; } else if (mfp) w += 2;
		if (mfp) { memset(w, 0xC, 4); w += 4; }
		want[1] = w - want - 2;
		uint8_t *end = build(&c, ie, ie + 2, k ? &p : NULL);
		check(end - ie == w - want && !memcmp(ie, want, 64), "MFP %d, %s: %d bytes instead of %d", mfp, k ? k == 1 ? "zero PMKID" : "good PMKID" : "no PMKSA", (int)(end - ie), (int)(w - want));
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "one zero byte is enough": ("no_pmkid, PMKID_LEN) == 0", "no_pmkid, 1) == 0"),
    "every PMKID is dropped": ("no_pmkid, PMKID_LEN) == 0", "no_pmkid, 0) == 0"),
    "the empty list is not written with MFP": ("\t\t\tWLAN_CRYPTO_ADDSHORT(frm, 0);\n", "\t\t\t;\n"),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(COMMON + HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("an all-zero PMKID is offered to the AP")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
