"""Model final loader completions in cancel_sync with the real IPA ready dispatch."""
from pathlib import Path
import os, subprocess, tempfile
if not __debug__: raise SystemExit("assertions required")
root = Path(__file__).resolve().parents[1]
src = root/'src/dataipa/drivers/platform/msm/ipa/ipa_v3'
def fn(text, name):
    start = text.index(name+'\n{')
    return text[start:text.index('\n}', start)+2]+'\n'
def run(rev, hib):
    def read(name):
        p = src/name
        if not rev: return p.read_text()
        return subprocess.check_output(['git', 'show', rev+':drivers612/conn/data/'+str(p.relative_to(root))],cwd=root,text=True)
    core, wan = read('ipa.c'), read('rmnet_ipa.c')
    assert core.count('ipa_trigger_ipa_ready_cbs();') == 1
    assert core.count('ipa3_post_init(&ipa3_res,') == 3
    c=r"""
#include <stdlib.h>
#include <assert.h>
#include <stdbool.h>
#define __exit
#define IS_ENABLED(x) (x)
#define IPAWANDBG(...)
#define kfree free
static struct platform_device *m_pdev;
static int ipa3_scheduled_probe, ipa3_fw_loading_work, ipa3_xbl_init_work;
static int ipa3_fw_load_failure_handle, running_emulation, mode;
static int platform, pm, wwan, pending;
struct ipa_ready_cb_info { void (*ready_cb)(void *); void *user_data; int link; };
static struct core { void *hw_stats; struct ipa_ready_cb_info *ipa_ready_cb_list; } *ipa3_ctx;
#define list_for_each_entry_safe(i,n,h,l) for(i=*(h),n=NULL;i;i=n)
#define list_del(p) do {ipa3_ctx->ipa_ready_cb_list=NULL; --pending;} while(0)
#define schedule_work(p) (*(p)=1)
#define platform_driver_unregister(p) (platform=0)
#define pci_unregister_driver(p) abort()
#define unregister_pm_notifier(p) (pm=0)
#define ipa3_wwan_cleanup() (wwan=0)
#define ipa3_va_md_exit() ((void)0)
#define ipa3_unregister_panic_hdlr() ((void)0)
#define ipa_ssr_driver_dump_deinit() ((void)0)
"""
    c+=fn(wan,'static void ipa3_ready_cb(void *user_data)')
    c+=fn(core,'static inline void ipa_trigger_ipa_ready_cbs(void)')
    c+=r"""
static inline void cancel_work_sync(int *w) {
    assert(!platform && !pm && !wwan && ipa3_ctx);
    if (*w && w!=&ipa3_scheduled_probe) {
        if(w==&ipa3_fw_loading_work && mode==4) ipa3_fw_load_failure_handle=1;
        else ipa_trigger_ipa_ready_cbs();
    }
    *w=0;
}
#define cancel_delayed_work_sync cancel_work_sync
"""
    if 'void ipa3_wwan_cancel_ready(void)' in wan:
        c+=fn(wan,'void ipa3_wwan_cancel_ready(void)')
    if 'static void __exit ipa3_drain_ready(void)' in core:
        c+=fn(core,'static void __exit ipa3_drain_ready(void)')
    c+=fn(core,'static void __exit ipa_module_exit(void)')
    c+=r"""
int main(int argc, char **argv){
    mode=atoi(argv[1]);
    platform=pm=wwan=1;
    ipa3_ctx=calloc(1,sizeof(*ipa3_ctx));
    if(mode){
        pending=1;
        ipa3_ctx->ipa_ready_cb_list=calloc(1,sizeof(struct ipa_ready_cb_info));
        ipa3_ctx->ipa_ready_cb_list->ready_cb=ipa3_ready_cb;
    }
    switch(mode){
        case 1: ipa_trigger_ipa_ready_cbs(); break;
        case 2: ipa3_fw_loading_work=1; break;
        case 3: ipa3_fw_load_failure_handle=1; break;
        case 4: ipa3_fw_loading_work=1; break;
        case 5: break; /* registered but never triggered */
        case 6: ipa3_xbl_init_work=1; break;
    }
    ipa_module_exit();
    return !!(ipa3_ctx || pending || ipa3_scheduled_probe || ipa3_fw_loading_work ||
               ipa3_fw_load_failure_handle || ipa3_xbl_init_work || pm || platform || wwan);
}
"""
    with tempfile.TemporaryDirectory(dir=root) as td:
        exe=td+'/run'
        subprocess.run(['cc','-Wall','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all','-DCONFIG_HIBERNATION='+str(hib),'-DCONFIG_DEEPSLEEP=0','-x','c','-','-o',exe],input=c,text=True,check=True,env=dict(os.environ,TMPDIR=td))
        failed=[]
        for i in range(6+hib):
            rc=subprocess.run([exe,str(i)]).returncode
            assert rc in (0,1),rc
            if rc: failed.append(i)
        print(rev or 'current','hibernation',hib,'failed',failed,'of',6+hib)
        assert failed==(list(range(1,6+hib)) if rev else [])
for hib in [0,1]:
    run('e5c5342d',hib)
    run(None,hib)
