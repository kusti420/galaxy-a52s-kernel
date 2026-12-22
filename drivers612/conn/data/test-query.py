"""Host replay of the actual DFC request, command and reply handlers."""
import argparse,subprocess,tempfile,re
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('tree',type=Path)
p.add_argument('--red',action='store_true')
a=p.parse_args()
core=a.tree/'drivers612/conn/data/src/datarmnet/core'
s=(core/'dfc_qmap.c').read_text()
def extract(name):
 found,=re.finditer(r'^(?:static )?(?:void|int) '+name+r'\([^;{}]+\)\s*\{',s,re.M)
 return s[found.start():s.index('\n}',found.end())+2]+'\n'
code=r'''
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>
#include <assert.h>
#include <string.h>
#include <arpa/inet.h>
typedef unsigned char u8;
typedef unsigned int u32;
struct qmap_cmd_hdr {u32 tx_id;u8 mux_id,cmd_type,cmd_name,cd_bit;int pkt_len;};
struct qmap_dfc_query {struct qmap_cmd_hdr hdr;int cmd_ver,bearer_id;};
struct qmap_dfc_query_resp {struct qmap_cmd_hdr hdr;int bearer_id,invalid,rx_bytes_valid,rx_bytes,tcp_bidir,grant;};
struct sk_buff {unsigned len;void *data;int protocol;} packet;
struct dfc_qmi_data {int restart_state,rmnet_port;} dfc_client,*qmap_dfc_data=&dfc_client;
struct {int flow_status_valid,flow_status_len,ancillary_info_valid,ancillary_info_len;
 struct {int mux_id,bearer_id,num_bytes,seq_num,rx_bytes_valid,rx_bytes;}flow_status[1];
 struct {int mux_id,bearer_id,reserved;}ancillary_info[1];}qmap_flow_ind;
enum {ETH_P_MAP=1,QMAP_HDR_LEN,QMAP_DFC_QUERY,QMAP_DFC_CONFIG,QMAP_DFC_IND,QMAP_DFC_END_MARKER,
 QMAP_CMD_REQUEST,QMAP_CMD_ACK,QMAP_CMD_UNSUPPORTED,QMAP_DFC_VER,RMNET_CH_CTL,DFC_MASK_TCP_BIDIR,QMAP_CMD_DONE};
bool dfc_config_acked=true;
int fail,events,grants;
struct qmap_dfc_query query;
#define alloc_skb(...) (fail==1?NULL:&packet)
#define skb_put(...) (&query)
#define skb_headlen(s) (s)->len
#define rmnet_qmap_next_txid() 0x87654321u
int send_query(void){
 assert(ntohl(query.hdr.tx_id)==0x87654321u);
 memset(&query,0,sizeof(query));
 return fail==2?-ECOMM:0;
}
#define rmnet_qmap_send(...) send_query()
#define dfc_qmap_send_config(...) assert(0)
#define dfc_qmap_handle_ind(...) QMAP_CMD_DONE
#define qmi_rmnet_set_dl_msg_active(...)
#define dfc_qmap_handle_end_marker_req(...) QMAP_CMD_DONE
#define dfc_do_burst_flow_control(...) grants++
#define unlikely(x) (x)
#define READ_ONCE(x) (x)
#define rcu_dereference(x) (x)
#define trace_dfc_query_enabled() true
void trace_dfc_query(u32 id,u8 mux,int bearer,int rc,bool response){
 assert(id==(fail==1?0:0x87654321u)&&mux==9&&bearer==(fail==4?-1:7));
 int want[]={0,-ENOMEM,-ECOMM,0,-EMSGSIZE,-ENODATA,-EPROTO,-ESHUTDOWN,-ESHUTDOWN};
 assert(rc==want[fail]&&response==(fail>=3));events++;
}
'''
if 'dfc_trace_query_reply(' in s:code+=extract('dfc_trace_query_reply')
for name in ['dfc_qmap_send_query','dfc_qmap_handle_query_resp','dfc_qmap_cmd_handler']:code+=extract(name)
code+=r'''
int main(void){
 for(fail=0;fail<9;fail++){
  events=grants=0;
  if(fail<3)dfc_qmap_send_query(9,7);
  else{
   struct qmap_dfc_query_resp reply={.hdr={.tx_id=htonl(0x87654321u),.mux_id=9,.cmd_type=fail==6?QMAP_CMD_REQUEST:QMAP_CMD_ACK,.cmd_name=QMAP_DFC_QUERY},.bearer_id=7,.invalid=fail==5};
   packet.data=&reply;packet.len=fail==4?sizeof(reply.hdr):sizeof(reply);
   dfc_client.restart_state=fail==7;if(fail==8)qmap_dfc_data=NULL;
   assert(dfc_qmap_cmd_handler(&packet)==QMAP_CMD_DONE);
  }
  assert(grants==(fail==3));
  if(!events)printf("MISSING %d\n",fail);
  else assert(events==1);
 }
 puts("CONTROLS_OK");
}
'''
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'query'
 subprocess.run(['cc','-std=c11','-Wall','-Werror','-x','c','-','-o',exe],input=code,text=True,check=True)
 lines=subprocess.check_output([exe],text=True).splitlines()
 print(*lines,sep='\n')
 expected=[f'MISSING {i}' for i in range(9)] if a.red else []
 if lines!=expected+['CONTROLS_OK']:raise SystemExit('unexpected trace output')
