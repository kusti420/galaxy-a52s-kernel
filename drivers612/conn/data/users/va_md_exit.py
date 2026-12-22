"""Run both bus probe tails, the VA dump callback and IPAM exit with a copied notifier."""
from pathlib import Path
import os, subprocess, tempfile
if not __debug__: raise SystemExit('assertions required')
root = Path(__file__).resolve().parents[1]
src = Path('src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa.c')
cases = ('platform', 'opt-log', 'populate', 'disabled', 'pci', 'no-probe',
         'retry-opt', 'retry-populate', 'late-probe', 'pci-opt', 'unregister-error',
         'duplicate', 'failed-reprobe')
stub = r"""
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#define __exit
#define IS_ENABLED(x) (x)
#define IPAERR_BOOTUP(...)
#define IPADBG_BOOTUP(...)
#define IPADBG(...)
#define NOTIFY_OK 1
#define EPROBE_DEFER 517
struct notifier_block {int (*notifier_call)(struct notifier_block *,unsigned long,void *); int priority;};
struct ipa_minidump_data {struct ipa_minidump_data *entry; int data;};
struct core {void *hw_stats; struct ipa_minidump_data *minidump_list_head;} *ipa3_ctx;
int mode, active, attempts, releases, regions, live, bad, drained, logged, running_emulation;
struct notifier_block cb;
#define pr_err(...) (++logged)
#define list_for_each_entry_safe(i,n,h,e) for(i=*(h); i && ((n=i->e),1); i=n)
#define list_del(p) do {bad |= active; ipa3_ctx->minidump_list_head=*(p);} while (0)
#define kfree(p) do {if ((void *)(p)==(void *)ipa3_ctx) bad |= active || !drained; else --live; free(p);} while(0)
#define qcom_va_md_add_region(p) (++regions)
int qcom_va_md_register(const char *name, struct notifier_block *nb) {
    assert(!strcmp(name,"ipa_mini"));
    attempts++;
    if (mode==3) return -ENODEV;
    if (active) return -EEXIST;
    cb=*nb; active=1; return 0;
}
int qcom_va_md_unregister(const char *name, struct notifier_block *nb) {
    assert(!strcmp(name,"ipa_mini") && active && cb.notifier_call==nb->notifier_call);
    assert(drained && ipa3_ctx);
    releases++; active=0;
    return mode==10 ? -EINVAL : 0;
}
#define ipa_opt_log_init() (fail_opt ? -EINVAL : 0)
#define ipa3_pre_init(a,b) preinit(fail_opt)
#define of_platform_populate(...) (fail_pop ? -EIO : 0)
#define pci_clear_master(p)
#define pci_release_region(p,n)
#define pci_disable_device(p)
#define platform_driver_unregister(p) do {if (mode==8) assert(!probe(0,0));} while(0)
#define pci_unregister_driver(p)
#define unregister_pm_notifier(p)
#define ipa3_wwan_cleanup()
#define ipa3_drain_ready() (drained=1)
#define ipa3_unregister_panic_hdlr()
#define ipa_ssr_driver_dump_deinit()
"""
main = r"""
int main(int argc, char **argv) {
    mode=atoi(argv[1]);
    running_emulation=mode==4 || mode==9;
    ipa3_ctx=calloc(1,sizeof(*ipa3_ctx));
    int opt=mode==1 || mode==6 || mode==9, pop=mode==2 || mode==7;
    int success=mode!=1 && mode!=2 && mode!=5 && mode!=9;
    if (mode!=5 && mode!=8) {
        int rc=probe(opt,pop);
        bad |= rc!=(opt ? -ENODEV : pop ? -EIO : 0);
        if (rc) bad |= active || attempts;
        if (mode==6 || mode==7 || mode==11) bad |= probe(0,0)!=0;
        if (mode==12) bad |= probe(1,0)!=-ENODEV;
    }
    int want=CONFIG_QCOM_VA_MINIDUMP && success && mode!=3;
    if (mode!=8) bad |= active!=want;
    if (active) {
        cb.notifier_call(&cb,0,NULL);
        bad |= !regions || regions!=live;
    }
    ipa_module_exit();
    return !!(bad || active || ipa3_ctx || releases!=want || live ||
              attempts!=(CONFIG_QCOM_VA_MINIDUMP && success) ||
              logged!=(CONFIG_QCOM_VA_MINIDUMP && mode==10));
}
"""
def run(t, enabled):
    def part(start,end):
        a=t.index(start)
        return t[a:t.index(end,a)]
    c=stub+part('#if IS_ENABLED(CONFIG_QCOM_VA_MINIDUMP)\nstatic int qcom_va_md_ipa_notif_handler','static u32 get_ipa_gen')
    c+="""
int preinit(int fail_opt) {
    int result;
    if (CONFIG_QCOM_VA_MINIDUMP) {
        struct ipa_minidump_data *item=calloc(1,sizeof(*item));
        item->entry=ipa3_ctx->minidump_list_head;
        ipa3_ctx->minidump_list_head=item;
        live++;
    }
"""
    c+=part('ipa3_ctx->mhi_ctrl_state = IPA_MHI_CTRL_NOT_SETUP;\n\n','fail_rmnet_ll_init:').split(';',1)[1]
    c+='fail_rmnet_ll_init:\n'+part('fail_gsi_map:\n','if (ipa3_ctx->reg_collection_base)').split(':',1)[1]
    c+='return result;\n}\nint probe(int fail_opt,int fail_pop) {int result; if (running_emulation) {\n'
    c+=part('result = ipa3_pre_init(&ipa3_res, &platform_dev);','\n}')
    c+='\n}\n'+part('result = ipa3_pre_init(&ipa3_res, pdev_p);\n\tif (result)', '\n}').replace('skip_repeat_pre_init:', '')
    c+='\n}\n'+part('static void __exit ipa_module_exit(void)','module_exit(ipa_module_exit)')+main
    with tempfile.TemporaryDirectory(dir=root) as td:
        exe=td+'/run'
        subprocess.run(['cc','-Wall','-Werror','-DCONFIG_QCOM_VA_MINIDUMP='+str(enabled),'-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-','-o',exe],input=c,text=True,check=True,env=dict(os.environ,TMPDIR=td))
        failures=[]
        for i,name in enumerate(cases):
            p=subprocess.run([exe,str(i)],capture_output=True)
            assert p.returncode in (0,1) and not p.stderr,(name,p.returncode,p.stderr)
            if p.returncode: failures.append(name)
        return failures
before=subprocess.check_output(['git','show','a6c63cbf:drivers612/conn/data/'+str(src)],cwd=root,text=True)
for label,text in [('before',before),('current',(root/src).read_text())]:
    if label=='current':
        init=text.split('static int __init ipa_module_init(void)')[1].split('subsys_initcall')[0]
        assert init.index('INIT_LIST_HEAD(&ipa3_ctx->minidump_list_head)') < init.index('pci_register_driver(')
    for enabled in (0,1):
        failures=run(text,enabled)
        print(label,'VA_MD',enabled,'failed',failures,'of',len(cases))
        assert failures==([n for n in cases if n!='no-probe'] if enabled and label=='before' else [])
