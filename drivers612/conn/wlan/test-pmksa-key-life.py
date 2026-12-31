#!/usr/bin/env python3
"""a PMK that userspace ends must not stay in the driver for another AP

A roam adds an entry with the PMK of the AP before, and userspace does not hear of it. It deletes or replaces only the
entry of the first AP, which may have made room by then. All orders of SET, roam, connect, DEL, flush and disconnect on
a small table, then random ones on the full table. The model knows for which AP userspace set every key."""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, need=True):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) == 1 or (not need and not found), (name, len(found))
    return found[0] if found else ""


P = "qca-wifi-host-cmn/umac/cmn_services/crypto/src/wlan_crypto_global_api.c"
real = [fn(P, "wlan_crypto_" + n, need) for n, need in (("pmksa_evict_slot", True), ("is_same_pmk", False), ("set_pmk_bssid", False),
        ("is_pmksa_replaced", False), ("del_pmksa", True), ("set_pmksa", True), ("pmksa_flush", True), ("find_pmksa", True), ("set_del_pmksa", True))]
code = "\n".join(real)
HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
typedef int QDF_STATUS; typedef uint8_t u8; typedef unsigned long qdf_time_t;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOSUPPORT, QDF_STATUS_E_EXISTS };
enum QDF_OPMODE { QDF_STA_MODE, QDF_SAP_MODE }; enum { WLAN_CRYPTO_ID, WLAN_CACHE_ID_LEN = 2, MAX_PMK_LEN = 64, QDF_MAC_ADDR_SIZE = 6 };
static int lim; static unsigned long clk;
#define WLAN_CRYPTO_MAX_PMKID lim
struct qdf_mac_addr { uint8_t bytes[6]; };
#define QDF_MAC_ADDR_ZERO_INIT { { 0 } }
struct wlan_crypto_pmksa { struct qdf_mac_addr bssid, pmk_bssid; uint8_t pmk[64], pmk_len, ssid_len, ssid[32], cache_id[2];
	uint32_t pmk_lifetime; qdf_time_t pmk_entry_ts; int id; };
struct wlan_crypto_params { struct wlan_crypto_pmksa *pmksa[16]; };
struct wlan_crypto_comp_priv { struct wlan_crypto_params crypto_params; int pmksa_lock; };
struct wlan_objmgr_peer { struct qdf_mac_addr mac; }; struct wlan_objmgr_vdev { int x; };
static struct wlan_crypto_comp_priv cp; static struct wlan_objmgr_peer bss; static struct wlan_objmgr_vdev vdev; static int refs;
static bool qdf_is_macaddr_zero(struct qdf_mac_addr *a) { static const uint8_t z[6]; return !memcmp(a, z, 6); }
static bool qdf_is_macaddr_equal(struct qdf_mac_addr *a, struct qdf_mac_addr *b) { return !memcmp(a, b, 6); }
#define qdf_copy_macaddr(d, s) (*(d) = *(s))
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
#define crypto_err(...)
#define crypto_debug(...)
#define wlan_vdev_mlme_get_opmode(v) QDF_STA_MODE
#define wlan_get_vdev_crypto_obj(v) (&cp)
#define qdf_get_system_timestamp() clk
#define wlan_peer_get_macaddr(p) ((p)->mac.bytes)
#define qdf_spin_lock_bh(l) do { if ((*(l))++) abort(); } while (0)
#define qdf_spin_unlock_bh(l) do { if (--(*(l))) abort(); } while (0)
/* objmgr takes its own locks */
static struct wlan_objmgr_peer *wlan_objmgr_vdev_try_get_bsspeer(struct wlan_objmgr_vdev *v, int id)
{ if (cp.pmksa_lock) abort(); if (qdf_is_macaddr_zero(&bss.mac)) return NULL; refs++; return &bss; }
static void wlan_objmgr_peer_release_ref(struct wlan_objmgr_peer *p, int id) { refs--; }
static struct wlan_crypto_pmksa pool[17]; static uint32_t used;
static void give(struct wlan_crypto_pmksa *p) { static const struct wlan_crypto_pmksa z; if (memcmp(p, &z, sizeof(z))) abort(); used &= ~(1u << (p - pool)); }
#define qdf_mem_free give
static struct wlan_crypto_pmksa *take(void) { for (int i = 0; i < 17; i++) if (!(used & 1u << i)) { used |= 1u << i; return &pool[i]; } abort(); }
static QDF_STATUS wlan_crypto_del_pmksa(struct wlan_crypto_params *c, struct wlan_crypto_pmksa *p);
@CODE@
enum { APS = 20 };
static struct state { struct wlan_crypto_comp_priv cp; struct wlan_crypto_pmksa pool[17]; uint32_t used; int user[APS], conn, seen; unsigned long clk; int key; } W;
static long cases, orders, kinds[6], evicted, gone_first; static int bad, tlen, deep, conn = -1; static char trace[4096];
static int user[APS], seen, key;
#define check(c, ...) do { cases++; if (!(c)) { if (bad++ < 3) { printf("FAIL "); printf(__VA_ARGS__); printf(" after%.*s\n", tlen, trace); } } } while (0)
static struct qdf_mac_addr mac(int i) { struct qdf_mac_addr m = { { 2, 0, 0, 0, 0, i + 1 } }; return m; }
static struct wlan_crypto_pmksa *entry(int i) { struct qdf_mac_addr m = mac(i); for (int k = 0; k < lim; k++) if (cp.crypto_params.pmksa[k] && !memcmp(&cp.crypto_params.pmksa[k]->bssid, &m, 6)) return cp.crypto_params.pmksa[k]; return NULL; }
static int keyof(struct wlan_crypto_pmksa *e) { int k = 0; if (e) memcpy(&k, e->pmk, 4); return k; }
static int holders(int k) { int n = 0; for (int i = 0; i < lim; i++) n += cp.crypto_params.pmksa[i] && keyof(cp.crypto_params.pmksa[i]) == k; return n; }
static int filled(void) { int n = 0; for (int i = 0; i < lim; i++) n += !!cp.crypto_params.pmksa[i]; return n; }
static int has(int *l, int n, int k) { for (int i = 0; i < n; i++) if (l[i] == k) return 1; return 0; }
static int set(int i, int k, int life)
{
	struct wlan_crypto_pmksa *e = take(); e->bssid = mac(i); memcpy(e->pmk, &k, 4); e->pmk[20] = 9; e->pmk_len = 32; e->pmk_lifetime = life; e->pmk_entry_ts = clk;
	QDF_STATUS rc = wlan_crypto_set_del_pmksa(&vdev, e, true);
	if (rc) { memset(e, 0, sizeof(*e)); give(e); }
	return rc;
}
/* s: a full authentication with i, then connected; p: a key for i without a connection; r: the firmware roams to i with the key of
 * the connected AP; d: userspace deletes i; c: connect with a cached key; x: disconnect; f: flush */
static bool step(char e, int i)
{
	struct { int ap, key; } old[16]; int n = 0, k, ended[2] = { 0, 0 }, was = filled(), rc = 0, c0 = conn;
	for (int j = 0; j < lim; j++) if (cp.crypto_params.pmksa[j]) { old[n].ap = cp.crypto_params.pmksa[j]->bssid.bytes[5] - 1; old[n++].key = keyof(cp.crypto_params.pmksa[j]); }
	struct wlan_crypto_pmksa *mine = entry(i), *cur = conn >= 0 ? entry(conn) : NULL; int before = keyof(mine), curkey = keyof(cur);
	tlen += snprintf(trace + tlen, 8, " %c%d", e, i); clk += 1000;
	switch (e) {
	case 's': case 'p': if (e == 'p' && i == conn) return false;
		if (e == 's') conn = i;                          /* the peer of the new AP is there before the key */
		memset(&bss, 0, sizeof(bss)); if (conn >= 0) bss.mac = mac(conn);
		k = ++key; ended[0] = before; ended[1] = user[i]; if (user[i] && !before && holders(user[i])) gone_first++;
		rc = set(i, k, 43200); check(!rc && keyof(entry(i)) == k, "the new key of %d is not there", i); user[i] = k; kinds[0]++; break;
	case 'r': if (conn < 0 || i == conn || !curkey || before == curkey) return false;
		conn = i; bss.mac = mac(i); ended[0] = before; ended[1] = user[i] == curkey ? 0 : user[i]; rc = set(i, curkey, 0);
		check(keyof(entry(i)) == curkey, "the roam to %d left no key", i); kinds[1]++; break;
	case 'd': { if (!user[i]) return false; struct wlan_crypto_pmksa d = { .bssid = mac(i) }; ended[0] = before; ended[1] = user[i];
		if (!before && holders(user[i])) gone_first++;
		wlan_crypto_set_del_pmksa(&vdev, &d, false); check(!entry(i), "%d is still there", i); user[i] = 0; kinds[2]++; break; }
	case 'c': if (!mine || i == conn) return false; conn = i; bss.mac = mac(i); kinds[3]++; break;
	case 'x': if (conn < 0) return false; conn = -1; memset(&bss, 0, sizeof(bss)); kinds[4]++; break;
	case 'f': if (!was) return false; wlan_crypto_set_del_pmksa(&vdev, NULL, false); check(!filled() && !used, "a flush leaves an entry"); memset(user, 0, sizeof(user)); kinds[5]++; break;
	}
	check(!refs && !cp.pmksa_lock, "a reference or the lock is left");
	check(__builtin_popcount(used) == filled(), "an entry leaks");
	for (int j = 0; j < 2; j++) if (ended[j] && e != 'f') check(!holders(ended[j]), "a key that ended with %d is still used for another AP", i);
	if (e == 'f') return true;
	int lost = 0; for (int j = 0; j < n; j++) if (!has(ended, 2, old[j].key) && old[j].ap != i && keyof(entry(old[j].ap)) != old[j].key) lost++;
	int room = 0; for (int j = 0; j < n; j++) room += has(ended, 2, old[j].key) || old[j].ap == i;
	check(lost == ((e == 's' || e == 'p' || e == 'r') && was == lim && !room), "%d entries lost", lost); evicted += lost;
	if (e == 'p' && c0 >= 0 && curkey && !has(ended, 2, curkey)) check(keyof(entry(c0)) == curkey, "the entry of the connected AP made room");
	return true;
}
static void save(struct state *s) { s->cp = cp; memcpy(s->pool, pool, sizeof(pool)); s->used = used; memcpy(s->user, user, sizeof(user)); s->conn = conn; s->seen = seen; s->clk = clk; s->key = key; }
static void load(struct state *s) { cp = s->cp; memcpy(pool, s->pool, sizeof(pool)); used = s->used; memcpy(user, s->user, sizeof(user)); conn = s->conn; seen = s->seen; clk = s->clk; key = s->key;
	memset(&bss, 0, sizeof(bss)); if (conn >= 0) bss.mac = mac(conn); }
static void walk(int d)
{
	struct state s; save(&s); int t = tlen;
	for (const char *e = "sprdcxf"; *e; e++) for (int i = 0; i < (strchr("xf", *e) ? 1 : 5) && i <= seen; i++) {   /* APs are alike: a new one is always the next one */
		if (bad) return;
		load(&s); tlen = t; if (!step(*e, i)) continue;
		if (i == seen) seen++;
		orders++; if (d + 1 < deep) walk(d + 1);
	}
	load(&s); tlen = t;
}
int main(int argc, char **argv)
{
	deep = atoi(argv[1]); lim = 3; clk = 1000; struct state zero; save(&zero); walk(0); load(&zero);
	lim = 16; srand(7);
	for (int r = 0; r < atoi(argv[2]) && !bad; r++) { load(&zero); tlen = 0; for (int j = 0; j < 90 && !bad; j++) { int t = tlen, q = rand() % 40; if (!step(q < 7 ? 's' : q < 20 ? 'p' : q < 30 ? 'r' : q < 34 ? 'd' : q < 38 ? 'c' : q < 39 ? 'x' : r % 9 ? 'c' : 'f', rand() % APS)) tlen = t; } orders++; }
	printf("SUMMARY checks=%ld orders=%ld set=%ld roam=%ld delete=%ld connect=%ld disconnect=%ld flush=%ld evicted=%ld ended after the first entry made room=%ld\n",
	       cases, orders, kinds[0], kinds[1], kinds[2], kinds[3], kinds[4], kinds[5], evicted, gone_first);
	return !!bad;
}
"""
mistakes = {
    "a roam does not note the first AP": ("\twlan_crypto_set_pmk_bssid(crypto_params, pmksa);\n", ""),
    "the first AP is noted after the room was made": ("\twlan_crypto_set_pmk_bssid(crypto_params, pmksa);\n", "\tif (crypto_params->pmksa[WLAN_CRYPTO_MAX_PMKID - 1] == NULL) wlan_crypto_set_pmk_bssid(crypto_params, pmksa);\n"),
    "a second roam notes the AP before": ("\t\t\tqdf_copy_macaddr(&pmksa->pmk_bssid, &entry->pmk_bssid);\n", "\t\t\tqdf_copy_macaddr(&pmksa->pmk_bssid, &entry->bssid);\n"),
    "any entry counts as the first": ("!entry || !wlan_crypto_is_same_pmk(entry, pmksa)", "!entry"),
    "the first AP is not looked at": ("return qdf_is_macaddr_equal(&pmksa->bssid, &entry->pmk_bssid) &&\n\t       !wlan_crypto_is_same_pmk(entry, pmksa);", "return false;"),
    "a delete takes one entry": ("\t\t\t/* Find and remove the entries matching the pmk */\n", "\t\t\treturn QDF_STATUS_SUCCESS;\n"),
    "a delete takes every entry": ("\tif (qdf_is_macaddr_equal(&pmksa->bssid, &entry->bssid))\n\t\treturn true;\n", "\treturn true;\n"),
    "the connected AP makes room": ("\t\t    qdf_is_macaddr_equal(conn_bssid, &entry->bssid))\n\t\t\tcontinue;\n", "\t\t    0)\n\t\t\tcontinue;\n"),
    "the connected AP is not given": ("\t\tif (peer) {\n", "\t\tif (peer) wlan_objmgr_peer_release_ref(peer, WLAN_CRYPTO_ID);\n\t\tif (0) {\n"),
    "the peer reference is kept": ("\t\t\twlan_objmgr_peer_release_ref(peer, WLAN_CRYPTO_ID);\n", ""),
    "the evicted entry leaks": ("\t\tqdf_mem_free(crypto_params->pmksa[first_available_slot]);\n", ""),
}


def run(text, depth, runs):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@CODE@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O2", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t", str(depth), str(runs)], capture_output=True, text=True, timeout=900)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, (p.returncode, p.stdout, p.stderr)
    return p.returncode, p.stdout


rc, out = run(code, 7, 20000)
print(out, end="")
if rc:
    sys.exit("a PMK stays in the driver after userspace ended it")
assert min(int(x) for x in re.findall(r"=(\d+)", out)) > 1000, "too few events of one kind"
for name, (old, new) in mistakes.items():
    assert code.count(old) == 1, (name, code.count(old))
    rc, out = run(code.replace(old, new), 6, 3000)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
