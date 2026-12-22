"""Peer oracle: NEW selects address, matching DEL or reset removes it.
One FIFO owns pending work with at most one queued instance per work item.
Check actual connect arguments and final address, not downstream QMI."""
from pathlib import Path
import argparse
import re
import subprocess as sp
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("revision_or_file", nargs="?", default="4441ac05")
rev = parser.parse_args().revision_or_file
path = "drivers612/conn/data/src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_qmi_service.c"
if Path(rev).is_file():
    src = Path(rev).read_text()
else:
    try:
        commit = sp.check_output(["git", "rev-parse", "--verify", "--end-of-options", rev+"^{commit}"], text=True).strip()
        src = sp.check_output(["git", "show", commit+":"+path], text=True)
    except sp.CalledProcessError:
        parser.error("run in the kernel checkout or supply ipa_qmi_service.c")
if 'create_singlethread_workqueue("clnt_req")' not in src:
    parser.error("unsupported queue")
legacy = 'DECLARE_DELAYED_WORK(ipa3_work_svc_exit,' in src
code = f"#define LEGACY {int(legacy)}\n" + r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define IPAWANDBG(...)
#define IPAWANERR(...)
#define READ_ONCE(v) (v)
#define unlikely(v) (v)
#define AF_QIPCRTR 42
struct work_struct {int x;};
struct qmi_handle {void *sock; int sock_lock;} c={&c,1},*ipa_q6_clnt=&c;
static int depth;
#if !LEGACY
#define DEFINE_MUTEX(name) int name=2
static DEFINE_MUTEX(ipa3_ind_lock);
int ipa3_peer_lock=1,ipa3_ind_tx_lock=1;
static int stack[2];
static void mutex_lock(int *lock){
    assert(depth<2 && (!depth || stack[depth-1]<*lock));
    stack[depth++]=*lock;
}
static void mutex_unlock(int *lock){
    assert(depth>0 && stack[depth-1]==*lock);
    depth--;
}
#endif
#define sockaddr_qrtr sockaddr
struct qmi_service {int node,port;};
struct sockaddr {unsigned sq_family,sq_node,sq_port;};
struct {struct sockaddr server_sq;} ctx,*ipa3_qmi_ctx=&ctx;
bool workqueues_stopped;
typedef void (*work)(struct work_struct*);
work pending[8],ipa3_work_svc_arrive,ipa3_work_svc_exit;
int n, calls;
struct sockaddr connected;
int kernel_connect(void *s,struct sockaddr *a,int l,int f){
#if !LEGACY
    assert(depth==2 && stack[0]==1 && stack[1]==2);
#endif
    connected=*a; calls++; return -1;
}
static bool enqueue(work fn){
    for(int i=0;i<n;i++) if(pending[i]==fn) return false;
    if(n>=8) abort();
    pending[n++]=fn;
    return true;
}
#define queue_delayed_work(q,w,t) enqueue(*(w))
static void drain(void){
    while(n){
        work fn=pending[0];
        memmove(pending,pending+1,(--n)*sizeof(work));
        fn(NULL);
        assert(!depth);
    }
}
"""
if not legacy:
    decl, = re.findall(r'^static unsigned int ipa3_server_seq, ipa3_connect_seq;',src,re.M)
    code+=decl+"\n"
for name in ("exit","event_notify_svc_new","event_notify_net_reset","event_notify_svc_exit","arrive"):
    if name=="exit" and not legacy:
        continue
    fn, = re.findall(r"^static (?:void|int) ipa3_q6_clnt_svc_"+name+r"\([^{};]*\)\s*\{.*?^\}",src,re.M|re.S)
    if name=="arrive":
        fn=re.sub(r"^\s*struct ipa_master_driver_init_complt_ind_msg_v01 ind[^;]*;", "", fn, flags=re.M)
        fn=fn[:fn.index("if (rc < 0)")]+ "(void)rc;}"
    code+=fn+"\n"
code+=r"""
#define NEW(s) ipa3_q6_clnt_svc_event_notify_svc_new(&c,&s)
#define DEL(s) ipa3_q6_clnt_svc_event_notify_svc_exit(&c,&s)
#define RESET() ipa3_q6_clnt_svc_event_notify_net_reset(&c)
struct qmi_service old={7,8}, fresh={7,9}, other={6,9}, none={0,0};
static int matches(struct sockaddr a,struct qmi_service target){
    return a.sq_family==(target.node?42:0) && a.sq_node==target.node && a.sq_port==target.port;
}
static int total, failures;
static void check(const char *label,struct qmi_service expected,int count){
    drain();
    int ok=matches(ctx.server_sq,expected) && calls==count && (!count || matches(connected,expected));
    total++; failures+=!ok;
    printf("%s %-29s calls=%d connect=%u/%u/%u final=%u/%u/%u expected=%d/%d calls=%d\n",
           ok?"PASS":"FAIL",label,calls,connected.sq_family,connected.sq_node,connected.sq_port,
           ctx.server_sq.sq_family,ctx.server_sq.sq_node,ctx.server_sq.sq_port,expected.node,expected.port,count);
}
static void setup(void){
    NEW(old); drain();
    if(!matches(connected,old)) abort();
    calls=0; connected=(struct sockaddr){0};
}
int main(void){
    ipa3_work_svc_arrive=ipa3_q6_clnt_svc_arrive;
#if LEGACY
    ipa3_work_svc_exit=ipa3_q6_clnt_svc_exit;
#endif
    setup(); DEL(old); check("ordinary-exit",none,0);
    setup(); RESET(); check("ordinary-reset",none,0);
    setup(); DEL(old); drain(); NEW(fresh); check("prompt-exit-new",fresh,1);
    setup(); RESET(); drain(); NEW(fresh); check("prompt-reset-new",fresh,1);
    setup(); NEW(old); NEW(fresh); check("coalesced-arrivals",fresh,1);
    setup(); NEW(old); NEW(old); check("coalesced-same-port",old,1);
    setup(); DEL(old); NEW(fresh); check("delayed-exit-new",fresh,1);
    setup(); DEL(old); NEW(old); check("delayed-exit-same-port",old,1);
    setup(); RESET(); NEW(fresh); check("reset-new",fresh,1);
    setup(); RESET(); NEW(old); check("reset-same-port",old,1);
    setup(); NEW(fresh); DEL(old); check("stale-del-pending",fresh,1);
    setup(); NEW(fresh); drain(); DEL(old); check("stale-del-after-worker",fresh,1);
    setup(); NEW(fresh); drain(); DEL(other); check("stale-del-same-port-other-node",fresh,1);
    setup(); NEW(old); DEL(old); NEW(fresh); check("coalesced-del-new",fresh,1);
    setup(); NEW(old); RESET(); NEW(fresh); check("coalesced-reset-new",fresh,1);
    setup(); NEW(fresh); DEL(fresh); check("withdrawn-before-worker",none,0);
    setup(); NEW(fresh); c.sock=NULL; check("socket-gone",fresh,0); c.sock=&c;
    setup(); NEW(fresh); workqueues_stopped=true; check("stopped-arrival",fresh,0);
    printf("%d/%d failing\n",failures,total);
    return failures!=0;
}
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    exe=Path(tmp)/"test"
    sp.run(["cc","-Wall","-Werror","-x","c","-","-o",exe],input=code,text=True,check=True)
    sys.exit(sp.run([exe],timeout=5).returncode)
