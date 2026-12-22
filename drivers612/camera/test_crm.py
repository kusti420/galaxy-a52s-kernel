"""Run extracted CRM link control and timer callbacks against host stubs.

Run python3 test_crm.py work/drivers after regenerating the camera tree.
Only the two callbacks come from the driver. Allocation, handle lookup,
locks and device events are simulated, so this cannot verify concurrency.
"""
from pathlib import Path
import resource
import subprocess
import sys
import tempfile

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
src = (Path(sys.argv[1]) / 'cam_req_mgr/cam_req_mgr_core.c').read_text()

def function(signature):
    start = src.index(signature)
    return src[start:src.index('\n}', start)+2]

code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <errno.h>
#define CAM_ERR(...)
#define CAM_DBG(...)
#define CAM_WARN(...)
#define CAM_CRM_LINK_STATE_READY 2
#define CAM_CRM_LINK_STATE_IDLE 1
#define CAM_REQ_MGR_LINK_ACTIVATE 1
#define CAM_REQ_MGR_LINK_DEACTIVATE 2
#define CAM_REQ_MGR_LINK_EVT_RESUME 3
#define CAM_REQ_MGR_LINK_EVT_PAUSE 4
#define CAM_REQ_MGR_WATCHDOG_TIMEOUT 5000
#define MAX_LINKS_PER_SESSION 2
#define spin_lock_bh mutex_lock
#define spin_unlock_bh mutex_unlock
static void mutex_lock(int *p) { assert(!*p); *p = 1; }
static void mutex_unlock(int *p) { assert(*p); *p = 0; }
static struct { int crm_lock; } core, *g_crm_core_dev = &core;
struct cam_req_mgr_link_evt_data {int evt_type, link_hdl, dev_hdl, req_id;};
static int events, resets, failure;
static void event(struct cam_req_mgr_link_evt_data *e) { events++; }
static struct ops {void (*process_evt)(struct cam_req_mgr_link_evt_data *);} ops = {event};
struct cam_req_mgr_connected_device {int dev_hdl; struct ops *ops;};
struct cam_req_mgr_link_control {int num_links, link_hdls[2], ops, init_timeout[2];};
struct cam_req_mgr_timer_notify {int link_hdl; bool state;};
static struct timer {bool pause_timer;} timer;
static struct cam_req_mgr_core_link {
    int link_state_spin_lock, state, lock, skip_init_frame, num_devs, link_hdl;
    struct timer *watchdog;
    struct cam_req_mgr_connected_device l_dev[1];
} link = {.state=1, .link_hdl=3, .num_devs=1, .l_dev={{1,&ops}}};
static void *cam_get_link_priv(int h) { return h == 3 ? &link : NULL; }
static void *cam_get_device_priv(int h) { return NULL; }
static void __cam_req_mgr_sof_freeze(void) {}
static void crm_timer_reset(struct timer *t) { assert(t); resets++; }
static void crm_timer_exit(struct timer **t) { *t=NULL; }
static int crm_timer_init(struct timer **t,int timeout,void *parent,void (*cb)(void)) {
    if (failure) return -ENOMEM;
    if (*t) return -EINVAL;
    *t=&timer;
    return 0;
}
'''
code += function('static int cam_req_mgr_cb_notify_timer(')
code += function('int cam_req_mgr_link_control(')
code += r'''
int main(int argc, char **argv) {
    struct cam_req_mgr_link_control ctl = {1,{3},1,{5}};
    struct cam_req_mgr_timer_notify flush = {3,false};
    if (argc > 1) {
        failure=1;
        assert(cam_req_mgr_link_control(&ctl)==-ENOMEM);
        assert(!link.lock && !core.crm_lock && !link.link_state_spin_lock);
        assert(link.state==1 && !link.watchdog && !link.skip_init_frame && !events);
        failure=0;
    }
    for (int i=0; i<20; ++i) {
        ctl.ops=1;
        assert(cam_req_mgr_link_control(&ctl)==0);
        assert(link.watchdog && timer.pause_timer && events==2*i+1);
        if (argc > 1) {
            assert(cam_req_mgr_link_control(&ctl)==-EINVAL);
        }
        assert(!link.lock && !core.crm_lock && !link.link_state_spin_lock);
        assert(link.watchdog && link.state==2 && events==2*i+1);
        timer.pause_timer=false;
        flush.state=false;
        assert(cam_req_mgr_cb_notify_timer(&flush)==0 && timer.pause_timer);
        flush.state=true;
        assert(cam_req_mgr_cb_notify_timer(&flush)==0 && !timer.pause_timer);
        assert(resets==2*i+2);
        flush.link_hdl=1;
        assert(cam_req_mgr_cb_notify_timer(&flush)==-EINVAL);
        flush.link_hdl=3;
        ctl.ops=2;
        assert(cam_req_mgr_link_control(&ctl)==0);
        assert(cam_req_mgr_cb_notify_timer(&flush)==-EPERM && !link.watchdog);
    }
}
'''
with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
    exe = Path(temp)/'test'
    subprocess.run(['cc','-x','c','-','-o',exe],input=code,text=True,check=True)
    results = [subprocess.run([exe,*args]).returncode for args in ([],['fail-init'])]
    print('normal, allocation failure:',results)
    sys.exit(any(results))
