#include <stdio.h>
#include <stdbool.h>
#include <errno.h>
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define IS_ENABLED(x) 0
#define input_info(...)
#define input_err(...)
#define IS_ERR_OR_NULL(x) (!(x))
#define IRQ_HANDLED 1
#define IRQF_TRIGGER_LOW 2
#define SEC_INPUT_STATE_POWER_ON 2
#define SEC_INPUT_STATE_POWER_OFF 0
#define SEC_INPUT_STATE_LPM 1
#define SEC_ERROR -1
#define SEC_SUCCESS 0
#define STM_TS_EVENT_BUFF_SIZE 16
#define STM_TS_READ_ONE_EVENT 1
#define STM_TS_READ_ALL_EVENT 2
#define STM_TS_CMD_CLEAR_ALL_EVENT 3
#define SEC_TS_DEBUG_PRINT_ONEEVENT 1
#define container_of(p,t,f) ((t*)((char*)(p)-offsetof(t,f)))
#define msecs_to_jiffies(ms) (ms)
#define dev_get_drvdata(dev) ((dev)->driver)
typedef unsigned char u8;
struct completion {int done;};
struct work_struct {int queued;};
struct device {void *platform_data,*driver;};
struct i2c_client {struct device dev;};
struct sec_ts_plat_data {
 int power_state,irq_gpio,sec_ws; void *irq_workqueue;
 struct completion resume_done; struct work_struct irq_work;
};
struct stm_ts_data {
 struct sec_ts_plat_data *plat_data; struct i2c_client *client;
 int irq,modechange,charger_mutex,debug_flag; bool pm_irq_masked;
 int (*stm_ts_read)(struct stm_ts_data*,u8*,int,u8*,int);
 int (*stm_ts_write)(struct stm_ts_data*,u8*,int,u8*,int);
};
struct irqaction { int flags; int (*thread_fn)(int,void*); void *dev_id; };
struct irq_desc {int depth;struct irqaction *action;};
static struct irq_desc desc;
static struct sec_ts_plat_data pd;
static struct stm_ts_data chip;
static struct i2c_client client;
static int waits,reads,wakes,unbalanced,async_wait,inject_running,gpio,events,clears,releases;
static int irq_thread(int,void*);
static struct irqaction action={IRQF_TRIGGER_LOW,irq_thread,&chip};
static int gpio_to_irq(int gpio_num){return gpio_num;}
static struct irq_desc *irq_to_desc(int n){assert(n==17);return &desc;}
static int gpio_get_value(int n){assert(n==17);return gpio;}
static int order_bad;
static void mutex_lock(int *lock){
 assert(!*lock);
 if(lock==&chip.charger_mutex&&!chip.modechange)order_bad++;
 if(lock==&chip.modechange)assert(!chip.charger_mutex);
 *lock=1;
}
static void stm_ts_sync_wirecharger(struct stm_ts_data *ts,bool reset){assert(pd.resume_done.done);}
static void mutex_unlock(int *lock){assert(*lock);*lock=0;}
static void disable_irq_nosync(int n){assert(n==17);++desc.depth;}
static void disable_irq(int n){
 disable_irq_nosync(n);
 assert(!chip.charger_mutex); /* never wait for the thread under it */
 if(inject_running){inject_running=0;irq_thread(n,&chip);}
}
static void enable_irq(int n){assert(n==17);if(!desc.depth)unbalanced++;else desc.depth--;}
static void __pm_wakeup_event(int ws,int time){assert(time==500);wakes++;}
static bool queue_work(void *wq,struct work_struct *work){
 assert(wq);if(work->queued)return false;
 work->queued=1;return true;
}
static void sec_input_handler_wait_resume_work(struct work_struct*);
static void flush_work(struct work_struct *work){
 assert(pd.irq_workqueue);
 if(work->queued){work->queued=0;sec_input_handler_wait_resume_work(work);}
}
static void reinit_completion(struct completion *c){c->done=0;}
static void complete_all(struct completion *c){c->done=1;}
static int wait_for_completion_interruptible_timeout(struct completion *c,int time){
 assert(time==500);
 if(c->done)return 1;
 waits++;return async_wait;
}
static void stm_ts_release_all_finger(struct stm_ts_data *ts){releases++;}
/* DRIVER */
static int bus_read(struct stm_ts_data *ts,u8 *reg,int count,u8 *data,int len){
 int ret;
 /* READ */
 assert(pd.resume_done.done);
 reads++;
 if(*reg==STM_TS_READ_ONE_EVENT){data[0]=1;data[7]=events;}
 else assert(*reg==STM_TS_READ_ALL_EVENT && len==events*16 && len<=480);
 return 0;
}
static int bus_write(struct stm_ts_data *ts,u8 *reg,int count,u8 *data,int len){
 assert(*reg==STM_TS_CMD_CLEAR_ALL_EVENT);clears++;return 0;
}
static int irq_thread(int irq,void *ptr){
 struct stm_ts_data *ts=ptr;
 int ret,remain_event_count=0;
 u8 read_event_buff[MAX_EVENT_COUNT*STM_TS_EVENT_BUFF_SIZE]={0};
 /* IRQ */
 return IRQ_HANDLED;
}
static void init(int state){
 pd=(struct sec_ts_plat_data){.power_state=state,.irq_gpio=17,.irq_workqueue=&pd,.resume_done={1}};
 client.dev=(struct device){&pd,&chip};
 chip=(struct stm_ts_data){.plat_data=&pd,.client=&client,.irq=17,.stm_ts_read=bus_read,.stm_ts_write=bus_write};
 desc=(struct irq_desc){0,&action};
 waits=reads=wakes=unbalanced=async_wait=inject_running=gpio=events=clears=releases=0;
}
static void interrupt(void){if(!desc.depth)irq_thread(17,&chip);}
static void suspend_dev(void){assert(!stm_ts_i2c_pm_suspend(&client.dev));assert(!pd.resume_done.done);}
static void resume_dev(void){assert(!stm_ts_i2c_pm_resume(&client.dev));assert(pd.resume_done.done);}
static int failures;
#define CHECK(name,cond) do {bool pass=(cond)&&!unbalanced&&!chip.modechange&&!chip.charger_mutex&&!order_bad; printf("%s %s depth=%d waits=%d reads=%d wakes=%d\n",pass?"PASS":"FAIL",name,desc.depth,waits,reads,wakes);failures+=!pass;}while(0)
int main(void){
 init(2);interrupt();CHECK("normal",reads==1&&!waits&&!wakes);
 init(2);suspend_dev();interrupt();disable_irq(17);enable_irq(17);resume_dev();interrupt();
 CHECK("suspend-window",!waits&&reads==1&&!desc.depth);
 init(2);inject_running=1;suspend_dev();disable_irq(17);enable_irq(17);resume_dev();
 CHECK("in-flight",!waits&&reads==1&&!desc.depth);
 init(2);suspend_dev();disable_irq(17);enable_irq(17);interrupt();resume_dev();interrupt();
 CHECK("resume-window",!waits&&reads==1&&!desc.depth);
 init(2);suspend_dev();int depth=desc.depth;resume_dev();interrupt();
 CHECK("early-abort",depth==1&&!desc.depth&&reads==1);
 init(2);disable_irq(17);suspend_dev();depth=desc.depth;resume_dev();
 CHECK("nested-owner",depth==2&&desc.depth==1);
 init(2);suspend_dev();pd.power_state=0;disable_irq(17);resume_dev();resume_dev();
 CHECK("changed-state",desc.depth==1);
 init(0);disable_irq(17);suspend_dev();depth=desc.depth;resume_dev();
 CHECK("powered-off",depth==1&&desc.depth==1&&!reads&&!wakes);
 init(1);suspend_dev();interrupt();int deferred=pd.irq_work.queued&&wakes==1&&!reads&&desc.depth==1;
 resume_dev();flush_work(&pd.irq_work);
 CHECK("lpm-wake",deferred&&!desc.depth&&reads==1&&!waits);
 init(1);suspend_dev();interrupt();disable_irq(17);resume_dev();flush_work(&pd.irq_work);
 CHECK("lpm-owner",desc.depth==1&&reads==1);
 init(1);suspend_dev();interrupt();disable_irq(17);flush_work(&pd.irq_work);resume_dev();
 CHECK("lpm-timeout-owner",desc.depth==1&&waits==1&&!reads);
 init(1);suspend_dev();interrupt();async_wait=-1;flush_work(&pd.irq_work);resume_dev();
 CHECK("lpm-interrupted",!desc.depth&&waits==1&&!reads);
 init(1);suspend_dev();interrupt();irq_thread(17,&chip);depth=desc.depth;resume_dev();flush_work(&pd.irq_work);
 CHECK("already-queued",depth==1&&!desc.depth&&reads==1);
 init(1);suspend_dev();interrupt();resume_dev();pd.power_state=2;suspend_dev();flush_work(&pd.irq_work);resume_dev();
 CHECK("prior-work",reads==1&&!waits&&!desc.depth);
 init(2);pd.irq_workqueue=NULL;suspend_dev();interrupt();resume_dev();interrupt();
 CHECK("no-queue",reads==1&&!waits&&!desc.depth);
 init(2);gpio=1;interrupt();CHECK("deasserted",!reads&&!waits);
 init(2);events=30;interrupt();CHECK("fifo-30",reads==2&&!clears&&!releases);
 init(2);events=31;interrupt();CHECK("fifo-31",reads==1&&clears==1&&releases==1);
 return failures?1:0;
}
