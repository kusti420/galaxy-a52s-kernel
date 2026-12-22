# SPDX-License-Identifier: GPL-2.0
"""A partial iterator copy in the Q6 PCM path must fail, a full one must not."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

src = Path(sys.argv[1] if len(sys.argv) > 1 else
           Path(__file__).parent/'audio-kernel/asoc/msm-pcm-q6-v2.c').read_text()
conds = re.findall(r'rc = copy_(?:from|to)_iter\([^;]*;\n\s*if \(([^{]*)\) \{', src)
assert len(conds) == 2, conds
code = '#include <assert.h>\nint main(void)\n{\n\tunsigned long rc, xfer = 4096;\n'
for c in conds:
    for rc, failed in ((0, 1), (1, 1), (4095, 1), (4096, 0)):
        code += f'\trc = {rc}; assert(!!({c}) == {failed});\n'
code += '\treturn 0;\n}\n'
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp)/'t')
    subprocess.run(['cc', '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
print('PASS Q6 PCM playback and capture reject partial iterator copies')
