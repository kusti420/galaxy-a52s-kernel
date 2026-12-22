"""Only an IRQ that was acquired is released, once, before the mode objects go."""
from hostlib import *

uninit=extract('msm_drv.c','msm_drm_uninit')
drain=re.search(r'if \(kms && kms->irq > 0\) \{.*?\n\t\}',uninit,re.S)
drain=drain.group() if drain else ''
if drain: assert uninit.index(drain)<uninit.index('drm_mode_config_cleanup(ddev);'),'IRQ freed after mode cleanup'
fn=extract('msm_drv.c','msm_irq_postinstall')+extract('msm_drv.c','msm_irq_install')
fn+=extract('msm_drv.c','msm_irq_uninstall')
pre=re.search(r'(?:void|int) \(\*irq_preinstall\)[^;]+',read('msm_kms.h')).group()
ret='return 0;' if pre.startswith('int') else ''
run(r"""
#include <errno.h>
#include <stdio.h>
struct msm_kms;struct ops{PRE;int (*irq_postinstall)(struct msm_kms*);void (*irq_uninstall)(struct msm_kms*);};
struct msm_kms{int irq;struct ops *funcs;};
struct msm_drm_private{struct msm_kms *kms;};
struct drv{const char *name;};struct drm_device{struct msm_drm_private *dev_private;struct drv *driver;};
static int req,frees,badfree,live,notify,fail,hw;
#define IRQ_NOTCONNECTED (1U<<31)
#include <assert.h>
#define BUG_ON(x) assert(!(x))
#define msm_irq NULL
#define NULL ((void*)0)
#define request_irq(i,a,b,c,d) (req++,fail?-EBUSY:(live=1,0))
static void release(void){frees++;if(!live||notify)badfree++;live=0;}
#define free_irq(i,d) release()
#define irq_set_affinity_notifier(i,p) (notify=0)
static PREFN{RET}
static int post(struct msm_kms *k){return 0;}
static void un(struct msm_kms *k){hw++;}
static void msm_irq_preinstall(struct drm_device *d){}
""".replace('PRE;',pre+';').replace('PREFN',pre.replace('(*irq_preinstall)','preinstall')).replace('RET',ret)
+fn+r"""
static void teardown(struct drm_device *ddev){struct msm_kms *kms=ddev->dev_private->kms;
"""+drain+r"""
 msm_irq_uninstall(ddev);}
int main(void){
 struct ops o={preinstall,post,un};struct drv drv={"msm"};int bad=0;
 int irqs[]={-ENXIO,42,42};
 for(int i=0;i<3;i++){
  struct msm_kms k={-1,&o};struct msm_drm_private p={&k};struct drm_device d={&p,&drv};
  req=frees=badfree=live=hw=0;fail=i==1;notify=i==2;
  int r=msm_irq_install(&d,irqs[i]);teardown(&d);
  int ok=!badfree&&!live&&(i==0?r==-ENXIO&&!req&&!frees: i==1?r==-EBUSY&&!frees : r==0&&frees==1&&hw==1);
  printf("%s case=%d rc=%d requested=%d freed=%d bad_free=%d\n",ok?"PASS":"FAIL",i,r,req,frees,badfree);bad+=!ok;
 }
 return bad;
}
""")
