"""Read-only log replay or lab observation. Never initiates a reset."""
import argparse
import re
import subprocess

parser = argparse.ArgumentParser()
source = parser.add_mutually_exclusive_group(required=True)
source.add_argument('--log')
source.add_argument('--leased', choices=['PHONE1', 'PHONE2', 'DAILYPHONE'])
args = parser.parse_args()


def shell(*cmd):
    return subprocess.check_output(['adb', '-s', args.leased, 'shell', *cmd],
                                   text=True, errors='replace').strip()


if args.log:
    with open(args.log, errors='replace') as f:
        lines = f.readlines()
else:
    boot = shell('cat', '/proc/sys/kernel/random/boot_id')
    lines = shell('logcat', '-b', 'radio', '-b', 'main', '-d', '-v', 'threadtime',
                  'RILD:D', 'RILD2:D', '*:S').splitlines()

phase = 'waiting'
channels = set()
for line in lines:
    match = re.search(r'\d+:\d+:\d+\.\d+\s+(\d+)\s+\d+\s+\w\s+(RILD2?)\s*:', line)
    if not match:
        continue
    pid = match.group(1)
    if 'Force CP Reset by CP Request' in line:
        if phase != 'waiting':
            raise SystemExit('Repeated reset request, investigate')
        old = pid
        phase = 'requested'
    elif phase == 'waiting':
        continue
    elif 'ioctl(RESET) error' in line:
        raise SystemExit('FAIL reset ioctl rejected')
    elif phase == 'requested' and pid == old and 'CP Force Reset(1)' in line:
        phase = 'accepted'
    elif 'RIL Daemon Started' in line:
        if phase != 'accepted' or pid == old:
            raise SystemExit('Unexpected daemon restart')
        new = pid
        phase = 'started'
    elif phase == 'started' and pid == new and 'QMI serive(0) is initialized' in line:
        channels.add(match.group(2))
        if channels == {'RILD', 'RILD2'}:
            phase = 'reconnected'

if phase != 'reconnected':
    raise SystemExit('Incomplete CP restart evidence, phase=' + phase)
if args.leased:
    bb = shell('getprop', 'gsm.version.baseband')
    states = shell('getprop', 'gsm.sim.state').split(',')
    versions = [v.strip().lower() for v in bb.split(',')]
    if len(versions) != 2 or any(
            v in ('', 'null', 'n/a') or 'unknown' in v for v in versions):
        raise SystemExit('Baseband or SIM states unresolved')
    if len(states) != 2 or any(
            x not in ('ABSENT', 'LOADED') for x in states):
        raise SystemExit('Baseband or SIM states unresolved')
    if not boot or boot != shell('cat', '/proc/sys/kernel/random/boot_id'):
        raise SystemExit('Boot changed or unreadable')
    print('PASS current baseband and both SIM states')
print('PASS request, acceptance, daemon replacement and both QMI channels reconnected')
