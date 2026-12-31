"""Compile the staged DMA and HIF failure exits with checked TX locking."""
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).read_text()
start = src.index('static QDF_STATUS htc_issue_packets(')
helper = src.find('static void htc_restore_unsent_credits(')
restore = '' if helper < 0 else src[helper:src.index('\n}', helper)+2]


def failure(marker):
    i = src.index('HTC_PACKET_ENQUEUE_TO_HEAD(pPktQueue, pPacket);',
                  src.index(marker, start))
    return src[i:src.index('break;', i)+6]


code = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef struct { struct { struct { int CreditsUsed; } AsTx; } PktInfo; } HTC_PACKET;
typedef struct { int n; HTC_PACKET *p[4]; } HTC_PACKET_QUEUE;
typedef struct { int async_update, TxCredits; } HTC_ENDPOINT;
static int locked;
#define LOCK_HTC_TX(t) do { assert(!locked); locked=1; } while (0)
#define UNLOCK_HTC_TX(t) do { assert(locked); locked=0; } while (0)
#define HTC_PACKET_ENQUEUE_TO_HEAD(q,pkt) do { \
 memmove((q)->p+1,(q)->p,(q)->n*sizeof(pkt)); \
 (q)->p[0]=(pkt); (q)->n++; } while(0)
#define HTC_PACKET_QUEUE_ITERATE_ALLOW_REMOVE(q,pkt) \
 for(int i=0;i<(q)->n && (assert(locked), ((pkt)=(q)->p[i]));i++)
#define HTC_PACKET_QUEUE_ITERATE_END
#define QDF_STATUS_E_FAILURE 1
#define htc_answer_came(ep,n) assert(locked)   /* cmn-0181 */
""" + restore + r"""
int main(void) {
 int fails=0,total=0;
 for(int async=0;async<2;async++)
 for(int dma=0;dma<2;dma++)
 for(int size=1;size<=4;size++)
 for(int sent=0;sent<size;sent++) {
   HTC_PACKET p[4]={0}, *pPacket=&p[sent];
   HTC_PACKET_QUEUE q={0}, *pPktQueue=&q;
   HTC_ENDPOINT ep={async,7}, *pEndpoint=&ep;
   int expected=7,status=!dma;
   for(int i=0;i<size;i++) {
     p[i].PktInfo.AsTx.CreditsUsed=i+1;
     if(i>sent) q.p[q.n++]=&p[i];
     if(i>=sent) expected+=i+1;
   }
   /* HIF already holds TX for lookup removal. Async callers retain it. */
   locked=async || !dma;
   do {
     if(dma) {
""" + failure('nbuf Map Fail Endpnt') + r"""
     } else {
""" + failure('/* put it back into the callers queue */') + r"""
     }
   } while(0);
   assert(status && q.n==size-sent && locked==async);
   for(int i=0;i<q.n;i++) assert(q.p[i]==&p[sent+i]);
   total++;
   fails+=ep.TxCredits!=expected;
 }
 printf("%d/%d credit returns failed\n",fails,total);
 return !!fails;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'credit'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-o',exe,'-'],
                   input=code,text=True,check=True)
    sys.exit(subprocess.run([exe]).returncode)
