"""The callback tables are freed even when the runtime resume in uninstall fails."""
from hostlib import *

fn=''
for kind in ['preinstall','postinstall','uninstall']:
    for prefix in ['sde_core_irq','sde_irq']:
        fn+=extract('sde/'+prefix+'.c',prefix+'_'+kind)
for kind in ['postinstall','install','uninstall']:
    fn+=extract('msm_drv.c','msm_irq_'+kind)
uninit=extract('msm_drv.c','msm_drm_uninit')
drain=re.search(r'if \(kms && kms->irq > 0\) \{.*?\n\t\}',uninit,re.S).group()
chain=['pm_runtime_get_sync(dev);',drain,'msm_irq_uninstall(ddev);','pm_runtime_put_sync(dev);']
assert [uninit.index(x) for x in chain]==sorted(uninit.index(x) for x in chain)
pre=re.search(r'int \(\*irq_preinstall\)[^;]+',read('msm_kms.h')).group()
header=(here/'irq-install-fixture.c').read_text().split('// EXTRACT')[0].replace('PRE;',pre+';')
run(header+(here/'irq-runtime-pm-fixture.c').read_text().replace('// EXTRACT',fn).replace('// UNINIT','\n'.join(chain)))
