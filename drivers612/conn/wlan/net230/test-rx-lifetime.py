#!/usr/bin/env python3
"""Exercise real DP init, shutdown and teardown with injected QDF failures."""
import pathlib
import subprocess
import re
import sys
import tempfile

source = pathlib.Path(sys.argv[1]).read_text()
def function(name):
    match = re.search(r'^(?:static )?(?:void|QDF_STATUS)\s+' + name + r'\(.*?\n}', source, re.M | re.S)
    if not match:
        raise ValueError(name)
    return match.group()

code = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define QDF_STATUS int
#define QDF_STATUS_SUCCESS 0
#define QDF_STATUS_E_FAILURE 1
#define QDF_STATUS_E_FAULT 2
#define QDF_IS_STATUS_SUCCESS(x) (!(x))
#define LINUX_VERSION_CODE 700
#define KERNEL_VERSION(a,b,c) 518
#define DP_RX_THREADS_INVALID 0
#define dp_info(...)
#define dp_err(...)
#define dp_debug(...)
#define qdf_mem_zero(p,n) memset(p,0,n)
#define qdf_nbuf_queue_head_init(...)
#define qdf_event_create(...)
#define qdf_event_destroy(...)
#define qdf_atomic_init(...)
#define qdf_init_waitqueue_head(...)
#define qdf_scnprintf(...)
#define cdp_cfg_get(...) gro
#define qdf_create_thread(...) (fail_task ? NULL : &task)
#define qdf_wake_up_process(...)
#define qdf_set_bit(...)
#define qdf_wake_up_interruptible(...)
#define qdf_mem_free(...)
#define netif_napi_add_weight(nd,n,...) ((n)->dev=(nd))
#define qdf_net_if_destroy_dummy_if(nd) (destroyed++)
#define dp_rx_thread_get_dummy_netdev_ptr(t) (&(t)->netdev)
#define dp_rx_thread_set_dummy_netdev_ptr(...)
struct net_device { int x; };
struct qdf_net_if;
struct napi { void *dev; int enabled; };
struct dp_rx_thread {
 int id,event_flag,start_event,shutdown_event;
 void *task;
 struct net_device netdev;
 struct napi napi;
};
struct dp_rx_tm_handle { int num_dp_rx_threads,state; struct dp_rx_thread **rx_thread; };
static int gro,fail_task,fail_net,task,waits,live,errors,destroyed,added;
static int qdf_net_if_create_dummy_if(struct qdf_net_if **p) {return fail_net;}
static void napi_enable(struct napi *n) { added++; live++; n->enabled++; }
static void napi_disable(struct napi *n) { if (!n->dev || !n->enabled--) errors++; live--; }
static void netif_napi_del(struct napi *n) { if (!n->dev || n->enabled) errors++; }
static int qdf_wait_single_event(int *event,int timeout) { waits++; return 0; }
"""
for suffix in ['thread_napi_init','thread_napi_deinit','thread_init','thread_deinit','shutdown','deinit']:
    code += '\n' + function('dp_rx_tm_' + suffix)
code += r"""
int main(void) {
 int failed=0;
 for(int mask=0;mask<16;mask++) {
  struct dp_rx_thread t={0}, first={0}, *threads[]={&first,&t,NULL};
  struct dp_rx_tm_handle h={3,0,threads};
  waits=live=errors=added=destroyed=fail_task=fail_net=0;
  gro=mask&1;
  dp_rx_tm_thread_init(&first,0);
  fail_task=mask&2; fail_net=mask&4;
  int ret=dp_rx_tm_thread_init(&t,1);
  int expected_fail=fail_task || (gro && fail_net);
  int expected_added=gro ? (fail_net ? 1:2):0;
  if(mask&8) gro=!gro;
  dp_rx_tm_deinit(&h);
  dp_rx_tm_deinit(&h);
  if(errors || live || added!=expected_added || destroyed!=added ||
     waits!=(expected_fail ? 2:4) || !!ret!=expected_fail) {
    printf("mask %d errors %d live %d waits %d added %d destroyed %d\n",
           mask,errors,live,waits,added,destroyed);
    failed++;
  }
 }
 printf("%d/16 failed\n",failed);
 return !!failed;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = pathlib.Path(tmp)/'rx'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
