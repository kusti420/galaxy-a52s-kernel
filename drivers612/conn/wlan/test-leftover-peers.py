#!/usr/bin/env python3
"""Releasing the references that are left over when the Wi-Fi driver stops.

The stand-ins count references and take the vdev lock in the destroy path like the object manager does.
Usage: test-leftover-peers.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path


def fn(text, name):
    m = re.search(r"^(?:static )?[\w ]+\**\n?" + name + r"\([^;{]*\)\n\{.*?^}\n", text, re.M | re.S)
    assert m, name
    return m.group()


src = (Path(sys.argv[1]) / "qcacld-3.0/core/hdd/src/wlan_hdd_main.c").read_text()
names = [n for n in ("hdd_get_leaked_peer", "hdd_release_leaked_peer", "hdd_check_for_objmgr_peer_leaks") if n + "(" in src]
code = "".join(fn(src, n) for n in names) + fn(src, "hdd_check_for_objmgr_leaks")
C = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdbool.h>
#include <sys/wait.h>
#include <unistd.h>
typedef int qdf_atomic_t;
#define qdf_atomic_read(a) (*(a))
#define WLAN_REF_ID_MAX 8
enum { WLAN_OBJMGR_ID = 0, WLAN_HDD_ID_OBJ_MGR = 5 };
struct wlan_objmgr_vdev;
struct wlan_objmgr_peer { struct { int ref_cnt; } peer_objmgr; struct wlan_objmgr_vdev *vdev; struct wlan_objmgr_peer *next; };
struct wlan_objmgr_pdev { struct { int ref_cnt, ref_id_dbg[WLAN_REF_ID_MAX]; } pdev_objmgr; };
struct wlan_objmgr_vdev { struct { int ref_cnt, ref_id_dbg[WLAN_REF_ID_MAX]; } vdev_objmgr; struct wlan_objmgr_peer *peers, *bss; int locked; };
struct wlan_objmgr_psoc { struct wlan_objmgr_vdev *vdev[2]; struct wlan_objmgr_pdev *pdev[1]; };
struct hdd_context { struct wlan_objmgr_psoc *psoc; };
static struct wlan_objmgr_psoc psoc;
static int peers, vdevs, pdevs;
#define wlan_objmgr_for_each_psoc_vdev(p, i, v) for (i = 0; i < 2; i++) if ((v = (p)->vdev[i]))
#define wlan_objmgr_for_each_psoc_pdev(p, i, v) for (i = 0; i < 1; i++) if ((v = (p)->pdev[i]))
#define wlan_objmgr_for_each_vdev_peer(v, p) for (p = (v)->peers; p; p = p->next)
#define wlan_objmgr_for_each_refs(a, i, r) for (i = 0; i < WLAN_REF_ID_MAX; i++) if ((r = (a)[i]) > 0)
#define wlan_vdev_get_bsspeer(v) ((v)->bss)
static void wlan_vdev_obj_lock(struct wlan_objmgr_vdev *v)
{ if (v->locked) { puts("FAIL: takes the vdev lock twice, the CPU spins for ever"); exit(1); } v->locked = 1; }
static void wlan_vdev_obj_unlock(struct wlan_objmgr_vdev *v) { v->locked = 0; }
static void wlan_objmgr_pdev_release_ref(struct wlan_objmgr_pdev *p, int id)
{
	if (p->pdev_objmgr.ref_id_dbg[id]-- <= 0) { puts("FAIL: pdev reference was not taken"); exit(1); }
	if (!--p->pdev_objmgr.ref_cnt) { psoc.pdev[0] = NULL; pdevs--; free(p); }
}
static void wlan_objmgr_vdev_get_ref(struct wlan_objmgr_vdev *v, int id) { v->vdev_objmgr.ref_cnt++; v->vdev_objmgr.ref_id_dbg[id]++; }
static void wlan_objmgr_vdev_release_ref(struct wlan_objmgr_vdev *v, int id)
{
	if (v->vdev_objmgr.ref_id_dbg[id]-- <= 0) { puts("FAIL: vdev reference was not taken"); exit(1); }
	if (--v->vdev_objmgr.ref_cnt) return;
	for (int i = 0; i < 2; i++) if (psoc.vdev[i] == v) psoc.vdev[i] = NULL;
	vdevs--; free(v); wlan_objmgr_pdev_release_ref(psoc.pdev[0], WLAN_OBJMGR_ID);
}
static void wlan_objmgr_peer_release_ref(struct wlan_objmgr_peer *p, int id)
{
	struct wlan_objmgr_vdev *v = p->vdev; struct wlan_objmgr_peer **q;
	if (--p->peer_objmgr.ref_cnt) return;
	if (v->bss && v->bss != p) wlan_objmgr_peer_release_ref(v->bss, WLAN_OBJMGR_ID);
	wlan_vdev_obj_lock(v);
	for (q = &v->peers; *q != p; q = &(*q)->next) ;
	*q = p->next; if (v->bss == p) v->bss = NULL;
	wlan_vdev_obj_unlock(v);
	peers--; free(p); wlan_objmgr_vdev_release_ref(v, WLAN_OBJMGR_ID);
}
static struct wlan_objmgr_peer *add(struct wlan_objmgr_vdev *v, int refs, bool bss)
{
	struct wlan_objmgr_peer *p = calloc(1, sizeof(*p)), **q = &v->peers;
	p->peer_objmgr.ref_cnt = refs; p->vdev = v; while (*q) q = &(*q)->next;
	*q = p; if (bss) v->bss = p; else if (v->bss) v->bss->peer_objmgr.ref_cnt++;
	wlan_objmgr_vdev_get_ref(v, WLAN_OBJMGR_ID); peers++; return p;
}
static struct wlan_objmgr_vdev *vdev(int i)
{
	struct wlan_objmgr_vdev *v = psoc.vdev[i] = calloc(1, sizeof(*v));
	if (!psoc.pdev[0]) { psoc.pdev[0] = calloc(1, sizeof(struct wlan_objmgr_pdev)); pdevs++; }
	psoc.pdev[0]->pdev_objmgr.ref_cnt++; psoc.pdev[0]->pdev_objmgr.ref_id_dbg[WLAN_OBJMGR_ID]++; vdevs++; return v;
}
""" + code + r"""
int main(void)
{
	const char *what[] = {"nothing left", "a vdev used twice by one user", "a station whose access point is left", "a hotspot with two clients", "vdev being destroyed"};
	int bad = 0;

	setbuf(stdout, NULL);
	for (int c = 0; c < 5; c++) {
		struct hdd_context h = {&psoc}; struct wlan_objmgr_vdev *v; int want = c == 4;

		printf("%s\n", what[c]);
		if (fork()) { int st; wait(&st); if (st) { puts("  FAIL"); bad = 1; } continue; }
		if (c == 1) { v = vdev(0); wlan_objmgr_vdev_get_ref(v, 3); wlan_objmgr_vdev_get_ref(v, 3); }
		if (c == 2) add(vdev(0), 2, true);
		if (c == 3) { v = vdev(1); add(v, 1, true); add(v, 3, false); add(v, 1, false); wlan_objmgr_vdev_get_ref(v, 2); }
		if (c == 4) vdev(0);
		hdd_check_for_objmgr_leaks(&h);
		if (peers || vdevs != want) { printf("FAIL: %d peers, %d vdevs, %d pdevs left\n", peers, vdevs, pdevs); _exit(1); }
		_exit(0);
	}
	puts(bad ? "FAIL" : "PASS");
	return bad;
}
"""
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["clang", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-variable",
                    "-Wno-unused-parameter",
                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g", "-x", "c", "-", "-o", d + "/t"],
                   input=C, text=True, check=True)
    sys.exit(subprocess.run([d + "/t"], timeout=20).returncode)
