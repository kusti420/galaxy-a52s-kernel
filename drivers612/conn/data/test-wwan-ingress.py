#!/usr/bin/env python3
"""Replay WWAN default-pipe ordering with hardware calls stubbed."""
from pathlib import Path
import tempfile
import subprocess

root = Path(__file__).resolve().parent
src = (root / "src/dataipa/drivers/platform/msm/ipa/ipa_v3/rmnet_ipa.c").read_text()
inner = src.split("static int ipa3_setup_apps_wan_cons_pipes(", 1)[1]
inner = inner[inner.index("/* Reject the whole ioctl"):inner.index("/* Setup default pipe */")]
outer = src.split("static int ipa_setup_cons_pipes(", 1)[1]
lock = outer[outer.index("mutex_lock("):outer.index("for (i = 0;")]
failure = outer[outer.index("if (rc == -EFAULT)"):outer.index("} else if (ingress_param[i].ingress_ep_type")]
success = outer.split("cons_pipes_setup_complete = true;", 1)[1].split("if ((dev->features", 1)[0]
program = r"""
#include <errno.h>
#include <stdio.h>
#define atomic_read(p) (*(p))
#define NETIF_F_GRO_HW 1
#define IPA_EP_NOT_ALLOCATED (-1)
#define IPAWANERR(...) ((void)0)
#define IPAWANERR_RL(...) ((void)0)
struct endpoint { int valid; };
struct context { int pipes_closing, pipe_handle_guard, features, is_initialized; struct endpoint ep[1]; };
static struct context state={.is_initialized=1}, *dev=&state, *ipa3_ctx=&state, *rmnet_ipa3_ctx=&state;
static void mutex_lock(int *p) { ++*p; }
static void mutex_unlock(int *p) { --*p; }
static int setup(int coal_ep_idx) {
""" + inner + """
    return 0;
}
static int configure(int index) {
""" + lock + """
    int rc = setup(index);
""" + failure + success + """
    return rc;
}
int main(void) {
    int errors = 0;
    for (int gro=0; gro<=1; ++gro)
        for (int status=-1; status<=1; ++status) {
            state.features = gro;
            state.ep[0].valid = status == 1;
            state.pipe_handle_guard = 0;
            int rc = configure(status < 0 ? -1 : 0);
            printf("GRO=%d coalescing=%d rc=%d balance=%d\\n",
                   gro, status, rc, state.pipe_handle_guard);
            errors += rc != (gro && status != 1 ? -EFAULT : 0) || state.pipe_handle_guard != 0;
        }
    return errors;
}
"""
with tempfile.TemporaryDirectory(dir=root) as tmp:
    exe = Path(tmp)/"test"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                   input=program, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
