from pathlib import Path
import subprocess as sp,sys,tempfile
s=Path(sys.argv[1]).read_text()
a=s.index('while (vma) {',s.index('static int show_smaps_rollup('))
a=s.index('goto out_unlock;',a)
a=s.index('}',a)+1
b=s.index('last_vma_end = vma->vm_end;',a)+len('last_vma_end = vma->vm_end;')
src="""
#include <assert.h>
#define file_inode(x) (x)
#define SUSFS_IS_INODE_SUS_MAP(x) ((x)==2)
#define smap_gather_stats_range(p,v,m,end) (calls = 2)
#define smap_gather_stats(p,v,m) (calls = 1)
struct area { int vm_start, vm_end, vm_file; };
int main(void) {
 for(int f=0; f<3; f++) for(int overlap=0;overlap<2;overlap++) {
 int last_vma_end=20,calls=0;
 struct area v={20-overlap,30,f}, *vma=&v;
"""+s[a:b]+"""
 assert(last_vma_end==30);
#ifdef CONFIG_KSU_SUSFS_SUS_MAP
 if(f==2) { if(calls) return 1; continue; }
#endif
 assert(calls==1+overlap);
 }
}
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as t:
 exe=Path(t)/'check'
 for flags in [[],['-DCONFIG_KSU_SUSFS_SUS_MAP']]:
  sp.run(['cc','-x','c','-','-o',exe,*flags],input=src,text=True,check=True)
  sp.run([exe],check=True)
 print('12/12 paths passed')
