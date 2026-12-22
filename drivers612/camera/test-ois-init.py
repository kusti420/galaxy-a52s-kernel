"""Replay STM32 INIT and its actual unwind with faulted allocation and queue."""
from pathlib import Path
import tempfile,subprocess
root=Path(__file__).parent/'work/drivers/cam_sensor_module/cam_ois'
s=(root/'cam_ois_core.c').read_text()
init=s.split('case CAM_OIS_PACKET_OPCODE_INIT:',1)[1]
early=init.split('offset =',1)[0]
start=init.index('if (o_ctrl->cam_ois_state != CAM_OIS_CONFIG)')
body=init[start:init.index('#else',start)]
end=init[init.index('#if !defined(CONFIG_SAMSUNG_OIS_MCU_STM32)\npwr_dwn:') if 'init_failed:' in init else init.index('pwr_dwn:'):init.index('void cam_ois_shutdown')]
code=r'''
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#define CONFIG_SAMSUNG_OIS_MCU_STM32 1
#define CAM_ERR(...)
#define CAM_OIS_THREAD_MSG_START 8
#define CAM_OIS_CONFIG 2
#define CAM_OIS_ACQUIRE 1
struct settings { int is_settings_valid; };
struct ctrl { int cam_ois_state,ois_mode,is_config,on,worker;
 struct settings i2c_init_data,i2c_calib_data; };
struct cam_ois_thread_msg_t {int msg_type;};
static int fault,live,queued,puts_n,up;
#define kmalloc(n,f) (fault==1?NULL:(live++,malloc(n)))
#define kzalloc(n,f) kmalloc(n,f)
#define kfree(p) do{if(p)live--;free(p);}while(0)
#define cam_mem_put_cpu_buf(x) puts_n++
#define delete_request(p) ((p)->is_settings_valid=0)
#define cam_ois_thread_destroy(o) ((o)->worker=0)
int cam_ois_power_up(struct ctrl *c){up++;c->on=1;return 0;}
void cam_ois_power_down(struct ctrl *c){c->on=c->is_config=0;}
int cam_ois_thread_create(struct ctrl *c){
 if(fault==2)return -EIO;
 if(c->worker)return -EBUSY;
 c->worker=1;return 0;
}
int cam_ois_thread_add_msg(struct ctrl *c,struct cam_ois_thread_msg_t *p){
 if(fault==3)return -EINVAL;
 if(!c->worker||p->msg_type!=8)abort();
 queued++;kfree(p);return 0;
}
int run(struct ctrl *o_ctrl){
 int rc=0;
 struct cam_ois_thread_msg_t *msg=NULL;
''' + early + '''
 o_ctrl->i2c_init_data.is_settings_valid=o_ctrl->i2c_calib_data.is_settings_valid=1;
''' + body + '''
#endif
 return rc;
''' + end + r'''
int main(void){
 int bad=0,expected[]={0,-ENOMEM,-EIO,-EINVAL};
 for(int i=0;i<4;i++){
  struct ctrl c={.cam_ois_state=1};
  up=live=queued=puts_n=0;fault=i;
  int rc=run(&c);
  if(rc!=expected[i]||live||(i&&(c.on||c.worker||c.is_config||c.cam_ois_state!=1||
     c.i2c_init_data.is_settings_valid||c.i2c_calib_data.is_settings_valid||puts_n!=1)))bad++;
  fault=0;
  if(run(&c)||run(&c)||queued!=1||!c.on||!c.worker||!c.is_config||c.cam_ois_state!=2||up!=1+!!i||live)bad++;
  printf("fault=%d rc=%d queued=%d outstanding=%d cumulative failures=%d\n",i,rc,queued,live,bad);
 }
 return !!bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'ois'
    subprocess.run(['cc','-Werror','-x','c','-o',exe,'-'],input=code,text=True,check=True)
    subprocess.run([exe],check=True)
