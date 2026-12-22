from pathlib import Path
import tempfile,subprocess,sys
D=Path(__file__).resolve().parent
fails=0
for short in ['ctl','ll']:
 name=f'rmnet_{short}_ipa.c'
 src=(Path(sys.argv[1])/name).read_text()
 i=src.index('spin_unlock_irqrestore',src.index('return -EPERM;' if short=='ll' else 'return ret;',src.index('fatal: ipa pm activate failed')))
 if 'submitters++' in src[:i]: i=src.rindex('rmnet_',0,i)
 if short=='ctl': src=src[:src.index('memset(&meta',i)] + src[src.index('len = skb->len;',i):]

 c=r'''
#include <stdio.h>
#include <errno.h>
#include <assert.h>
struct state { int submitters,len,rmnet_ll_pm_hdl,rmnet_ctl_pm_hdl;
 struct {int tx_pkt_dropped,tx_byte_dropped,tx_pkt_sent,tx_byte_sent,outstanding_pkts;} stats; } s;
#define skb (&s)
#define rmnet_ctl_ipa3_ctx (&s)
#define rmnet_ll_ipa3_ctx (&s)
#define IPAERR(...)
#define atomic_read(x) (*(x))
#define atomic_inc(x) ++(*(x))
#define spin_lock_irqsave(x,y) assert(!locked++)
#define spin_unlock_irqrestore(x,y) assert(locked--)
#define kfree_skb(x) freed++
#define ipa_tx_dp(...) send_packet()
#define skb_queue_head(...) queued++
#define queue_delayed_work(...)
#define skb_queue_len(...) queued
#define RMNET_LL_QUEUE_MAX 16
static int locked,freed,dp,active,queued;
static void ipa_pm_deferred_deactivate(int h) {assert(h==1&&locked); active=0;}
static int tx(void);
static int inject,released;
static int send_packet(void) {
 assert(!locked);
 if(inject) {
  inject=0;locked=1;dp=-EPIPE;
  assert(tx()==(-EPIPE));
  assert(!locked);
  released+=!active;
  dp=0;
 }
 return dp;
}
static int tx(void) { int ret,len=s.len,free_desc __attribute__((unused))=0;
''' + src[i:src.index('\n}',i)+2]+r'''
int main(void) {
 int fails=0,total=0;
 int mode[]={0,-EPIPE,-EFAULT};
 for(int n=0;n<=1;n++) for(int m=0;m<3;m++) {
  s=(struct state){.rmnet_ll_pm_hdl=1,.rmnet_ctl_pm_hdl=1,.stats.outstanding_pkts=n,.len=42};
  locked=1;queued=freed=0;active=1;dp=mode[m];
  int ret=tx(),drop=m==1;
  assert(!locked && freed==drop && s.stats.tx_pkt_dropped==drop && s.stats.tx_byte_dropped==42*drop);
  assert(queued==(m==2) && s.stats.outstanding_pkts==n+(!m));
  assert(ret==(drop?-EPIPE:(LL?15-n:0)));
  assert(s.stats.tx_pkt_sent==(!m) && s.stats.tx_byte_sent==42*(!m));
  int expected=n||!m;
  total++;
  if(active!=expected) {fails++;printf("TX mode=%d prior=%d held=%d expected=%d\n",mode[m],n,active,expected);}
 }
 s=(struct state){.rmnet_ll_pm_hdl=1,.rmnet_ctl_pm_hdl=1,.len=42};
 locked=active=inject=1;dp=queued=freed=0;
 tx();
 assert(!locked && !s.submitters && s.stats.outstanding_pkts==1 && freed==1);
 total++;
 if(released){fails++;puts("released during newer submission");}
 printf("%d/%d failed\n",fails,total);
 return !!fails;
}
'''
 print(name,flush=True)
 with tempfile.TemporaryDirectory(dir=D) as tmp:
  exe=tmp+'/test'
  subprocess.run(['cc','-DLL='+str(int(short=='ll')),'-Wall','-Werror','-x','c','-o',exe,'-'],input=c,text=True,check=True)
  fails+=subprocess.run([exe]).returncode!=0
sys.exit(bool(fails))
