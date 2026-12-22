from pathlib import Path
import tempfile,subprocess,sys
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]).read_text()
def extract(marker):
 i=src.index(marker)
 return src[i:src.index('\n}',i)+2]
c=r'''
#include <stdio.h>
#include <errno.h>
#include <assert.h>
enum { NETDEV_TX_OK, NETDEV_TX_BUSY, IPA_CLIENT_APPS_WAN_PROD };
struct state { int outstanding_pkts,pm_hdl,q6_pm_hdl,q6_teth_pm_hdl,len;
 struct {int tx_dropped,tx_packets,tx_bytes;} stats; } s;
#define wwan_ptr (&s)
#define dev (&s)
#define skb (&s)
#define rmnet_ipa3_ctx (&s)
#define atomic_read(x) (*(x))
#define atomic_inc(x) ++(*(x))
#define atomic_dec(x) --(*(x))
#define IPAWANERR(...)
#define IPAWANERR_RL(...)
#define spin_unlock_irqrestore(x,y) assert(locked--)
#define netif_stop_queue(d) stopped++
#define dev_kfree_skb_any(x) freed++
#define ipa_tx_dp(...) dp
#define ipa3_tx_dp(...) dp
static int locked,stopped,freed,dp,act,active,reg;
static int ipa_pm_activate(int h) {
 assert(reg&h);
 if(h==1 && act && act!=-EINPROGRESS) return act;
 active|=h;return h==1?act:0;
}
static void ipa_pm_deferred_deactivate(int h) {assert(reg&h); active&=~h;}
static void ipa_pm_deactivate_sync(int h) {assert(!locked);ipa_pm_deferred_deactivate(h);}
static void ipa_pm_deregister(int h) {assert(!(active&h)); reg&=~h;}
#define cancel_work_sync(w) assert(!(reg&1) && !locked)
static int tx(void) { int ret;
''' +extract('/* activate the modem pm for clock scaling */')+'\n'+extract('static void ipa3_wwan_deregister_netdev_pm_client(void)')+r'''
int main(void) {
 int fails=0,total=0;
 int mode[]={0,-EPIPE,-EFAULT,-EINPROGRESS,-EINVAL};
 for(int t=0;t<=4;t+=4) for(int n=0;n<=1;n++) for(int m=0;m<5;m++) {
  s=(struct state){.pm_hdl=1,.q6_pm_hdl=2,.q6_teth_pm_hdl=4,.outstanding_pkts=n,.len=42};
  locked=1;stopped=freed=0;active=t|(n?3:0);reg=7;
  dp=m<3?mode[m]:0; act=m>=3?mode[m]:0;
  int ret=tx(),drop=m==1||m==4;
  assert(!locked && stopped==(m==3) && freed==drop && s.stats.tx_dropped==drop);
  assert(ret==(m==2||m==3) && s.outstanding_pkts==n+(!m));
  assert(s.stats.tx_packets==(!m) && s.stats.tx_bytes==42*(!m));
  int expected=t|((n||!m||m==3)?3:0);
  total++;
  if(active!=expected) {fails++;printf("TX mode=%d prior=%d tether=%d held=%d expected=%d\n",mode[m],n,t,active,expected);}
  ipa3_wwan_deregister_netdev_pm_client();
  total++;
  if(active!=t||reg!=6){fails++;printf("teardown mode=%d prior=%d tether=%d held=%d expected=%d\n",mode[m],n,t,active,t);}
 }
 printf("%d/%d failed\n",fails,total);
 return !!fails;
}
'''
with tempfile.TemporaryDirectory(dir=D) as tmp:
 exe=tmp+'/test'
 subprocess.run(['cc','-Wall','-Werror','-x','c','-o',exe,'-'],input=c,text=True,check=True)
 sys.exit(subprocess.run([exe]).returncode)
