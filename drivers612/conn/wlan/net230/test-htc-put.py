"""Replay both staged selectors and the HTC issue failure vote unwind."""
import ast
from pathlib import Path
import subprocess
import sys
import tempfile

fixture = Path(__file__).resolve().parents[4]/'patches/oneui-612/lts/test-wlan-htc.py'
stub = next(node.value.value for node in ast.parse(fixture.read_text()).body
            if isinstance(node, ast.Assign) and node.targets[0].id == 'stub')
stub = stub.replace('extract(e, q, 1)', 'do { if ((e)->service_id == 1) extract(e, q, 1); } while (0)')
stub = stub.replace('CreditsUsed, SendFlags;', 'CreditsUsed, SendFlags, Flags, Tag;')
src = Path(sys.argv[1]).read_text()
start = src.index('static void get_htc_send_packets_credit_based(')
selectors = src[start:src.index('\n}',src.index('static void get_htc_send_packets(',start))+2]
err = src.index('status = htc_issue_packets(target, pEndpoint, &sendQueue);')
declarations = src[src.index('if (status) {',err)+len('if (status) {'):src.index('result = HTC_SEND_QUEUE_DROP;',err)]
unwind = src[src.index('rtpm_dbgid =',err):src.index('if (!pEndpoint->async_update)',err)]
code = stub + r"""
#undef hif_pm_runtime_get
#undef hif_pm_runtime_put
#define hif_pm_runtime_get(...) (++refs,0)
#define hif_pm_runtime_put(...) (--refs)
#define HTC_TX_PACKET_TAG_AUTO_PM 1
#define HTC_TX_PACKET_FLAG_FIXUP_NETBUF 1
#define qdf_nbuf_get_num_frags(...) 1
#define HTC_PACKET_QUEUE_ITERATE_ALLOW_REMOVE(q,pkt) \
 for (int k=0;k<(q)->n && ((pkt)=(q)->p[k]);k++)
#define HTC_PACKET_QUEUE_ITERATE_END
#define HIF_PM_HTC_STATS_PUT_HTT_ERROR 1
#define hif_pm_runtime_update_stats(dev,id,reason) (stats += (reason)==1)
#define HIF_PM_HTC_STATS_GET_HTT_FETCH_PKTS 2
#define HIF_PM_HTC_STATS_PUT_HTT_FETCH_PKTS 3
static int refs,stats;
""" + selectors + r"""
int main(void) {
 int fails=0,total=0;
 for(int svc=1; svc<=2; svc++)
 for(int credit=0; credit<2; credit++)
 for(int tag=0; tag<3; tag++)
 for(int size=1; size<=4; size++)
 for(int sent=0; sent<size; sent++) {
   HTC_PACKET p[4]={0};
   HTC_PACKET_QUEUE sendQueue={0};
   int owns = tag!=1 || svc!=1;
   HTC_ENDPOINT e={.service_id=svc,.Id=1,.TxCreditSize=100,.TxCredits=size};
   HTC_ENDPOINT *pEndpoint=&e;
   HTC_TARGET t={0},*target=&t;
   refs=1; /* independent PM owner */
   stats=0;
   for(int i=0;i<size;i++) {
     p[i].tag=p[i].PktInfo.AsTx.Tag=tag;
     HTC_PACKET_ENQUEUE(&e.TxQueue,&p[i]);
   }
   if(credit) get_htc_send_packets_credit_based(target,&e,&sendQueue);
   else get_htc_send_packets(target,&e,&sendQueue,size);
   if(sendQueue.n!=size || refs!=1+owns*size) return 2;
   for(int i=0;i<sent;i++) htc_packet_dequeue(&sendQueue);
   {""" + declarations + unwind + r"""
   }
   total++;
   if(refs!=1+owns*sent || stats!=owns*(size-sent) ||
      sendQueue.n!=size-sent || sendQueue.p[0]!=&p[sent]) fails++;
 }
 printf("%d/%d issue error paths failed\n",fails,total);
 return !!fails;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'htc'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-o',exe,'-'],
                   input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
