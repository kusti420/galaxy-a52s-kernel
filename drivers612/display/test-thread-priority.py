"""Display workers get FIFO 16 on their own task, and only live workers get work."""
from hostlib import *

fn=extract('msm_drv.c','msm_drm_display_thread_priority_worker')+extract('msm_drv.c','msm_drm_display_thread_create')
run(r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
struct task_struct{int fifo,tgid;char comm[8];struct task_struct *group_leader;};
static struct task_struct leader={.group_leader=&leader},tasks[8],*current;
struct kthread_worker{struct task_struct *task;};
struct kthread_work{void (*fn)(struct kthread_work*);};
struct sched_param{int sched_priority;};
#define SCHED_FIFO 1
static int sched_setscheduler(struct task_struct *t,int p,struct sched_param *s){t->fifo=s->sched_priority;return 0;}
struct drm_device{int x;};struct device{int x;};
struct drm_crtc{struct{int id;}base;};
struct msm_drm_thread{struct drm_device *dev;struct task_struct *thread;unsigned crtc_id;struct kthread_worker worker;};
struct msm_drm_private{int num_crtcs;struct drm_crtc *crtcs[2];struct msm_drm_thread disp_thread[2],event_thread[2];
 struct task_struct *pp_event_thread;struct kthread_worker pp_event_worker;struct kthread_work thread_priority_work;};
static int made,failat,dead;
static struct task_struct *start(struct kthread_worker *w){
 if(++made==failat)return (struct task_struct*)-12L;
 struct task_struct *t=&tasks[made];t->group_leader=&leader;w->task=t;return t;}
#define kthread_run(f,w,...) start(w)
#define IS_ERR(p) ((long)(p)<0 && (long)(p)>-4096)
#define PTR_ERR(p) ((int)(long)(p))
#define kthread_init_worker(w) ((w)->task=NULL)
#define kthread_init_work(w,f) ((w)->fn=(f))
static void kthread_queue_work(struct kthread_worker *w,struct kthread_work *k){
 if(!w->task){dead++;return;} current=w->task;k->fn(k);}
#define kthread_flush_work(k) ((void)0)
#define kthread_stop(t) ((void)0)
#define DISP_DEV_ERR(...) ((void)0)
#define pr_warn(...) ((void)0)
""" + fn + r"""
int main(void){
 struct drm_crtc c={{1}};struct drm_device d;struct device dev;int bad=0;
 (void)current;
 for(failat=0;failat<=3;failat+=3){
  struct msm_drm_private p={.num_crtcs=1,.crtcs={&c}};
  made=dead=0;for(int i=0;i<8;i++)tasks[i]=(struct task_struct){0};leader.fifo=0;
  int r=msm_drm_display_thread_create(&p,&d,&dev);
  int fifo=0;for(int i=1;i<=3;i++)fifo+=tasks[i].fifo==16;
  int ok=!dead && !leader.fifo && (failat? r==-12 : r==0&&fifo==3);
  printf("%s fail_at=%d rc=%d fifo_workers=%d work_on_dead=%d\n",ok?"PASS":"FAIL",failat,r,fifo,dead);bad+=!ok;
 }
 return bad;
}
""")
