"""Inject late OIS startup and audit message ownership on failed enqueue."""
from pathlib import Path
import tempfile,subprocess,re
root=Path(__file__).parent/'work/drivers/cam_sensor_module/cam_ois'
s=(root/'cam_ois_thread.c').read_text()
a=s.index('int cam_ois_thread_create(')
create=s[a:s.index('\n}',a)+2]
code=r'''
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>
#define CAM_INFO(...)
#define CAM_ERR(...)
#define INIT_LIST_HEAD(...)
#define spin_lock_init(...)
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,x) ((v)=(x))
#define IS_ERR(v) ((v)==(void*)-1)
#define PTR_ERR(v) (-ENOMEM)
struct cam_ois_ctrl_t {bool is_thread_started;void *ois_thread;};
static int delay,tries,joined;
#define kthread_run(a,c,n) (delay<0?(void*)-1:(void*)1)
#define usleep_range(a,b) do {if(++tries==delay)o_ctrl->is_thread_started=true;}while(0)
#define kthread_stop(t) do {joined++;o_ctrl->is_thread_started=true;}while(0)
''' +create+r'''
int main(void){
 int bad=0;
 for(delay=-1;delay<=34;delay++){
  struct cam_ois_ctrl_t c={0};
  tries=joined=0;
  int rc=cam_ois_thread_create(&c);
  if(delay==-1)bad+=rc>=0||c.ois_thread!=NULL;
  else if(delay==0||delay>32)bad+=rc!=-ETIMEDOUT||joined!=1||c.is_thread_started||c.ois_thread!=NULL;
  else bad+=rc||joined||!c.is_thread_started||cam_ois_thread_create(&c)!=-EBUSY;
 }
 printf("36 startup cases, %d failures\n",bad);
 return !!bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'worker'
    subprocess.run(['cc','-Werror','-x','c','-o',exe,'-'],input=code,text=True,check=True)
    failed=subprocess.run([exe]).returncode
sites=[]
for p in root.glob('*.c'):
    for part in p.read_text().split('rc = cam_ois_thread_add_msg(o_ctrl, msg);')[1:]:
        block=part.split('}',1)[0]
        sites.append('kfree(msg);' in block or ('goto init_failed;' in block and 'init_failed:' in p.read_text() and 'kfree(msg);' in p.read_text().split('init_failed:')[1]))
print('enqueue rejection cleanup',sites)
assert len(sites)==4 and all(sites) and not failed
assert re.search(r'if \(kthread_should_stop\(\) \|\|',s)
