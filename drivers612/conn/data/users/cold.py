from pathlib import Path
import tempfile,subprocess,re,os
if not __debug__: raise SystemExit("assertions required")
os.chdir(Path(__file__).resolve().parents[1])
root=Path.cwd()
ipa=root/'src/dataipa/drivers/platform/msm/ipa'
net=ipa/'ipa_v3/ipa_net.c'
ns={'__file__':str(root/'test-wwan-cleanup.py')}
exec((root/'test-wwan-cleanup.py').read_text().split('c += r"""\nint main(void)')[0],ns)
base=ns['c'].replace('if (fail) return -1;', 'if (fail) return fail;')
assert 'int main(' not in base
base+=r'''
#define IS_ENABLED(x) (x)
#define __init
#define __exit
#define IPADBG(...)
#define IPAERR(...)
#define fs_initcall(x)
#define module_exit(x)
#define NULL_LOG 0
#define RNDIS_IPA_ERROR(...)
#define NCM_IPA_ERROR(...)
#define pr_info(...)
static int attempted, logfail, errmask, released;
static void *ipa_rndis_logbuf,*ipa_ncm_logbuf;
#define ipc_log_context_create(a,b,c) (logfail ? NULL : &net)
#define ipc_log_context_destroy(p) do { assert((p)==&net); ++released; } while (0)
'''
for i,n in enumerate(['rndis','ncm']):
 t=(ipa/f'ipa_clients/{n}_ipa.c').read_text()
 for op in ['init','cleanup']:
  symbol=f'{n}_ipa_{op}_module'
  func=re.search(r'^(?:int|void) '+symbol+r'\(void\)\s*\{.*?^\}',t,re.S|re.M)[0]
  if op=='init':
   func=func.replace(symbol,'real_'+symbol)
   func+=f'\nint {symbol}(void) {{ attempted |= {2<<i}; if(errmask & {2<<i}) return -{21+i}; return real_{symbol}(); }}\n'
  base+=func+'\n'
main=r'''
int main(int argc, char **argv){
  int ctx=atoi(argv[1]);
  int fault=atoi(argv[2]);
  errmask=fault;
  logfail=atoi(argv[3]);
  fail=errmask&1 ? -12 : 0;
  if(ctx){
    rmnet_ipa3_ctx=calloc(1,sizeof(*rmnet_ipa3_ctx));
    rmnet_ipa3_ctx->lcl_mdm_subsys_notify_handle=&ipa3_lcl_mdm_ssr_notifier;
    rmnet_ipa3_ctx->rmt_mdm_subsys_notify_handle=&ipa3_rmt_mdm_ssr_notifier;
  }
  int expected=fail ? -12 : errmask&2 ? -21 : errmask&4 ? -22 : 0;
  int rc=ipa_late_init();
  int bad=rc!=expected || attempted!=(fail?0:errmask&2?2:6);
  if(ctx && active && rmnet_ipa3_ctx) rmnet_ipa3_ctx->wwan_priv=&net;
  if(rc==0) ipa_late_exit();
  bad|=active!=!fail || registrations!=!fail || removals;
  bad|=!!rmnet_ipa3_ctx!=ctx || freed || notifiers;
  bad|=ipa_ncm_logbuf!=NULL || ipa_rndis_logbuf!=NULL;
  bad|=released!=(logfail || fail || (errmask&2) ? 0 : (errmask&4) ? 1 : 2);
  if(!bad){
    fail=errmask=0;
    for(int i=0;i<3;i++){
      bad|=ipa_late_init()!=0 || !active || !!rmnet_ipa3_ctx!=ctx;
      if(ctx && rmnet_ipa3_ctx && i==0 && (fault&1)) rmnet_ipa3_ctx->wwan_priv=&net;
      ipa_late_exit();
      bad|=ctx && (!rmnet_ipa3_ctx || IPA_NETDEV()!=&net || net || pm);
      bad|=!active || registrations!=1 || removals || freed || notifiers;
      bad|=ipa_ncm_logbuf!=NULL || ipa_rndis_logbuf!=NULL;
    }
  }
  ipa3_wwan_cleanup();
  bad|=net!=ctx || pm!=ctx;
  bad|=active || registrations!=removals || rmnet_ipa3_ctx!=NULL || freed!=ctx || notifiers!=2*ctx;
  if(bad)printf("ctx=%d fault=%d logfail=%d expected=%d got=%d attempted=%d active=%d\n",ctx,fault,logfail,expected,rc,attempted,active);
  return !!bad;
}
'''
for label,text in [('before',subprocess.check_output(['git','show','5bc6425e:drivers612/conn/data/'+str(net.relative_to(root))],text=True)),('reload',subprocess.check_output(['git','show','e5c5342d:drivers612/conn/data/'+str(net.relative_to(root))],text=True)),('after',net.read_text())]:
 c=base+text[text.index('static int __init'):text.index('MODULE_LICENSE')]+main
 with tempfile.TemporaryDirectory(dir=root) as td:
  exe=td+'/run'
  subprocess.run(['cc','-g','-DCONFIG_RMNET_IPA3=1','-Wall','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-','-o',exe],input=c,text=True,check=True,env=dict(os.environ,TMPDIR=td))
  failures=[]
  for ctx in (0,1):
   for mask in range(8):
    for logfail in (0,1):
     p=subprocess.run([exe,str(ctx),str(mask),str(logfail)],text=True,capture_output=True)
     if p.returncode:
      assert p.returncode==1 and p.stdout and not p.stderr,(p.returncode,p.stderr)
      failures.append(p.stdout.strip())
  print(label,len(failures),'/32 failed',*failures[:4],sep='\n')
  assert len(failures)=={'before':32,'reload':32,'after':0}[label]
