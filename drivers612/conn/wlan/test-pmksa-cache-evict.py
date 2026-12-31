#!/usr/bin/env python3
"""a full PMKSA cache must take the new AP and drop the entry that is worth the least"""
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

P = "qca-wifi-host-cmn/umac/cmn_services/crypto/src/wlan_crypto_global_api.c"
code = fn(P, "wlan_crypto_pmksa_evict_slot", need=False) + "\n" + fn(P, "wlan_crypto_set_pmksa")
CONN = ", &conn" if "conn_bssid" in code else ""
HARNESS = r'''
#define WLAN_CRYPTO_MAX_PMKID 16
typedef unsigned long qdf_time_t;
struct qdf_mac_addr { uint8_t bytes[6]; };
#define qdf_is_macaddr_zero(a) (!(a)->bytes[5])
#define qdf_is_macaddr_equal(a, b) ((a)->bytes[5] == (b)->bytes[5])
static struct qdf_mac_addr conn;
struct wlan_crypto_pmksa { int id; struct qdf_mac_addr bssid; uint32_t pmk_lifetime; qdf_time_t pmk_entry_ts; };
struct wlan_crypto_params { struct wlan_crypto_pmksa *pmksa[16]; };
static int freed, dirty;
static void drop(struct wlan_crypto_pmksa *p) { freed++; dirty |= p->id; free(p); }
#undef qdf_mem_free
#define qdf_mem_free drop
#define crypto_err(...)
#define crypto_debug(...)
#define wlan_crypto_set_pmk_bssid(c, p)
#define qdf_get_system_timestamp() 10000000UL
static void wlan_crypto_del_pmksa(struct wlan_crypto_params *c, struct wlan_crypto_pmksa *p)
{ for (int i = 0; i < 16; i++) if (c->pmksa[i] && c->pmksa[i]->id == p->id) { free(c->pmksa[i]); c->pmksa[i] = NULL; } }
@CODE@
static struct wlan_crypto_params c;
static struct wlan_crypto_pmksa *mk(int id, uint32_t life, qdf_time_t ts)
{ struct wlan_crypto_pmksa *p = malloc(sizeof(*p)); p->id = id; memset(&p->bssid, 0, 6); p->bssid.bytes[5] = id; p->pmk_lifetime = life; p->pmk_entry_ts = ts; return p; }
static void one(const char *what, int gone)
{
	freed = dirty = 0;
	struct wlan_crypto_pmksa *n = mk(99, 43200, 10000000UL);
	int rc = wlan_crypto_set_pmksa(&c, n@CONN@), at = -1, lost = -1;
	for (int i = 0; i < 16; i++) { if (c.pmksa[i] == n) at = i; else if (!c.pmksa[i] || c.pmksa[i]->id != i + 1) lost = i; }
	check(!rc && at == gone && lost == -1, "%s: rc %d, the new entry is at %d instead of %d", what, rc, at, gone);
	check(freed == 1 && !dirty, "%s: %d entries freed, key left in memory %d", what, freed, dirty);
}
static void fill(uint32_t life) { for (int i = 0; i < 16; i++) c.pmksa[i] = mk(i + 1, life, 5000000UL + 1000 * ((i + 9) % 16)); }
int main(void)
{
	fill(0); one("only roamed APs, the oldest goes", 7);
	fill(43200); one("only saved APs, the oldest goes", 7);
	fill(43200); c.pmksa[3]->pmk_lifetime = 0; c.pmksa[3]->pmk_entry_ts = 9999999UL; one("a new roamed AP before old saved ones", 3);
	fill(0); c.pmksa[12]->pmk_lifetime = 4000; one("an expired entry first", 12);
	fill(0); c.pmksa[12]->pmk_lifetime = 6000; one("a running lifetime is no expiry", 7);
	fill(0); c.pmksa[2]->pmk_entry_ts = 0; one("an entry without a time is the oldest", 2);
	if (sizeof("@CONN@") > 1) {
		conn.bytes[5] = 8; fill(0); one("the connected AP stays, the next one goes", 8);
		fill(43200); c.pmksa[7]->pmk_lifetime = 4000; one("an expired entry that is in use stays", 8);
		conn.bytes[5] = 1; fill(43200); one("the connected AP is in the first slot", 7);
		conn.bytes[5] = 77; fill(43200); one("the connected AP has no entry", 7); conn.bytes[5] = 0;
	}
	fill(0); c.pmksa[5] = NULL; freed = 0;
	struct wlan_crypto_pmksa *n = mk(99, 0, 1);
	check(!wlan_crypto_set_pmksa(&c, n@CONN@) && c.pmksa[5] == n && !freed, "a free slot is not used");
	printf("SUMMARY checks=%d\n", cases);
	return bad;
}
'''
mistakes = {
    "the connected AP goes": ("qdf_is_macaddr_equal(conn_bssid, &entry->bssid)", "0"),
    "the newest goes": ("entry->pmk_entry_ts >= victim->pmk_entry_ts", "entry->pmk_entry_ts < victim->pmk_entry_ts"),
    "the lifetime is read as milliseconds": ("entry->pmk_lifetime * 1000)", "entry->pmk_lifetime * 1)"),
    "saved entries go before roamed ones": ("\t\t\tif (entry->pmk_lifetime)\n", "\t\t\tif (!entry->pmk_lifetime)\n"),
    "the old entry leaks": ("\t\tqdf_mem_free(crypto_params->pmksa[first_available_slot]);\n", ""),
    "the key stays in freed memory": ("qdf_mem_zero(crypto_params->pmksa[first_available_slot],\n\t\t\t     sizeof(struct wlan_crypto_pmksa));", ""),
}


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(COMMON + HARNESS.replace("@CODE@", text).replace("@CONN@", CONN))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(code)
print(out, end="")
if rc:
    sys.exit("a full PMKSA cache refuses the new AP")
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, name
    rc, out = run(code.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
