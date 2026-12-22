from pathlib import Path
import re,subprocess,sys,tempfile
assert __debug__
here=Path(__file__).resolve().parent
repo=Path(sys.argv[1]) if len(sys.argv)>1 else here.parents[1]
root=repo/'drivers612/display/techpack/display-drivers/msm'
def read(f):return (root/f).read_text()
def extract(f,name):
    m=re.search(r'^(?:static )?(?:void|int) '+name+r'\([^;{]*\)\n\{.*?^\}',read(f),re.M|re.S)
    assert m,name
    return m.group()+'\n'
def run(code):
    with tempfile.TemporaryDirectory() as tmp:
        exe=Path(tmp)/'test'
        subprocess.run(['clang','-Wall','-Werror','-Wno-unused-function','-Wno-unused-variable',
            '-fsanitize=address,undefined','-fno-sanitize-recover=all','-x','c','-','-o',exe],
            input=code,text=True,check=True)
        sys.exit(subprocess.run([exe],timeout=20).returncode)
