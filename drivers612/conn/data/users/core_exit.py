"""Inject late probe and panic registration into actual IPAM init/exit."""
from pathlib import Path
import os, subprocess, tempfile
if not __debug__: raise SystemExit("assertions required")
root = Path(__file__).resolve().parents[1]
src = Path('src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa.c')
cases = ('normal', 'late-probe', 'panic', 'late-panic', 'pm-fail',
         'platform-fail', 'pci-fail', 'pci', 'rtp-fail', 'oom')
stub = r"""
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdlib.h>
#define __init
#define __exit
#define subsys_initcall(x)
#define pr_debug(...)
#define mutex_init(p)
#define INIT_LIST_HEAD(p)
#define kzalloc(n,f) (mode==9 ? NULL : calloc(1,n))
#define kfree(p) do { if ((p)==ipa3_ctx) bad |= pm||pci||plat||rtp||panic_set||wan; free(p); } while(0)
struct core {void *hw_stats;} *ipa3_ctx;
int running_emulation, mode, bad, pm, pci, plat, rtp, panic_set, wan, drained;
#define register_pm_notifier(p) (mode==4 ? -EBUSY : (pm=1,0))
#define unregister_pm_notifier(p) do {bad |= !pm; pm=0;} while(0)
#define pci_register_driver(p) (mode==6 ? -EIO : (pci=1,0))
#define pci_unregister_driver(p) do {bad |= !pci; pci=0;} while(0)
#define platform_driver_register(p) (mode==5 ? -EINVAL : (plat=1,0))
#define platform_driver_unregister(p) do {bad |= !plat; if(mode==1) wan=1; plat=0;} while(0)
#define ipa_rtp_genl_init() (mode==8 ? -ENOMEM : (rtp=1,0))
#define ipa_rtp_genl_deinit() do {bad |= !rtp; rtp=0;} while(0)
#define ipa3_wwan_cleanup() (wan=0)
#define ipa3_drain_ready() do {drained=1; if(mode==3) panic_set=1;} while(0)
#define ipa3_va_md_exit() ((void)0)
#define ipa3_unregister_panic_hdlr() (panic_set=0)
#define ipa_ssr_driver_dump_deinit()
"""
main = r"""
int main(int argc, char **argv){
    mode=atoi(argv[1]);
    running_emulation=mode==6 || mode==7;
    int want=mode==4 ? -EBUSY : mode==5 ? -EINVAL : mode==6 ? -EIO : mode==9 ? -ENOMEM : 0;
    int rc=ipa_module_init();
    bad |= rc!=want;
    if(!rc){
        bad |= !ipa3_ctx || pci!=running_emulation || pm==running_emulation ||
               plat==running_emulation || rtp!=(!running_emulation && mode!=8);
        panic_set=mode==2;
        ipa_module_exit();
    }
    return !!(bad || ipa3_ctx || pm || pci || plat || rtp || panic_set || wan || (mode==3 && !drained));
}
"""
def run(text):
    assert text.count('ipa3_register_panic_hdlr();') == 1
    assert text.count('ipa3_wwan_init();') == 1
    assert '.remove' not in text.split('static struct platform_driver ipa_plat_drv = {')[1].split('};')[0]
    start = text.index('static int __init ipa_module_init(void)')
    start = text.index('#ifdef CONFIG_IPA_RTP\nstatic bool ipa_rtp_registered;') if 'static bool ipa_rtp_registered;' in text else start
    c = stub + text[start:text.index('subsys_initcall(ipa_module_init)')]
    c += text[text.index('static void __exit ipa_module_exit(void)'):text.index('module_exit(ipa_module_exit)')] + main
    with tempfile.TemporaryDirectory(dir=root) as td:
        exe=td+'/run'
        subprocess.run(['cc','-Wall','-Werror','-DCONFIG_IPA_RTP','-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-','-o',exe],input=c,text=True,check=True,env=dict(os.environ,TMPDIR=td))
        failures=[]
        for i,name in enumerate(cases):
            p=subprocess.run([exe,str(i)],capture_output=True)
            assert p.returncode in (0,1) and not p.stderr,(name,p.returncode,p.stderr)
            if p.returncode: failures.append(name)
        return failures
before=subprocess.check_output(['git','show','e7c79af7:drivers612/conn/data/'+str(src)],cwd=root,text=True)
for label,text in [('before',before),('current',(root/src).read_text())]:
    failures=run(text)
    print(label,'failed', failures,'of',len(cases))
    assert failures==(list(cases[1:9]) if label=='before' else [])
