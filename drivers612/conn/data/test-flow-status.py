"""Exercise both live DFC dispatch branches with successful and failed operations."""
from pathlib import Path
import tempfile
import subprocess

s = Path('src/datarmnet/core/qmi_rmnet.c').read_text()
cases = s[s.index('case NLMSG_FLOW_ACTIVATE:'):s.index('case NLMSG_CLIENT_SETUP:')]
source = r"""
#include <errno.h>
#include <stdio.h>
enum {NLMSG_FLOW_ACTIVATE,NLMSG_FLOW_DEACTIVATE};
#define DFC_SUPPORTED_MODE(m) enabled
#define qmi_rmnet_has_dfc_client(qmi) live
#define qmi_rmnet_add_flow(...) (calls++, result)
#define qmi_rmnet_del_flow(...) (calls++, result)
static int calls;
static int dispatch(int op,int qmi,int enabled,int live,int result){
 int rc=0;
 switch(op){
""" + cases + r"""
 }
 return rc;
}
int main(void){
 int fail=0, results[]={0,-EINVAL,-ENOMEM,-EBUSY};
 for(int op=0;op<2;op++)for(int i=0;i<(op?2:4);i++){
  calls=0;
  if(dispatch(op,1,1,1,results[i])!=results[i] || calls!=1)fail++;
 }
 for(int op=0;op<2;op++){
  calls=0;
  if(dispatch(op,0,1,1,-EINVAL)||dispatch(op,1,0,1,-EINVAL)||calls)fail++;
 }
 printf("Lost DFC flow results %d\n",fail);
 return !!fail;
}
"""
with tempfile.TemporaryDirectory() as d:
    exe = Path(d)/'status'
    subprocess.run(['cc','-x','c','-','-o',exe],input=source,text=True,check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
