"""Replay the STM I2C transaction, including AOD coordinates and retry."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/stm'

def function(file, signature):
    src = (root/file).read_text()
    i = src.index(signature)
    return src[i:src.index('\n}',i)+2]

code = r'''
#include <stdio.h>
#include <errno.h>
#include <string.h>
typedef unsigned char u8;
static int lock, writes, notifications, first, second, errors;
#define mutex_lock(x) do { if (lock++) errors++; } while(0)
#define mutex_unlock(x) do { if (--lock) errors++; } while(0)
#define input_err(...)
#define STM_TS_CMD_SPONGE_READ_WRITE_CMD 1
#define STM_TS_CMD_SPONGE_NOTIFY_CMD 2
struct platform {struct {int rect_data[4];} aod_data;};
struct stm_ts_data {
 struct platform *plat_data;
 int (*stm_ts_write)(struct stm_ts_data*,u8*,int,u8*,int);
 int (*stm_ts_write_sponge)(struct stm_ts_data*,u8*,int);
};
static int send(struct stm_ts_data *ts,u8 *addr,int len,u8 *bytes,int n){
 const u8 expected[]={0x23,1,0x56,4,0x89,7,0xbc,10};
 if(lock!=1 || len!=3 || addr[1]!=0 || addr[2]!=2) errors++;
 if(*addr==2){
    notifications++;
    if(n || bytes || writes!=1) errors++;
    return second;
 }
 if(*addr!=1 || n!=8 || !bytes || memcmp(bytes,expected,8)) errors++;
 writes++;
 return first;
}
''' + function('stm_i2c.c','int stm_ts_write_to_sponge(')+'\n'+function('stm_fn.c','int stm_ts_set_aod_rect(')+r'''
int main(void){
 struct platform p={.aod_data.rect_data={0x123,0x456,0x789,0xabc}};
 struct stm_ts_data t={&p,send,stm_ts_write_to_sponge};
 int rc[]={0,-ENOMEM,-EIO,-ETIMEDOUT};
 for(int i=0;i<16;i++) for(int retry=0;retry<2;retry++){
    first=retry?0:rc[i%4];
    second=retry?0:rc[i/4];
    notifications=writes=0;
    int r=stm_ts_set_aod_rect(&t);
    if(writes!=1 || notifications!=!first || lock || r!=(first?first:second)) errors++;
 }
 printf("STM sponge 32 cases, %d errors\n",errors);
 return errors!=0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'sponge'
    subprocess.run(['cc','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
