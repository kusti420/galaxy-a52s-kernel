"""Compile the three real STM readers and command outputs against scripted I/O."""
from pathlib import Path
import re
import subprocess
import tempfile

base = Path(__file__).resolve().parent / 'src/stm'
source = (base / 'stm_cmd.c').read_text()
header = (base / 'stm_dev.h').read_text()
functions = ['stm_ts_print_frame', 'stm_ts_read_frame', 'stm_ts_read_nonsync_frame',
             'run_rawcap_read', 'run_nonsync_rawcap_read', 'stm_ts_read_self_raw_frame',
             'get_rawcap', 'get_reference', 'get_delta', 'run_reference_read', 'run_delta_read']
if 'static int stm_ts_frame_header(' in source:
    functions[:0] = ['stm_ts_frame_type', 'stm_ts_frame_failed', 'stm_ts_frame_header']
code = r"""
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef short s16;
#define __packed __attribute__((packed))
#define SEC_CMD_STR_LEN 80
#define SEC_CMD_STATUS_RUNNING 3
#define SEC_CMD_STATUS_OK 1
#define SEC_CMD_STATUS_FAIL 2
#define SEC_INPUT_STATE_POWER_OFF 0
#define STM_TS_CMD_FRM_BUFF_R 1
#define STM_TS_COMP_DATA_HEADER_SIZE 16
#define STM_TS_EVENT_BUFF_SIZE 8
#define TYPE_RAW_DATA 48
#define TYPE_STRENGTH_DATA 51
#define TYPE_BASELINE_DATA 50
#define S16_MIN (-32768)
#define S16_MAX 32767
#define min_t(t,a,b) ((a)<(b)?(a):(b))
#define max_t(t,a,b) ((a)>(b)?(a):(b))
#define ARRAY_SIZE(x) (sizeof(x)/sizeof(*x))
#define input_err(...)
#define input_info(...)
#define input_raw_info_d(...)
#define sec_delay(...)
#define strlcat(...)
#define stm_ts_print_channel(...)
#define sec_cmd_set_default_result(...)
#define stm_ts_cmd_preparation(...) 0
#define stm_ts_check_index(...) 0
#define container_of(s,t,m) ((t *)(s))
#define kzalloc(n,g) calloc(1,n)
#define kfree free
static char output[80];
static int ng,items;
#define sec_cmd_set_cmd_result(s,b,n) snprintf(output,sizeof(output),"%s",b)
#define sec_cmd_set_cmd_result_all(s,b,n,t) do { items++; ng+=!strcmp(b,"NG"); } while(0)
struct sec_cmd_data {int cmd_state,cmd_all_factory_state;};
struct platform {int power_state;};
struct stm_ts_data {
 struct sec_cmd_data sec;
 struct platform *plat_data;
 int tx_count,rx_count,info_work_done,chip_id;
 int rawcap_max,rawcap_min,rawcap_max_tx,rawcap_min_tx,rawcap_max_rx,rawcap_min_rx;
 short *pFrame;
 int (*stm_ts_read)(struct stm_ts_data*,u8*,int,u8*,int);
 int (*stm_ts_write)(struct stm_ts_data*,u8*,int,u8*,int);
};
static int match,calls,payload,requested;
static int request(struct stm_ts_data*t,u8*r,int n,u8*b,int l) {
 requested=r[2];return match==-2?-EIO:0;
}
static int read_data(struct stm_ts_data*t,u8*r,int n,u8*b,int l) {
 if(!r[1]&&!r[2]){
  calls++;
  if(match==-1)return -EIO;
  memset(b,0,l);
  b[0]=match==-4?0:0xa5;
  b[1]=(calls==match||match==-3||match==-4)?requested:0;
  b[7]=b[8]=4;
  return 2;
 }
 if(l==2){b[0]=64;b[1]=0;return 2;}
 payload++;
 if(match==-3)return -EIO;
 for(int i=0;i<l;i+=2){b[i]=i%4?40:20;b[i+1]=0;}
 return 2;
}
"""
i = header.index('struct stm_ts_syncframeheader {')
code += header[i:header.index('} __packed;', i)+11] + '\n'
for name in functions:
    i = source.index(name + '(')
    code += source[source.rindex('\n',0,i):source.index('\n}',i)+2] + '\n'
code += r"""
int main(void){
 short data[17]={0};
 struct platform platform={1};
 struct stm_ts_data ts={.tx_count=4,.rx_count=4,.info_work_done=1,.pFrame=data,
  .plat_data=&platform,.stm_ts_write=request,.stm_ts_read=read_data};
 ts.sec.cmd_all_factory_state=SEC_CMD_STATUS_RUNNING;
 int bad=0,total=0;
 for(int mode=0;mode<5;mode++)for(match=-4;match<=11;match++){
  calls=payload=ng=items=0;
  output[0]=0;
  ts.sec.cmd_state=0;
  ((u8 *)data)[32]=mode==3?50:mode==4?51:48;
  if(mode==0)run_rawcap_read(&ts.sec);
  if(mode==1)run_nonsync_rawcap_read(&ts.sec);
  if(mode==2)stm_ts_read_self_raw_frame(&ts,false);
  if(mode==3)run_reference_read(&ts.sec);
  if(mode==4)run_delta_read(&ts.sec);
  int ok=match>0, count=mode==2?2:mode<2?1:0;
  int fail=ts.sec.cmd_state!=(ok?1:2)||payload!=(ok||match==-3)||
    calls!=(ok?match:match==-2?0:match==-1||match==-3?1:11)||
    strcmp(output,ok?(mode==2?"20,40,20,40":"20,40"):"NG")||
    items!=count||ng!=(ok?0:count);
  if(fail)printf("mode=%d match=%d reads=%d payload=%d output=%s state=%d\n",
    mode,match,calls,payload,output,ts.sec.cmd_state);
  if(mode!=2){
   if(mode==3)get_reference(&ts.sec);
   else if(mode==4)get_delta(&ts.sec);
   else get_rawcap(&ts.sec);
   fail|=strcmp(output,ok?"20":"NG")!=0;
  }
  total++;bad+=!!fail;
 }
 printf("%d cases, %d failures\n",total,bad);
 return bad!=0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'frames'
    subprocess.run(['cc','-x','c','-','-o',exe],input=code,text=True,check=True)
    subprocess.run([exe],check=True)
calls = re.findall(r'^.*stm_ts_read_(?:nonsync_)?frame\(ts,.*',source,re.M)
assert len(calls)==13 and all(' < 0)' in line for line in calls), calls
print('13 direct frame call sites check the read result')
