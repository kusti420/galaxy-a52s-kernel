"""Run the hardware stats function with simulated counters and endpoint failures."""
from pathlib import Path
import re, subprocess, sys, tempfile
src=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'src/dataipa/drivers/platform/msm/ipa/ipa_v3/rmnet_ipa.c'
s=src.read_text()
header=src.with_name('ipa_i.h').read_text()
hw=src.with_name('ipa_hw_stats.c').read_text()
mapping=src.with_name('ipa_utils.c').read_text()
for client,ep in [('PROD',3),('CONS',18)]:
 assert '[IPA_4_11][IPA_CLIENT_WLAN2_'+client+']' not in mapping
 entry=mapping.split('[IPA_4_11][IPA_CLIENT_WLAN1_'+client+']')[1].split('},')[0]
 assert '{ '+str(ep)+',' in entry

start=s.index('static inline enum ipa_client_type rmnet_ipa3_get_wigig_cons')
end=s.index('static int rmnet_ipa3_query_tethering_stats_fnr',start)
body=s[start:end]
masks=hw[hw.index('/* enable prod mask */'):hw.index('ret = ipa_init_teth_stats(')]
clients=sorted(set(re.findall(r'IPA_CLIENT_\w+',body+masks)))
entries=dict(re.findall(r'\[IPA_4_11\]\[(IPA_CLIENT_\w+)\]\s*=\s*\{\s*true,[^{}]*\{ (\d+),',mapping))
code=r'''
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <assert.h>
#define IPAWANERR(...)
#define IPAWANDBG(...)
#define IPAERR(...)
#define IPA_EP_NOT_ALLOCATED -1
enum { IPA_HW_v4_5=45, IPA_HW_v4_11=49, IPA_HW_v5_0=50, IPA_HW_v5_2=52, IPA_HW_v5_5=55 };
enum { IPA_PLAT_TYPE_APQ, IPA_PLAT_TYPE_MSM };
struct ctx { int ipa_hw_type, platform_type, ipa_config_is_apq, ipa_wdi3_over_gsi; };
static struct ctx ctx, *ipa3_ctx=&ctx, *rmnet_ipa3_ctx=&ctx;
struct wan_ioctl_query_tether_stats {
 int ipv4_rx_packets, ipv6_rx_packets, ipv4_rx_bytes, ipv6_rx_bytes;
 int ipv4_tx_packets, ipv6_tx_packets, ipv4_tx_bytes, ipv6_tx_bytes;
};
struct ipa_quota_stats_all {
 struct { int num_ipv4_pkts,num_ipv6_pkts,num_ipv4_bytes,num_ipv6_bytes; } client[32];
};
static struct ipa_quota_stats_all counters;
static int yupik, failed_client, live, mapping, fail, queries, error, bad, reset_expected;
static void *alloc_stats(void) {
 if (error==-1) return NULL;
 assert(!live); live=1; memset(&counters,0,sizeof(counters)); return &counters;
}
#define kzalloc(size, flags) alloc_stats()
static void kfree(void *p) { if(p){ assert(p==&counters && live); live=0; } }
static inline void cleanup(struct ipa_quota_stats_all **p) { kfree(*p); }
#define __free(name) __attribute__((cleanup(cleanup)))
static int ipa_get_teth_stats(void) { return error==-2 ? -EIO : 0; }
enum ipa_client_type {CLIENTS};
static int lookup(int client);
static int selected_prod, selected_cons;
static struct table { unsigned prod_mask[1],dst_ep_mask[32][1]; } programmed;

static int ipa_query_teth_stats(int client, struct ipa_quota_stats_all *c, bool reset) {
 assert(live && reset==reset_expected);
 if(client==IPA_CLIENT_WLAN1_PROD || client==IPA_CLIENT_WLAN2_PROD)
  selected_prod=client;
 if(yupik) {
  // Exercise physical pipe numbers. Only enabled producer/consumer pairs count.
  const int expected[]={IPA_CLIENT_Q6_WAN_PROD, IPA_CLIENT_Q6_DL_NLO_DATA_PROD,
                        IPA_CLIENT_USB_PROD, IPA_CLIENT_WLAN1_PROD};
  const int source[]={5,8,0,3}, dest[]={18,19,14,12};
  int ep=lookup(client);
  if(ep<0) return -EINVAL;
  assert(queries<4 && client==expected[queries] && ep==source[queries]);
  int q=queries++;
  memset(c,0,sizeof(*c));
  if(programmed.prod_mask[0] & (1U<<ep))
   for(int j=0;j<2;j++) {
    int d=dest[(q<2 ? 0 : 2)+j];
    if(!(programmed.dst_ep_mask[ep][0] & (1U<<d))) continue;
    int n=(1<<(2*q+j))*(reset ? 1 : 7);
    c->client[d].num_ipv4_pkts=n; c->client[d].num_ipv6_pkts=2*n;
    c->client[d].num_ipv4_bytes=3*n; c->client[d].num_ipv6_bytes=4*n;
   }
  return 0;
 }
 if (++queries==error) return -EIO;
 for(int i=0;i<32;i++) {
  c->client[i].num_ipv4_pkts=1; c->client[i].num_ipv6_pkts=2;
  c->client[i].num_ipv4_bytes=3; c->client[i].num_ipv6_bytes=4;
 }
 return 0;
}
static int ipa_get_ep_mapping(int x) {
 assert(live);
 if(x==IPA_CLIENT_WLAN1_CONS || x==IPA_CLIENT_WLAN2_CONS) {
  if(selected_cons!=-1) assert(selected_cons==x);
  selected_cons=x;
 }
 if(yupik) return lookup(x);
 if (++mapping==fail) { failed_client=x; return bad; }
 return x;
}
static int ipa3_get_max_num_pipes(void) { return 32; }
'''
if 'ipa3_teth_use_wlan2()' in body:
 i=header.index('static inline bool ipa3_teth_use_wlan2(')
 code+=header[i:header.index('\n}',i)+2]+'\n'
 assert hw.count('ipa3_teth_use_wlan2()')==6 and body.count('ipa3_teth_use_wlan2()')==4
code=code.replace('{CLIENTS}', '{'+','.join(clients)+'}')
code+='\n'.join(re.findall(r'^#define MAX_WIGIG_CLIENTS.*',s,re.M))+'\n'+body
code+='''
#define IPA_HW_v5_1 51
#define IPAERR_BOOTUP(...)
#define ipa_get_ep_mapping(x) lookup(x)
static int lookup(int client) {
 switch(client) {
''' + ''.join('case '+c+': return '+entries[c]+';\n' for c in clients if c in entries) + '''
 default: return -1;
 }
}
static unsigned ipa_hw_stats_get_ep_bit_n_idx(int client,unsigned *idx) {
 int ep=lookup(client);
 *idx=0;
 return ep<0 ? 0 : 1U<<ep;
}
static int check_masks(void) {
 struct table t={0}, *teth_stats_init=&t;
 unsigned reg_idx=0, mask=0;
 int ep_index, ret;
''' + masks + '''
 programmed=t;
 unsigned producers=(1U<<0)|(1U<<3)|(1U<<5)|(1U<<8);
 unsigned dl=(1U<<18)|(1U<<19), ul=(1U<<12)|(1U<<14);
 return t.prod_mask[0]!=producers || t.dst_ep_mask[5][0]!=dl ||
        t.dst_ep_mask[8][0]!=dl || t.dst_ep_mask[0][0]!=ul ||
        t.dst_ep_mask[3][0]!=ul;
fail_free_stats_ctx:
 return ret;
}
#undef ipa_get_ep_mapping
'''
code+=r'''
int main(void) {
 int cases=0, leaks=0, normal=0;
 int versions[]={40,45,49,50,52,55};
 for(int v=0;v<6;v++) for(int apq=0;apq<2;apq++)
 for(int w=0;w<2;w++) for(int reset=0;reset<2;reset++) {
  ctx=(struct ctx){versions[v],!apq,apq,w};
  reset_expected=reset;
  int count=0;
  for(int test=0;test<=8+2*count;test++) {
   mapping=queries=0;
   selected_prod=selected_cons=-1;
   error=test<=6 ? test : test<=8 ? 6-test : 0;
   fail=test>8 ? (test-7)/2 : 0;
   bad=test%2 ? -1 : 32;
   struct wan_ioctl_query_tether_stats data={0};
   int rc=rmnet_ipa3_query_tethering_stats_hw(&data,reset);
   if(!test) {
    count=mapping;
    int n=rmnet_ipa3_get_max_wigig_clnt();
    int rx=(2+n)*(1+(!apq && versions[v]>=45)+(!apq && versions[v]>=50));
    int tx=3*(1+(!apq && versions[v]>=45));
    assert(!rc && data.ipv4_rx_packets==rx && data.ipv6_rx_packets==2*rx);
    assert(data.ipv4_rx_bytes==3*rx && data.ipv6_rx_bytes==4*rx);
    assert(data.ipv4_tx_packets==tx && data.ipv6_tx_packets==2*tx);
    assert(data.ipv4_tx_bytes==3*tx && data.ipv6_tx_bytes==4*tx);
    if(versions[v]!=IPA_HW_v4_11) {
     assert(selected_prod==(w ? IPA_CLIENT_WLAN2_PROD : IPA_CLIENT_WLAN1_PROD));
     assert(selected_cons==(w ? IPA_CLIENT_WLAN2_CONS : IPA_CLIENT_WLAN1_CONS));
    }
    normal++;
   }
   if(error==-1) assert(rc==-ENOMEM);
   if(error==-2 || (error>0 && queries==error)) assert(rc==-EIO);
   if(fail) {
    assert(mapping>=fail);
    assert(rc==(failed_client==IPA_CLIENT_WIGIG_PROD ? 0 : bad));
   }
   cases++; leaks+=live; live=0;
  }
 }
 printf("%d cases, %d normal, %d unreleased allocations\n",cases,normal,leaks);
 yupik=1; fail=error=0;
 int failures=0, mask_error=0, unreleased=0;
 for(int w=0;w<2;w++) {
  ctx=(struct ctx){IPA_HW_v4_11,IPA_PLAT_TYPE_MSM,0,w};
  assert(rmnet_ipa3_get_max_wigig_clnt()==0 && lookup(IPA_CLIENT_WIGIG_PROD)==-1);
  int mismatch=check_masks();
  if(!w) assert(!mismatch);
  mask_error+=mismatch;
  for(int i=0;i<60;i++) {
   bool reset=i%2;
   reset_expected=reset;
   queries=0;
   selected_prod=selected_cons=-1;
   struct wan_ioctl_query_tether_stats data={0};
   int rc=rmnet_ipa3_query_tethering_stats_hw(&data,reset);
   if(rc) {
    assert(w && rc==-1 && queries==1 && selected_cons==IPA_CLIENT_WLAN2_CONS);
    failures++;
   } else {
    assert(queries==4 && selected_cons==IPA_CLIENT_WLAN1_CONS);
    int rx=15*(reset ? 1 : 7), tx=240*(reset ? 1 : 7);
    assert(data.ipv4_rx_packets==rx && data.ipv6_rx_packets==2*rx);
    assert(data.ipv4_rx_bytes==3*rx && data.ipv6_rx_bytes==4*rx);
    assert(data.ipv4_tx_packets==tx && data.ipv6_tx_packets==2*tx);
    assert(data.ipv4_tx_bytes==3*tx && data.ipv6_tx_bytes==4*tx);
    assert(!live);
   }
   unreleased+=live;
   live=0;
  }
 }
 printf("IPA 4.11 mask mismatches %d\n",mask_error);
 printf("IPA 4.11 WDI3 failures %d/60, %d leaks, WDI3 off 60/60 passed\n",failures,unreleased);
 return leaks!=0 || failures!=0 || mask_error || unreleased;
}
'''
with tempfile.TemporaryDirectory() as d:
 exe=Path(d)/'check'
 subprocess.run(['cc','-std=gnu11','-O1','-x','c','-','-o',exe],input=code,text=True,check=True)
 sys.exit(subprocess.run([exe]).returncode)
