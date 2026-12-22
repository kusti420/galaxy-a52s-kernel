from pathlib import Path
import tempfile,subprocess,re,os
if not __debug__: raise SystemExit("assertions required")
exec(Path(__file__).with_name('cold.py').read_text().split("main=r'''")[0])
core=net.with_name('ipa.c')
t=net.read_text()
base+=t[t.index('static int __init'):t.index('MODULE_LICENSE')]
base+=r'''
#undef kfree
#define kfree(p) free(p)
static struct core {void *hw_stats;} *ipa3_ctx;
static int running_emulation, ipa_plat_drv, detached;
#define pci_unregister_driver(p) abort()
#define unregister_pm_notifier(p) ((void)0)
#define ipa3_drain_ready() assert(detached && !active && !rmnet_ipa3_ctx)
#define ipa3_va_md_exit() ((void)0)
#define ipa3_unregister_panic_hdlr() ((void)0)
#define ipa_ssr_driver_dump_deinit() ((void)0)
#define platform_driver_unregister core_driver_unregister
static void platform_driver_unregister(int *p){
    assert(p==&ipa_plat_drv && ipa3_ctx);
    assert(!detached++);
}
'''
main=r'''
int main(int argc, char **argv){
  int ctx=atoi(argv[1]), mode=atoi(argv[2]);
  ipa3_ctx=calloc(1,sizeof(*ipa3_ctx));
  if(ctx){
    rmnet_ipa3_ctx=calloc(1,sizeof(*rmnet_ipa3_ctx));
    rmnet_ipa3_ctx->lcl_mdm_subsys_notify_handle=&ipa3_lcl_mdm_ssr_notifier;
    rmnet_ipa3_ctx->rmt_mdm_subsys_notify_handle=&ipa3_rmt_mdm_ssr_notifier;
  }
  if(mode>=1 && mode<=3){
    fail=-12;
    assert(ipa_late_init()==-12);
    assert(!active && !!rmnet_ipa3_ctx==ctx);
    fail=0;
    if(mode==3 && ctx) assert(wwan_register_driver()==0);
  }
  if(mode==2 || mode==4) {
    assert(!ipa_late_init());
    ipa_late_exit();
  }
  ipa_module_exit();
  return !!(!detached || active || ipa3_ctx || registrations!=removals || rmnet_ipa3_ctx || freed!=ctx || notifiers!=2*ctx);
}
'''
for label,text in [('before',subprocess.check_output(['git','show','5bc6425e:drivers612/conn/data/'+str(core.relative_to(root))],text=True)),('after',core.read_text())]:
 c=base+text[text.index('static void __exit ipa_module_exit'):text.index('module_exit(ipa_module_exit)')]+main
 with tempfile.TemporaryDirectory(dir=root) as td:
  exe=td+'/run'
  subprocess.run(['cc','-g','-DCONFIG_RMNET_IPA3=1','-Wall','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-','-o',exe],input=c,text=True,check=True,env=dict(os.environ,TMPDIR=td))
  failures=[]
  for ctx in (0,1):
   for mode in range(5):
    p=subprocess.run([exe,str(ctx),str(mode)],capture_output=True)
    if p.returncode:
      assert p.returncode==1 and not p.stderr,(p.returncode,p.stderr)
      failures.append((ctx,mode))
  print(label,len(failures),'/10 failed',failures)
  assert failures==([(0,2),(0,4),(1,0),(1,1),(1,2),(1,3),(1,4)] if label=='before' else [])
