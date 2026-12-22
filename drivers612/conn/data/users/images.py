from pathlib import Path
import tempfile,subprocess as sp,zipfile,tarfile,hashlib
stock=Path.home()/'git/a52sxq-mainline/stock-firmware'
paths=[stock/n for n in ('fw-DWB5','fw-FWK4','fw')]+[Path('/mnt/B1/OneUi9/scratch/fw_a528b_latest/odin')]
def sha(data): return hashlib.sha256(data).hexdigest()
for p in paths:
  z,=p.glob('SM-A528B*.zip')
  for part,name in (("CP_","modem.bin.lz4"),("BL_","NON-HLOS.bin.lz4")):
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as t,zipfile.ZipFile(z) as ar:
        cp,=[n for n in ar.namelist() if n.startswith(part)]
        img=Path(t)/'modem.bin'
        with ar.open(cp) as f,tarfile.open(fileobj=f,mode='r|') as tar:
            for m in tar:
                if m.name==name:
                    img.write_bytes(sp.check_output(['lz4','-dc'],input=tar.extractfile(m).read()))
        print(part,cp.split('_')[1],sha(img.read_bytes()),flush=True)
        files=sp.check_output(['mdir','-b','-i',img,'::/image']).decode().splitlines()
        if not any(n.lower().endswith('/modem.mdt' if part=='CP_' else '/yupik_ipa_fws.mdt') for n in files): print('missing expected MDT', [n for n in files if 'ipa' in n.lower()]); raise ValueError(part)
        for prefix in ('modem','ipa','ipa_fws','yupik_ipa_fws','ipa_uc'):
            names=sorted(n for n in files if n.lower().split('/')[-1].startswith(prefix+'.'))
            if not names: continue
            h=hashlib.sha256()
            for n in names:
                b=sp.check_output(['mtype','-i',img,n])
                h.update(n.encode()+bytes.fromhex(sha(b)))
            print(prefix,len(names),h.hexdigest(),flush=True)
        print('related',[n for n in files if 'ipa' in n.lower()][:10],flush=True)
