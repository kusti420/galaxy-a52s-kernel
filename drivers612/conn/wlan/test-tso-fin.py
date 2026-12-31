#!/usr/bin/env python3
"""A TSO packet with FIN sends the FIN, in its last segment and nowhere else.

Runs the real segment count and the real split of the source over many packets (payload, segment size, layout of the
fragments, FIN and PSH). The segments together have to carry the payload once and in order.
Then the same with planted mistakes, each of them has to be found.
Usage: test-tso-fin.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1]) / "qca-wifi-host-cmn/qdf"
nbuf = (S / "linux/src/qdf_nbuf.c").read_text(errors="replace")
types = (S / "inc/qdf_types.h").read_text(errors="replace")


def fn(name):
    return re.search(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n?\{\n.*?^\}\n", nbuf, re.M | re.S)[0]


def struct(text, name):
    return re.search(r"^struct " + name + r" \{.*?^\};\n", text, re.M | re.S)[0]


functions = "\n".join(fn(n) for n in ("__qdf_nbuf_fill_tso_cmn_seg_info", "__qdf_nbuf_get_tso_info", "__qdf_nbuf_get_tso_num_seg"))
structs = "\n".join([re.search(r"^#define FRAG_NUM_MAX .*$", types, re.M)[0], struct(types, "qdf_tso_frag_t"),
                     struct(types, "qdf_tso_flags_t"), struct(types, "qdf_tso_seg_t"), struct(nbuf, "qdf_tso_cmn_seg_info_t")])

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#define __packed
#define unlikely(x) (x)
#define qdf_unlikely(x) (x)
#define min(a, b) ((a) < (b) ? (a) : (b))
typedef uint64_t qdf_dma_addr_t;
typedef void *qdf_device_t;
struct tcphdr { uint32_t seq; int fin, syn, rst, psh, ack, urg, ece, cwr; };
@STRUCTS@
struct qdf_tso_seg_elem_t { struct qdf_tso_seg_t seg; struct qdf_tso_seg_elem_t *next; };
struct qdf_tso_num_seg_elem_t { struct { int tso_cmn_num_seg; } num_seg; };
struct qdf_tso_info_t { uint8_t is_tso; uint32_t num_segs; struct qdf_tso_seg_elem_t *tso_seg_list;
	struct qdf_tso_num_seg_elem_t *tso_num_seg_list; };
typedef struct { unsigned char *p; unsigned int size; } skb_frag_t;
struct skb_shared_info { unsigned int gso_size; uint8_t nr_frags; skb_frag_t frags[17]; };
struct sk_buff { unsigned char *data; unsigned int len, headlen; struct skb_shared_info sh; struct tcphdr th; };
enum { TSOSEG_LOC_FILLCMNSEG, TSOSEG_LOC_GETINFO, QDF_DMA_TO_DEVICE };
#define HDR 66
#define skb_shinfo(s) (&(s)->sh)
#define skb_headlen(s) ((s)->headlen)
#define skb_frag_size(f) ((f)->size)
#define skb_frag_address_safe(f) ((void *)(f)->p)
#define skb_transport_header(s) ((s)->data + HDR - 32)
#define skb_mac_header(s) ((s)->data)
#define tcp_hdrlen(s) 32
#define TSO_DEBUG(...) ((void)0)
#define qdf_info(...) ((void)0)
#define qdf_warn(...) ((void)0)
#define qdf_assert(x) do { if (!(x)) abort(); } while (0)
#define qdf_assert_always(x) qdf_assert(x)
#define qdf_tso_seg_dbg_record(s, l) ((void)0)
#define qdf_nbuf_adj_tso_frag(s) 0
#define qdf_nbuf_tso_map_frag(d, v, n, dir) ((qdf_dma_addr_t)(uintptr_t)(v))
static uint8_t __qdf_nbuf_get_tso_cmn_seg_info(qdf_device_t d, struct sk_buff *skb, struct qdf_tso_cmn_seg_info_t *t)
{
	t->tcphdr = &skb->th; t->tcp_seq_num = skb->th.seq; t->eit_hdr = skb->data; t->eit_hdr_len = HDR;
	t->eit_hdr_dma_map_addr = 1; t->ip_tcp_hdr_len = HDR - 14; t->l2_len = 14;
	return 0;
}
@FUNCTIONS@

static unsigned char payload[HDR + 70000];
static struct qdf_tso_seg_elem_t segs[200];
int main(void)
{
	long packets = 0, multi = 0, lost = 0, wrong = 0, split = 0;
	int i, k, f;

	srand(1);
	for (i = 0; i < 199; i++)
		segs[i].next = &segs[i + 1];
	for (int round = 0; round < 60000; round++) {
		struct sk_buff skb = { .data = payload };
		struct qdf_tso_num_seg_elem_t num = { 0 };
		struct qdf_tso_info_t info = { .tso_seg_list = segs, .tso_num_seg_list = &num };
		unsigned int left, want, n, pos = HDR, seen = 0;

		skb.sh.gso_size = (int[]){ 536, 1208, 1368, 1428, 1448 }[rand() % 5];
		/* the exact multiples too: the last byte then ends a full segment */
		want = rand() % 3 ? 1 + rand() % 64000 : skb.sh.gso_size * (1 + rand() % 40);
		skb.th = (struct tcphdr){ .seq = 1000, .fin = round & 1, .psh = round >> 1 & 1, .ack = 1 };
		skb.sh.nr_frags = rand() % 17;
		skb.headlen = HDR + (skb.sh.nr_frags ? (rand() % 2 ? rand() % 1500 % want : 0) : want);
		left = want - (skb.headlen - HDR);
		pos = skb.headlen;
		for (k = 0; k < skb.sh.nr_frags && left; k++) {
			n = 1 + rand() % (2 * want / skb.sh.nr_frags + 1);
			if (n > left || k == skb.sh.nr_frags - 1)
				n = left;
			skb.sh.frags[k] = (skb_frag_t){ payload + pos, n };
			pos += n; left -= n;
		}
		skb.sh.nr_frags = k;
		skb.len = HDR + want;

		info.num_segs = want = __qdf_nbuf_get_tso_num_seg(&skb);
		n = __qdf_nbuf_get_tso_info(NULL, &skb, &info);
		packets++; multi += n > 1;
		if (!n || n != want || info.num_segs != n) {
			split++;
			continue;
		}
		for (i = 0; i < n; i++) {
			struct qdf_tso_seg_t *s = &segs[i].seg;

			if (s->tso_flags.tcp_seq_num != 1000 + seen || s->total_len <= HDR || s->num_frags < 2)
				split++;
			seen += s->total_len - HDR;
			if (i < n - 1 && (s->tso_flags.fin || s->tso_flags.psh))
				wrong++;
			if (i == n - 1 && s->tso_flags.fin != skb.th.fin)
				lost++;
			if (i == n - 1 && s->tso_flags.psh != skb.th.psh)
				wrong++;
		}
		if (seen != skb.len - HDR)
			split++;
	}
	if (lost) printf("FAIL FIN lost: %ld of %ld packets with FIN\n", lost, packets / 2);
	if (wrong) printf("FAIL FIN or PSH in a wrong segment: %ld\n", wrong);
	if (split) printf("FAIL payload split wrong: %ld\n", split);
	printf("SUMMARY packets=%ld with several segments=%ld\n", packets, multi);
	return lost || wrong || split;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@STRUCTS@", structs).replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w",
                        t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=120)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a TSO packet is sent with wrong flags")
fin = "\t\t\tcurr_seg->seg.tso_flags.fin = tso_cmn_info.tcphdr->fin;\n"
mistakes = {
    "no FIN at all": (fin, ""),
    "FIN after the loop which returns": (fin + "\t\t}\n", "\t\t}\n#define LATE\n"),
    "FIN in every segment": ("if (num_seg == 1) {", "{"),
    "FIN in the segment before the last": ("if (num_seg == 1) {", "if (num_seg == 2) {"),
}
for name, (old, new) in mistakes.items():
    assert functions.count(old) == 1, name
    text = functions.replace(old, new)
    if "LATE" in new:
        text = text.replace("\t\tnum_seg--;\n", "\t\tnum_seg--;\n\t\tif (!num_seg)\n" + fin)
    rc, out = run(text)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
