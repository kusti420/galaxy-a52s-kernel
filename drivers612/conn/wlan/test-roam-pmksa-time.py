#!/usr/bin/env python3
"""a PMKSA entry added by a roam needs its time, or a full cache drops the newest AP as the oldest"""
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

text = fn("qcacld-3.0/components/umac/mlme/connection_mgr/core/src/wlan_cm_roam_fw_sync.c", "cm_process_roam_keys")
adds = re.findall(r"^\t+wlan_vdev_get_bss_peer_mac\(vdev,\s*&pmksa->bssid\);\n.*?wlan_crypto_set_del_pmksa\(vdev,\s*pmksa,\s*true\);\n", text, re.M | re.S)
assert len(adds) == 2 and text.count("wlan_crypto_set_del_pmksa(") == 2
code = "\n".join(f"static void add{i}(void *vdev, struct info *roaming_info, struct pmksa *pmksa)\n{{\n\tint status;\n{a}}}\n" for i, a in enumerate(adds))
HARNESS = r'''
#define PMKID_LEN 16
struct info { uint8_t pmkid[16], pmk[64]; int pmk_len; };
struct pmksa { uint8_t bssid[6], pmkid[16], pmk[64]; int pmk_len; unsigned long pmk_entry_ts; };
static unsigned long now, seen; static int len;
#define qdf_get_system_timestamp() now
#define wlan_vdev_get_bss_peer_mac(v, b) memset(b, 2, 6)
static int wlan_crypto_set_del_pmksa(void *v, struct pmksa *p, bool set) { seen = p->pmk_entry_ts; len = p->pmk_len; return 0; }
@CODE@
int main(void)
{
	struct info i = { { 1 }, { 2 }, 32 };
	void (*add[])(void *, struct info *, struct pmksa *) = { add0, add1 };
	for (int k = 0; k < 2; k++) {
		struct pmksa p = { 0 };
		now = 5000 + k; seen = 0; add[k](NULL, &i, &p);
		check(seen == now && len == 32, "%s entry is added with time %lu instead of %lu", k ? "a new" : "a known", seen, now);
	}
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
stamp = re.search(r"\t+pmksa->pmk_entry_ts =\s*qdf_get_system_timestamp\(\);\n", adds[0])
mistakes = {
    "a known AP gets no time": (adds[0], adds[0].replace(stamp[0], "")),
    "a new AP gets no time": (adds[1], adds[1].replace(stamp[0], "")),
    "the time comes after the entry is stored": (adds[1], adds[1].replace(stamp[0], "") + stamp[0]),
} if stamp else {}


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
    sys.exit("a roamed PMKSA has no time")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
