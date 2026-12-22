#undef pm_runtime_resume_and_get
#undef pm_runtime_put_sync
#undef sde_clear_all_irqs
#undef sde_disable_all_irqs
#undef irq_set_affinity_notifier
#undef free_irq
static int outer,outer_put,inner_put,clears,disables,unbinding,deny;
static int resume_inner(void){
 resumes++;
 if(unbinding && deny)return -EIO;
 pm++;
 return 0;
}
static void put_ref(int is_outer){
 if(is_outer){assert(outer==1);outer--;outer_put++;}
 else {assert(pm==1);pm--;inner_put++;}
}
#define pm_runtime_get_sync(d) do {assert(!outer);outer++;}while(0)
#define pm_runtime_resume_and_get(d) resume_inner()
#define pm_runtime_put_sync(d) put_ref((d)==dev)
#define sde_clear_all_irqs(k) do{assert(pm==1);clears++;}while(0)
#define sde_disable_all_irqs(k) do{assert(pm==1);disables++;}while(0)
#define irq_set_affinity_notifier(i,p) do{assert((i)==42);notify=((p)!=NULL);}while(0)
#define free_irq(i,d) do{assert(live&&!notify&&(i)==42);live--;}while(0)
static void *dev;
// EXTRACT
static int trial(struct sde_kms *s,int id,int deny_pm){
 struct drm_device *ddev=s->dev;
 struct msm_kms *kms=&s->base;
 struct sde_irq *o=&s->irq_obj;
 int ready=id!=1, initial=id!=8, final=ready&&!deny_pm;
 assert(!held&&!pm&&!outer&&!live&&!notify&&!domain&&!o->total_irqs);
 fail=id;deny=deny_pm;domain=1;kms->irq=-1;
 allocs=req=flags_set=resumes=outer_put=inner_put=clears=disables=unbinding=0;
 int r=msm_irq_install(ddev,42);
 assert(r==(id==6?-EBUSY:id==1?-ENOMEM:0));
 assert(held==ready*3 && o->total_irqs==ready*4 && req==ready);
 assert(live==(!r)&&notify==(!r)&&pm==0&&resumes==initial);
 unbinding=1;
 // UNINIT
 assert(!live&&!notify&&!domain&&!pm&&!outer&&outer_put==1);
 assert(resumes==initial+ready&&inner_put==initial+final);
 assert(clears==initial+final&&disables==initial+final);
 int leak=held!=0;
 assert(held==3*leak && o->total_irqs==4*leak);
 assert(!!o->irq_cb_tbl==leak&&!!o->enable_counts==leak&&!!o->irq_counts==leak);
 printf("case=%d deny_pm=%d rc=%d inner_attempts=%d inner_puts=%d outer_puts=%d refs=%d clears=%d disables=%d held=%d count=%u leak=%d\n",id,deny,r,resumes,inner_put,outer_put,pm+outer,clears,disables,held,o->total_irqs,leak);
 if(leak){
  /* Record the baseline leak before reclaiming the host fixture. */
  assert(ready&&deny);
  kfree(o->irq_cb_tbl);kfree(o->enable_counts);kfree(o->irq_counts);*o=(struct sde_irq){0};
 }
 return leak;
}
int main(void){
 int n=0,ids[]={0,6,8,1};
 for(int i=0;i<4;i++)for(int denied=0;denied<2;denied++){
   struct ops ops={sde_irq_preinstall,sde_irq_postinstall,sde_irq_uninstall};
   struct intr hw={4};
   struct sde_kms s={.base={-1,&ops},.hw_intr=&hw};
   struct msm_drm_private p={&s.base}; struct drm_device d={&p,&s}; s.dev=&d;
   n+=trial(&s,ids[i],denied);
   assert(!trial(&s,0,0));
 }
 printf("leaked_sets=%d\n",n);
 return n;
}
