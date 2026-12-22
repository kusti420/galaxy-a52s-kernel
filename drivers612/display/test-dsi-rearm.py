"""A FIFO error leaves the DSI error interrupt on again, after the soft reset."""
from hostlib import *

disp=read('dsi/dsi_display.c')
fn=''
if 'dsi_ctrl_rearm_error_interrupt(struct' in read('dsi/dsi_ctrl.c'):
    fn+=extract('dsi/dsi_ctrl.c','dsi_ctrl_rearm_error_interrupt')+extract('dsi/dsi_display.c','dsi_display_rearm_error_interrupt')
for kind in ['underflow','overflow']:
    fn+=extract('dsi/dsi_display.c','dsi_display_handle_fifo_'+kind)
run(r"""
#include <stdio.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t u32;typedef int spinlock_t;typedef int atomic_t;
struct work_struct{int x;};
struct dsi_ctrl;struct hw{struct{void (*error_intr_ctrl)(struct hw*,bool);}ops;};
struct dsi_ctrl{struct hw hw;struct{spinlock_t irq_lock;}irq_info;bool esd_check_underway;
 struct{int (*event_cb)(void*,u32,u32,u32,u32,u32,u32);void *event_usr_ptr;}recovery_cb;};
struct dsi_display_ctrl{struct dsi_ctrl *ctrl;int *phy;};
struct dsi_panel{int panel_mode;atomic_t esd_recovery_pending;};
struct dsi_display{struct dsi_panel *panel;int display_lock,ctrl_count,clk_master_idx;struct dsi_display_ctrl ctrl[2];
 void *dsi_clk_handle;struct work_struct fifo_underflow_work,fifo_overflow_work;bool is_spurious_interrupt;};
#define DSI_OP_VIDEO_MODE 0
#define DSI_OP_CMD_MODE 1
#define SDE_CONN_EVENT_VID_FIFO_OVERFLOW 1
#define BIT(n) (1U<<(n))
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
#define display_for_each_ctrl(i,d) for(i=0;i<(d)->ctrl_count;i++)
#define atomic_read(p) (*(p))
#define DSI_DEBUG(...) ((void)0)
#define DSI_INFO(...) ((void)0)
#define SDE_EVT32(...) ((void)0)
#define udelay(x) ((void)0)
#define spin_lock_irqsave(l,f) ((f)=++*(l))
#define spin_unlock_irqrestore(l,f) ((void)(f),--*(l))
#define mutex_lock(p) (++*(p))
#define mutex_unlock(p) (--*(p))
static int irq_on,clk,resets,early,dead,valid;
static void intr(struct hw *h,bool en){if(!clk||(en&&!resets))early++;irq_on=en;}
#define dsi_display_clk_ctrl(h,c,s) (clk+=(s))
#define DSI_ALL_CLKS 0
#define DSI_CLK_ON 1
#define DSI_CLK_OFF -1
static int dsi_display_soft_reset(void *d){resets++;return 0;}
static bool _dsi_display_validate_host_state(void *d){return valid;}
static void dsi_display_report_dead(void *d){dead++;}
static int dsi_ctrl_get_hw_version(struct dsi_ctrl *c){return 0x20050000;}
static int dsi_ctrl_reset(struct dsi_ctrl *c,int m){resets++;return 0;}
static int dsi_phy_lane_reset(int *p){return 0;}
static void dsi_ctrl_vid_engine_en(struct dsi_ctrl *c,bool e){}
""" + fn + r"""
int main(void){
 int bad=0;
 static const struct{const char *name;int mode,esd,valid,spurious,underway,want;}t[]={
  {"cmd",1,0,1,0,0,1},{"video",0,0,1,0,0,1},{"esd-recovery",1,1,1,0,0,0},{"host-off",1,0,0,0,0,0},
  {"spurious-during-esd-check",1,0,1,1,1,0},{"spurious",1,0,1,1,0,1}};
 for(int over=0;over<2;over++)for(int i=0;i<6;i++){
  struct dsi_ctrl c={.hw={{intr}},.esd_check_underway=t[i].underway};
  struct dsi_panel p={t[i].mode,t[i].esd};
  struct dsi_display d={.panel=&p,.ctrl_count=1,.ctrl={{&c}},.is_spurious_interrupt=t[i].spurious};
  irq_on=clk=resets=early=dead=0;valid=t[i].valid;
  if(over)dsi_display_handle_fifo_overflow(&d.fifo_overflow_work);
  else dsi_display_handle_fifo_underflow(&d.fifo_underflow_work);
  int ok=irq_on==t[i].want&&!early&&!clk&&!d.display_lock&&!c.irq_info.irq_lock;
  printf("%s %s %s irq_on=%d resets=%d\n",ok?"PASS":"FAIL",over?"overflow":"underflow",t[i].name,irq_on,resets);bad+=!ok;
 }
 return bad!=0;
}
""")
