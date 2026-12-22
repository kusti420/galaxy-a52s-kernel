"""Every failure while the callback tables are built is reported and leaves nothing behind."""
from hostlib import *

fn=''
for kind in ['preinstall','postinstall','uninstall']:
    for prefix in ['sde_core_irq','sde_irq']:
        fn+=extract('sde/'+prefix+'.c',prefix+'_'+kind)
if 'msm_irq_preinstall(dev);' in extract('msm_drv.c','msm_irq_install'):
    fn+=extract('msm_drv.c','msm_irq_preinstall')
for kind in ['postinstall','install','uninstall']:
    fn+=extract('msm_drv.c','msm_irq_'+kind)
pre=re.search(r'(?:void|int) \(\*irq_preinstall\)[^;]+',read('msm_kms.h')).group()
run((here/'irq-install-fixture.c').read_text().replace('PRE;',pre+';').replace('// EXTRACT',fn))
