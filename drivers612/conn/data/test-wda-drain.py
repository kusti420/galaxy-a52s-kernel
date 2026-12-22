"""Inject in-flight powersave and service requests at both WDA teardown sites."""
from pathlib import Path
import subprocess
import tempfile
import re

core = Path(__file__).parent / 'src/datarmnet/core'
qmi = (core/'qmi_rmnet.c').read_text()
wda = (core/'wda_qmi.c').read_text()
start = wda.index('void wda_qmi_client_release(')
release = wda[start:wda.index('\n}',start)+2]
sites = re.findall(r'(?:^[ \t]*(?:wda_qmi_client_release\(\w+\)|qmi_rmnet_work_exit\(port\));\n){2}',qmi,re.M)
assert len(sites)==2
code = r"""
#include <stdio.h>
#include <assert.h>
struct wda_qmi_data {int restart_state, handle, svc_arrive;} client;
static int ps, config, bad, released;
#define WRITE_ONCE(x,v) ((x)=(v))
static void qmi_rmnet_work_exit(void *port) { ps=0; }
static void cancel_work_sync(int *w) {
 assert(w==&client.svc_arrive && client.restart_state);
 config=0;
}
static void qmi_handle_release(int *h) {
 assert(h==&client.handle && !released++);
 if(ps || config) bad++;
}
""" + release + """
int main(void) {
 void *port=0, *data=&client, *wda_data=data;
 for(int mask=0;mask<4;mask++) for(int site=0;site<2;site++) {
  ps=mask&1; config=mask&2; released=client.restart_state=0;
  if(site) {
""" + sites[0] + '} else {\n' + sites[1] + r"""
  }
  assert(released==1);
 }
 printf("WDA release with active transaction owners %d/8\n",bad);
 return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    exe = Path(d)/'drain'
    subprocess.run(['cc','-x','c','-','-o',exe],input=code,text=True,check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
