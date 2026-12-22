"""Run extracted IPA failure paths with a live coalescing channel (host only)."""
from pathlib import Path
import subprocess
import sys
import tempfile

dp = (Path(sys.argv[1]) / 'ipa_dp.c').read_text()
setup = dp.split('int ipa_setup_sys_pipe(struct ipa_sys_connect_params *sys_in, u32 *clnt_hdl)\n{', 1)[1]
nested = setup[setup.index('if (result) {', setup.index('result = ipa_setup_sys_pipe(sys_in, &lan_handle)')):setup.index('ipa3_default_evict_register();')]
transfer = dp.split('fail_get_gsi_ep_info:', 1)[1].split('return result;', 1)[0]
borrow = dp.rsplit('static int ipa_gsi_setup_coal_def_channel(', 1)[1]
borrow = borrow[borrow.index('if (result) {'):borrow.index('\n\treturn 0;')]
pm = setup.split('fail_gen2:', 1)[1].split('fail_pm:', 1)[0]
# Paired transfer allocated, then replenishment or data-path setup fails.
release = dp.split('static int ipa_release_paired_channel(',1)
release = ('static int ipa_release_paired_channel(' + release[1].split('\n}',1)[0]+'\n}'
           if len(release)==2 else 'static int ipa_release_paired_channel(struct ipa3_ep_context *ep){return 0;}')
code = r"""
#include <stdio.h>
#include <stdbool.h>
#include <errno.h>
#define IPAERR(...)
#define IPA_STATS_INC_CNT(...)
#define IPA_ACTIVE_CLIENTS_DEC_EP(c) votes--
#define dma_free_coherent(...) bad++
#define gsi_dealloc_evt_ring(...) bad++
#define ipa_pm_deregister(...) bad++
#define IPA_CLIENT_APPS_WAN_CONS 1
#define IPA_CLIENT_APPS_LAN_CONS 2
struct endpoint {
 int client, keep_ipa_awake, gsi_evt_ring_hdl;
 struct {void *evt_ring_base_vaddr;} gsi_mem_info;
 struct endpoint *sys; void *freepage_wq;
};
struct ipa3_ep_context { int gsi_chan_hdl; };
static int seq, inject;
#define gsi_reset_channel(h) (++seq==1 && inject!=1 ? 0 : -EIO)
#define gsi_dealloc_channel(h) (++seq==2 && inject!=2 ? 0 : -EIO)
#undef dma_free_coherent
#define dma_free_coherent(...) seq++
""" + release + r"""
#undef dma_free_coherent
#define dma_free_coherent(...) bad++
static int votes, bad, live, stop_error;
int ipa_teardown_sys_pipe(unsigned h) {
 if(h!=7 || !live) bad++;
 if(stop_error) return -EIO;
 live=0;
 return 0;
}
static int outer(struct endpoint *ep, unsigned *clnt_hdl, int result) {
 int ipa_ep_idx=7;
 """ + nested + r"""
 return 0;
fail_repl:
 if(live) bad++;
 *clnt_hdl=-1;
fail_gen:
 return result;
}
static int inner(struct endpoint *ep, void *user_data, int result) {
 """ + transfer + borrow + r"""
 return 0;
}
static void pm_fail(struct endpoint *ep) {
 """ + pm + r"""
}
int main(void) {
 int cases=0, failed=0, owner;
 struct ipa3_ep_context channel={0};
 for(inject=0;inject<3;inject++){
   seq=0;
   int rc=ipa_release_paired_channel(&channel);
   failed+=!!(seq!=(inject?inject:3) || rc!=(inject?-EIO:0));
   cases++;
 }
 for(int kind=1; kind<=2; kind++){
   struct endpoint ep={.client=kind,.sys=&ep,.gsi_evt_ring_hdl=7};
   bad=0;
   if(inner(&ep,&owner,-ENOMEM)!=-ENOMEM || bad || ep.gsi_evt_ring_hdl!=-1) failed++;
   cases++;
   bad=0;
   pm_fail(&ep);
   failed+=!!bad;
   cases++;
   /* A private PM client and ring must still be released once. */
   ep.freepage_wq=&owner;
   bad=0;
   pm_fail(&ep);
   failed+=bad!=1;
   cases++;
   ep.gsi_evt_ring_hdl=7;
   bad=0;
   if(inner(&ep,ep.sys,-ENOMEM)!=-ENOMEM || bad!=1) failed++;
   cases++;
   for(int keep=0;keep<=1;keep++) for(int err=0;err<=1;err++){
     unsigned h=7;
     ep.keep_ipa_awake=keep;
     bad=0; live=1; votes=!keep; stop_error=err;
     int rc=outer(&ep,&h,-ENOMEM);
     failed+=!!(bad || votes || live!=err || h!=(err?7u:~0u) || rc!=(err?-EIO:-ENOMEM));
     cases++;
   }
 }
 printf("%d/%d failed\n",failed,cases);
 return !!failed;
}
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    exe = tmp + '/coal'
    subprocess.run(['cc','-Wall','-Werror','-Wno-unused-label','-Wno-unused-variable',
                    '-fsanitize=undefined','-fno-sanitize-recover=all','-x','c','-o',exe,'-'],
                   input=code,text=True,check=True)
    sys.exit(subprocess.run([exe],timeout=5).returncode)
