#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <assert.h>
typedef unsigned u32;
typedef int atomic_t;
struct list_head {struct list_head *next;};
struct sde_irq {u32 total_irqs; struct list_head *irq_cb_tbl; atomic_t *enable_counts,*irq_counts; int cb_lock;};
struct msm_kms;
struct ops { PRE; int (*irq_postinstall)(struct msm_kms*); void (*irq_uninstall)(struct msm_kms*); };
struct msm_kms {int irq; struct ops *funcs;};
struct msm_drm_private {struct msm_kms *kms;};
struct drm_device {struct msm_drm_private *dev_private; void *dev;};
struct intr {u32 sde_irq_map_size;};
struct sde_kms {struct msm_kms base; struct drm_device *dev; struct intr *hw_intr; struct sde_irq irq_obj; int irq_num,irq_enabled,affinity_notify;};
static int fail,allocs,held,pm,req,live,notify,domain,flags_set,resumes;
static void *alloc(size_t n,size_t size){
 if(++allocs==fail)return NULL;
 void *p=calloc(n,size); assert(p); held++;return p;
}
#define kcalloc(n,size,g) alloc(n,size)
#define kfree(p) do{if(p)held--;free(p);}while(0)
#define SDE_ERROR(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define pr_err(...) ((void)0)
#define BUG_ON(x) assert(!(x))
#define sde_in_trusted_vm(k) (fail==8)
#define pm_runtime_resume_and_get(d) (resumes++,fail==4?-EIO:++pm)
#define pm_runtime_put_sync(d) (--pm)
#define sde_clear_all_irqs(k) assert(pm>0)
#define sde_disable_all_irqs(k) assert(pm>0)
#define spin_lock_init(p) (*(p)=1)
#define spin_lock_irqsave(p,f) do{assert(*(p));(f)=1;}while(0)
#define spin_unlock_irqrestore(p,f) assert(f)
#define INIT_LIST_HEAD(p) ((p)->next=(p))
#define list_empty(p) ((p)->next==(p))
#define atomic_set(p,v) (*(p)=(v))
#define atomic_read(p) (*(p))
#define to_sde_kms(k) ((struct sde_kms*)(k))
#define platform_get_irq(d,i) (fail==5?-ENXIO:42)
#define irq_set_status_flags(i,f) (flags_set++)
#define irq_set_affinity_notifier(i,p) (notify=1)
#define sde_core_irq_domain_fini(k) (domain--)
#define IRQ_NOTCONNECTED (1U<<31)
#define request_irq(i,a,b,c,d) (req++,fail==6?-EBUSY:(live=1,0))
#define free_irq(i,d) (live--)
#define LINUX_VERSION_CODE 612
#define KERNEL_VERSION(a,b,c) 515
// EXTRACT
static int run(int id,struct sde_kms *s){
 struct sde_irq *o=&s->irq_obj;
 int exp[]={0,-ENOMEM,-ENOMEM,-ENOMEM,-EIO,-ENXIO,-EBUSY,-EINVAL,0};
 fail=id; allocs=held=pm=req=live=notify=flags_set=resumes=0; domain=1;
 s->base.irq=-1;
 s->hw_intr->sde_irq_map_size=id==7?0:4;
 int r=msm_irq_install(s->dev,42);
 int ready=!exp[id]||id==6;
 int bad=(r!=exp[id]||req!=ready||flags_set!=ready||pm||live!=(!exp[id])||
     notify!=(!exp[id])||held!=3*ready||o->total_irqs!=4*ready||
     s->base.irq!=(!exp[id]?42:0)||resumes!=(id!=5&&id!=8));
 if(ready){
   assert(o->irq_cb_tbl&&o->enable_counts&&o->irq_counts);
   for(int i=0;i<4;i++)assert(list_empty(&o->irq_cb_tbl[i])&&!o->enable_counts[i]&&!o->irq_counts[i]);
 }else if(o->irq_cb_tbl||o->enable_counts||o->irq_counts)bad++;
 printf("case=%d rc=%d expected=%d requested=%d held=%d count=%u ",id,r,exp[id],req,held,o->total_irqs);
 if(!bad){
   if(s->base.irq>0){notify=0;live--;s->base.irq=0;}
   msm_irq_uninstall(s->dev);
   bad=held||pm||domain||o->total_irqs||o->irq_cb_tbl||o->enable_counts||o->irq_counts||live||notify;
 }else{
   /* Baseline may publish partial tables. Avoid traversing those in host cleanup. */
   free(o->irq_cb_tbl);free(o->enable_counts);free(o->irq_counts);*o=(struct sde_irq){0};
 }
 printf("bad=%d\n",bad); return !!bad;
}
int main(void){
 int n=0;
 for(int i=0;i<=8;i++){
   struct ops ops={sde_irq_preinstall,sde_irq_postinstall,sde_irq_uninstall};
   struct intr hw={4};
   struct sde_kms s={.base={-1,&ops},.hw_intr=&hw};
   struct msm_drm_private p={&s.base}; struct drm_device d={&p,&s}; s.dev=&d;
   n+=run(i,&s);
   assert(!run(0,&s));
 }
 printf("failures=%d\n",n);
 return n;
}
