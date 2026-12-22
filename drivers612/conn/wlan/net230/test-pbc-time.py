#!/usr/bin/env python3
"""Force the dormant AP WPS list helper. Input is an unpatched WLAN work tree."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

base = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("work", nargs="?", type=Path, default=base / "work")
parser.add_argument("--before", action="store_true")
args = parser.parse_args()
qca = args.work / "qcacld-3.0"
qdf = args.work / "qca-wifi-host-cmn/qdf"
src = qca / "core/mac/src/pe/lim/lim_process_probe_req_frame.c"
api = (qca / "core/mac/inc/sir_api.h").read_text()


def section(text, start, end):
    pos = text.index(start)
    return text[pos:text.index(end, pos)]


def define(text, name):
    return re.search(r"^#define\s+" + name + r"\s+.*$", text, re.M)[0] + "\n"


timer = (qdf / "linux/src/qdf_mc_timer.c").read_text()
ticks = section(timer, "unsigned long qdf_mc_timer_get_system_ticks(void)", "qdf_export_symbol")
prefix = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define QDF_MAC_ADDR_SIZE 6
#define pe_debug(...)
#define QDF_TRACE_HEX_DUMP(...)
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_free free
#define qdf_mem_malloc(n) calloc(1,n)
#define USEC_PER_SEC 1000000
#define qdf_do_div(a,b) ((a)/(b))
static uint64_t now_ms;
#define qdf_get_monotonic_boottime() (now_ms * 1000)
#define jiffies_to_msecs(j) ((uint32_t)now_ms)
struct qdf_mac_addr { uint8_t bytes[6]; };
struct mac_context { int unused; };
"""
prefix += define((qdf / "inc/qdf_types.h").read_text(), "QDF_TICKS_PER_SECOND")
prefix += ticks + define(api, "SIR_WPS_UUID_LEN")
prefix += section(api, "#define SIR_WPS_PBC_WALK_TIME", "typedef struct sSirWPSPBCProbeReq")
prefix += "struct pe_session { tSirWPSPBCSession *pAPWPSPBCSession; };\n"

cases = r"""
static int total, failures;
static void probe(struct pe_session *s, uint64_t ms, uint8_t id) {
    uint8_t mac[6] = {id}, uuid[16] = {id};
    now_ms = ms;
    lim_update_pbc_session_entry(NULL, mac, uuid, s);
}
static void expect(struct pe_session *s, const char *wanted) {
    char actual[12] = {0};
    unsigned n = 0;
    for (tSirWPSPBCSession *p=s->pAPWPSPBCSession; p; p=p->next) {
        if (n >= sizeof(actual)-1) abort();
        actual[n++] = p->addr.bytes[0];
    }
    total++;
    if (strcmp(actual,wanted)) {
        printf("case %d: wanted %s got %s\n",total,wanted,actual);
        failures++;
    }
}
int main(void) {
    /* Normal, QDF millisecond rollover, and stored second rollover. */
    uint64_t starts[] = {10000, (1ULL<<32)-60000, ((1ULL<<32)-60)*1000};
    for (unsigned i=0; i<3; i++) {
        struct pe_session s = {0};
        uint64_t t = starts[i];
        probe(&s,t,'A');
        probe(&s,t+119000,'B'); expect(&s,"BA");
        probe(&s,t+120000,'C'); expect(&s,"CBA");
        probe(&s,t+121000,'D'); expect(&s,"DCB");
        probe(&s,t+122000,'B'); expect(&s,"BDC");
        probe(&s,t+242000,'E'); expect(&s,"EB");
        probe(&s,t+243000,'F'); expect(&s,"FE");
        lim_wpspbc_close(NULL,&s);
    }
    printf("Forced AP PBC list: %d/%d failed\n", failures,total);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / src.name
    if args.before:
        path = src
    else:
        subprocess.run(["patch", "-s", "-F0", "-o", path, src,
                        base / "patches/qcacld-0023-pbc-time.patch"], check=True)
    code = section(path.read_text(), "static void lim_remove_timeout_pbc_sessions(",
                   "/**\n * lim_check11b_rates")
    exe = Path(tmp) / "pbc"
    subprocess.run(["cc", "-Werror", "-x", "c", "-", "-o", exe],
                   input=prefix + code + cases, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
