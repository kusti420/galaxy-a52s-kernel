#!/usr/bin/env python3
"""build.sh must build qcacld without the seven debug options 5.4 did not have.

Runs `build.sh qcacld` with a recording `make`, lets the real make evaluate the
profile with those arguments, then runs `build.sh check` on a header that has
one option on: it must be refused.
usage: test-debug-options.py [BUILD_SH [WLAN_SOURCE]] ; without WLAN_SOURCE it is made as the release makes it
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'build.sh')
CONF = 'qcacld-3.0/configs/lahaina_gki_qca6750_defconfig'
OFF = ['CONFIG_' + n for n in (
    'WLAN_LOG_DEBUG', 'VERBOSE_DEBUG', 'DEBUG_RX_RING_BUFFER', 'DP_TRACE',
    'RX_HASH_DEBUG', 'ENABLE_HAL_REG_WR_HISTORY', 'WLAN_POWER_DEBUG')]

with tempfile.TemporaryDirectory() as root:
    src = sys.argv[2] if len(sys.argv) > 2 else f'{root}/built'
    if len(sys.argv) <= 2:
        subprocess.run(['bash', os.path.join(HERE, '../../../bsp612/round/wlan/source.sh'), src], check=True,
                       env=dict(os.environ, DIRTY_OK='1'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PROFILE = os.path.join(os.path.abspath(src), CONF)
    wlan = f'{root}/drivers612/conn/wlan'
    work = f'{wlan}/work'
    for d in (f'{work}/qcacld-3.0/cmn/qdf', f'{work}/qcacld-3.0/configs', f'{work}/platform', f'{root}/bin'):
        os.makedirs(d)
    shutil.copy(BUILD, wlan + '/build.sh')
    open(f'{root}/bin/make', 'w').write(f'#!/bin/sh\nprintf "%s\\n" "$@" > {root}/args\n')
    os.chmod(f'{root}/bin/make', 0o755)
    env = {k: v for k, v in os.environ.items() if k not in ('WORK', 'WLAN_DEBUG_LOG')}
    subprocess.run(['bash', wlan + '/build.sh', 'qcacld'], capture_output=True,
                   env=dict(env, PATH=f'{root}/bin:' + env['PATH']))
    args = [a for a in open(f'{root}/args').read().splitlines()
            if a.startswith('CONFIG_') and '\n' not in a]
    mk = f'{root}/eval.mk'
    open(mk, 'w').write(f'include {PROFILE}\n' +
                        ''.join(f'$(info {k}=$({k}))\n' for k in OFF) + 'all: ;\n')
    out = subprocess.run(['make', '-s', '-f', mk, *args, 'all'], capture_output=True,
                         text=True, check=True).stdout
    values = dict(l.split('=', 1) for l in out.splitlines() if l.startswith('CONFIG_'))
    bad = [f'{k} is built as {values[k]}' for k in OFF if values[k] != 'n']

    tables = [f'{root}/bsp612/out/lahaina', f'{root}/bsp612/soc-repo-staging/build',
              f'{work}/platform', f'{work}/qcacld-3.0']
    for d in tables:
        os.makedirs(d, exist_ok=True)
        open(d + '/Module.symvers', 'w').write('0\tunused\tvmlinux\n')
    for k in OFF:
        open(f'{work}/qcacld-3.0/configs/kbuild_defines.h', 'w').write(f'#define {k} 1\n')
        r = subprocess.run(['bash', wlan + '/build.sh', 'check'], capture_output=True, text=True, env=env)
        if 'compiled into wlan.ko' not in r.stderr:
            bad.append(f'check accepts {k}')

print('\n'.join(bad) or 'ok')
sys.exit(bool(bad))
