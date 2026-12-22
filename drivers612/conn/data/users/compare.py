"""Audit the exact reviewed C/header delta, including modem message definitions."""
from pathlib import Path
import hashlib,sys
def scan(base):
    paths=sorted(p for p in base.rglob('*') if p.suffix in {'.c','.h'} and not p.name.endswith('.mod.c'))
    return {str(p.relative_to(base)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
def verify(old,new,manifest):
    if old.keys()!=new.keys(): raise ValueError('inventory changed')
    if not old: raise ValueError('missing source')
    pairs={n:(old[n],new[n]) for n in old if old[n]!=new[n]}
    if pairs!=manifest: raise ValueError('unreviewed changes '+str(set(pairs.items())^set(manifest.items())))
    print(len(old),'source files,',len(pairs),'reviewed deltas')
if __name__=='__main__':
    old,new=map(scan,map(Path,sys.argv[1:3]))
    spec=Path(__file__).with_name('reviewed.tsv')
    manifest={n:(a,b) for n,a,b in (line.split() for line in spec.read_text().splitlines())}
    verify(old,new,manifest)
    for name in old:
        trial=new.copy()
        trial[name]='changed'
        try: verify(old,trial,manifest)
        except ValueError: continue
        raise RuntimeError(name)
    print(len(old),'single-file mutations detected')
