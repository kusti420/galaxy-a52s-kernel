from pathlib import Path
import tempfile, subprocess as sp, re, os, sys
here=Path(__file__).resolve().parent
def replay():
    src=Path(sys.argv[1] if len(sys.argv)>1 else here.parent/'src/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa_pm.c').read_text()
    enum=src[src.index('enum ipa_pm_state {'):src.index('/*',src.index('#define IPA_PM_STATE_IN_PROGRESS'))]
    body=''
    if 'struct ipa_pm_drop {' in src:
        body=src[src.index('struct ipa_pm_drop {'):src.index('static void ipa_pm_deactivate_locked(')]
    for name in ['deactivate_client','activate_client',*(['ipa_pm_deactivate_locked'] if 'static void ipa_pm_deactivate_locked(' in src else []),*(['ipa_pm_finish_drop'] if 'static void ipa_pm_finish_drop(' in src else []),'activate_work_func','ipa_pm_deactivate_sync','ipa_pm_activate_helper','ipa_pm_deferred_deactivate','delayed_deferred_deactivate_work_func','ipa_pm_deactivate_all_deferred']:
        match,=re.findall(r'^(?:static )?(?:void|int) '+name+r'\([^;]*?\)\s*\{.*?^\}',src,re.M|re.S)
        body+='\n'+match+'\n'
    c=(here/'host.c.in').read_text().replace('/* ENUM */',enum).replace('/* DRIVER */',body)
    with tempfile.TemporaryDirectory(dir=here) as d:
        exe=Path(d)/'probe'
        sp.run(['cc','-std=gnu11','-Werror','-DARRAY_MASK='+str(int('active_client_bitmask[idx]' in body)),'-x','c','-','-o',exe],input=c,text=True,env=dict(os.environ,TMPDIR=d),check=True)
        r=sp.run([exe],capture_output=True,text=True)
        print(r.stdout,end='')
        if r.returncode not in (0,4) or r.stdout.count('CONTROL')!=4 or r.stdout.count('MID')!=4:
            raise ValueError(f'incomplete replay {r.returncode} {r.stderr}')
        return r.returncode
if __name__=='__main__':
    try: result=replay()
    except Exception as e:
        print(e,file=sys.stderr)
        result=2
    sys.exit(result)
