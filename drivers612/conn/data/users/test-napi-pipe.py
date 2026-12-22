"""WAN RX NAPI must be on before a channel can interrupt, and closing a pipe must never wait on a NAPI that is off.
Seen 2026-12-20: a modem crash between pipe setup and interface up left recovery in napi_disable() forever.
Usage: test-napi-pipe.py IPA_V3"""
from pathlib import Path
import tempfile,subprocess,re,sys,os
here=Path(__file__).resolve().parent
src=(Path(sys.argv[1])/'rmnet_ipa.c').read_text()
dp=(Path(sys.argv[1])/'ipa_dp.c').read_text()
probe=src[src.index('ipa3_wwan_probe(struct platform_device *pdev)\n{'):]; probe=probe[:probe.index('\n}\n')]
add=probe.index('netif_napi_add('); on=probe.find('napi_enable(',add)
PROBE_ON=int(0<on<probe.index('register_netdev(dev)'))
down=dp[dp.index('int ipa_teardown_sys_pipe(u32 clnt_hdl)\n{'):]; down=down[:down.index('\n}\n')]
PIPE_OFF=int('napi_disable(ep->sys->napi_obj)' in down)
def fn(name,need=True):
    m=re.findall(r'^(?:static )?(?:void|int) '+name+r'\([^;]*?\)\s*\{.*?^\}',src,re.M|re.S)
    assert len(m)==1 or (not m and not need),name
    return m[0]+'\n' if m else ''
start=fn('ipa_wwan_napi_start',False)+(fn('ipa3_wwan_napi_off',False) or 'static void ipa3_wwan_napi_off(void){}\n')
start=f'#define PROBE_ON {PROBE_ON}\n#define PIPE_OFF {PIPE_OFF}\n'+start
v1=re.search(r'^(?:static )?int handle3_ingress_format\([^;]*?\)\s*\{.*?^\}',src,re.M|re.S)[0]
a=v1.index('\tmutex_lock(&rmnet_ipa3_ctx->pipe_handle_guard);'); b=v1.index('\t/* construct default WAN RT tbl')
ingress='static int ingress(void)\n{\n\tint ret = 0, ingress_eps_mask = 0;\n\tbool rmnet_config;\n'+v1[a:b]+'\treturn ret;\nend:\n\t(void)ingress_eps_mask;\n\treturn ret;\n}\n'
# Replay all setup entry guards and the publication order in remove.
lock='mutex_lock(&rmnet_ipa3_ctx->pipe_handle_guard);'
remove=src.split('static void ipa3_wwan_remove(struct platform_device *pdev)',1)[1].split('ipa_teardown_pipes();',1)[0]
closed=int('atomic_set(&rmnet_ipa3_ctx->is_initialized, 0);' in remove)
# Execute the actual admission transitions, starting a reprobe closed.
def transition(body, value):
    statement=f'rmnet_ipa3_ctx->pipes_closing = {value};'
    if statement not in body: return ''
    text=body[body.rindex(lock,0,body.index(statement)):].split('mutex_unlock(&rmnet_ipa3_ctx->pipe_handle_guard);',1)[0]
    return text+'mutex_unlock(&rmnet_ipa3_ctx->pipe_handle_guard);'
publish=transition(probe[:probe.index('register_netdev(dev)')], 'false')
closing=transition(remove, 'true')
gates=''
for i,name in enumerate(('handle3_ingress_format','handle3_egress_format','ipa_setup_cons_pipes','ipa_setup_prod_pipes')):
    body=fn(name).split(lock,1)[1]
    end=('ret = ipa_setup_sys_pipe(', 'rc = ipa_setup_sys_pipe(', 'for (i =', 'for (i =')[i]
    guard=body[:body.index(end)]
    gates+=f'static int gate{i}(void){{ {lock} {guard} mutex_unlock(&rmnet_ipa3_ctx->pipe_handle_guard); return 0; }}\n'
c=r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
typedef uint32_t u32;
enum {WWAN_DEVICE_INACTIVE,WWAN_DEVICE_ACTIVE};
enum {RMNET_INGRESS_MAX=4,RMNET_EGRESS_MAX=4,IPA_AP_INGRESS_NONE=0,IPA_AP_INGRESS_EP_LOW_LAT=4};
struct napi_struct {int on;};
struct ipa3_wwan_private {int device_status,resource_granted_completion; struct napi_struct napi; bool napi_on;};
struct net_device {struct ipa3_wwan_private priv; const char *name;} dev={.name="rmnet_ipa0"};
static struct {int ep_type,status;} ingress_pipe_status[4],egress_pipe_status[4];
static struct {int number_of_eps;} egress_ioctl_v2_data,ingress_ioctl_v2_data;
static bool prod_pipes_setup_complete,cons_pipes_setup_complete;
static struct {bool ipa_napi_enable;} ipa3_rmnet_res={true};
static struct {bool rmnet_ctl_enable,rmnet_ll_enable; u32 ipa_num_pipes; struct {int valid;} ep[8];} ipa3={true,false,8},*ipa3_ctx=&ipa3;
static struct {bool pipes_closing; int pipe_handle_guard,is_ssr,is_initialized,ipa_to_apps_ep_cfg,ingress_eps_mask; bool wan_rt_table_setup;
 u32 ipa3_to_apps_hdl,apps_to_ipa3_hdl; struct ipa3_wwan_private *wwan_priv;} wan={.is_initialized=1,.ipa3_to_apps_hdl=-1,.apps_to_ipa3_hdl=-1,.wwan_priv=&dev.priv},*rmnet_ipa3_ctx=&wan;
#define netdev_priv(d) (&(d)->priv)
#define IPAWANDBG(...)
#define IPAWANERR(...)
#define atomic_read(p) (*(p))
#define reinit_completion(c) (*(c)=0)
#define mutex_lock(l) assert(!(*(l))++)
#define mutex_unlock(l) assert((*(l))--==1)
#define lockdep_assert_held(l) assert(*(l)==1)
#define __maybe_unused __attribute__((unused))
static int ctl_fails,irq,polling;
static void napi_enable(struct napi_struct *n){ if(n->on){puts(" BUG: enabled twice");exit(1);} n->on=1; }
static void napi_disable(struct napi_struct *n){ if(!n->on){puts(" HANG: disabled while off");exit(1);} n->on=0; }
#define TEARDOWN_OFF @OFF@
static int gate2(void),gate3(void);
static int ipa_setup_prod_pipes(struct net_device *d,bool c){return gate3();}
static int ipa_setup_cons_pipes(struct net_device *d,bool c){return gate2();}
static int ipa3_teardown_apps_low_lat_pipes(void){return 0;}
static int ipa3_teardown_apps_low_lat_data_pipes(void){return 0;}
static int ipa3_setup_apps_low_lat_cons_pipe(bool r,void *p){return ctl_fails;}
/* as ipa_dp.c: an interrupt at channel start schedules NAPI, which is lost while NAPI is off; teardown waits for interrupt mode */
static void napi_synchronize(struct napi_struct *n){ if(!n->on){puts(" HANG: waits for a NAPI that is off");exit(1);} }
static int ipa_setup_sys_pipe(int *cfg,u32 *h){ if(ipa3.ep[3].valid) return -EINVAL; ipa3.ep[3].valid=1; *h=3; if(irq && !dev.priv.napi.on) polling=1; return 0; }
static int ipa_teardown_sys_pipe(u32 h){ if(h>=8 || !ipa3.ep[h].valid) return -EINVAL; if(h==3){ if(polling){puts(" HANG: interrupt was lost, pipe never leaves polling mode");exit(1);}
 if(TEARDOWN_OFF) napi_disable(&dev.priv.napi); else napi_synchronize(&dev.priv.napi); } ipa3.ep[h].valid=0; return 0; }
"""+gates+f"\n#define CLOSED {closed}\n"+start+fn('ipa_teardown_pipes')+fn('__ipa_wwan_open')+ingress+r"""
static void check(void){ if(ipa3.ep[3].valid && !dev.priv.napi.on){puts(" pipe open, NAPI off: packets would be stuck");} }
int main(int argc,char **argv){
 int m=atoi(argv[1]); if(m>=10 && m<20){ irq=1; m-=10; }
 if(m==7) ipa3_rmnet_res.ipa_napi_enable=false; else if(PROBE_ON) napi_enable(&dev.priv.napi);
 if(m==0){ assert(!ingress()); ipa_teardown_pipes(); }                       /* modem crash before interface up */
 if(m==1){ assert(!ingress()); __ipa_wwan_open(&dev); check(); ipa_teardown_pipes(); }
 if(m==2){ __ipa_wwan_open(&dev); assert(!ingress()); check(); ipa_teardown_pipes(); }
 if(m==3){ __ipa_wwan_open(&dev); ipa_teardown_pipes(); __ipa_wwan_open(&dev); }  /* down and up without a pipe */
 if(m==4) for(int i=0;i<3;i++){ assert(!ingress()); __ipa_wwan_open(&dev); check(); ipa_teardown_pipes(); }
 if(m==5){ ctl_fails=-5; assert(ingress()); ipa_teardown_pipes(); }          /* WAN pipe open, control pipe failed */
 if(m==6){ assert(!ingress()); assert(ingress()); __ipa_wwan_open(&dev); check(); ipa_teardown_pipes(); } /* repeated ioctl */
 if(m==7){ __ipa_wwan_open(&dev); assert(!dev.priv.napi.on); }
 if(m==8 || m==9){
   __ipa_wwan_open(&dev); assert(!ingress());
   wan.is_ssr=m==9;
   if(CLOSED) wan.is_initialized=0;
   @CLOSE@
   ipa_teardown_pipes();
   int rc=ingress();
   ipa3_wwan_napi_off();
   if(!wan.is_ssr) ipa_teardown_pipes(); /* unregister calls ndo_stop */
   if(!rc || ipa3.ep[3].valid || wan.pipe_handle_guard) return 1;
   return 0;
 }
 if(m>=30){
   int (*gate[])(void)={gate0,gate1,gate2,gate3};
   wan.is_initialized=0;
   wan.pipes_closing=true;
   @PUBLISH@
   int rc;
   if(m<34) rc=gate[m-30]();
   else {
     ingress_ioctl_v2_data.number_of_eps=m==34;
     egress_ioctl_v2_data.number_of_eps=m==35;
     rc=__ipa_wwan_open(&dev);
   }
   if(rc || wan.pipe_handle_guard) {printf(" probe window rc=%d",rc);return 1;}
 } else if(m>=20){
   int (*gate[])(void)={gate0,gate1,gate2,gate3};
   if(gate[m-20]()) return 1;
   if(CLOSED) wan.is_initialized=0;
   @CLOSE@
   if(!gate[m-20]()) return 1;
 }
 assert(!wan.pipe_handle_guard);
 if(PROBE_ON) ipa3_wwan_napi_off();
 if(m!=7 && dev.priv.napi.on){ puts(" NAPI left on without a pipe"); return 1; }
 return 0;
}
"""
c=c.replace('@OFF@',str(PIPE_OFF)).replace('@PUBLISH@',publish).replace('@CLOSE@',closing)
with tempfile.TemporaryDirectory(dir=here) as tmp:
    exe=tmp+'/napi'
    subprocess.run(['cc','-Wall','-Werror','-Wno-unused-label','-Wno-unused-function','-Wno-unused-variable','-Wno-unused-but-set-variable','-std=gnu11','-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-o',exe,'-'],input=c,text=True,env=dict(os.environ,TMPDIR=tmp),check=True)
    failed=[]
    for m in [*range(10),10,11,12,14,16,*range(20,24),*range(30,36)]:
        r=subprocess.run([exe,str(m)],timeout=5,capture_output=True,text=True)
        if r.returncode not in (0,1): raise RuntimeError((m,r.returncode,r.stderr))
        if r.returncode or r.stdout: failed.append(m); print(f'case {m}:{r.stdout.rstrip()}')
# coalescing polls before the default pipe is ready: its context may only be read behind the ready flag
bare=len(re.findall(r'wan_def_sys =\s*ipa3_ctx->ep\[ipa_ep_idx\]\.sys;',dp))
if bare: failed.append('default'); print(f'{bare} reads of a default pipe that may not exist')
print(f'{len(failed)}/26 failed',failed)
sys.exit(bool(failed))
