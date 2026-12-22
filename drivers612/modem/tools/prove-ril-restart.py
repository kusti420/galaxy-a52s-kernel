"""Proves the RIL modem restart on a lab phone. Restarts its modem three times.

  prove-ril-restart.py selftest
  prove-ril-restart.py PHONE1 PROBE OUTDIR      (hold the hub lease first)

PROBE is ril-reset-probe built for arm64. Needs root (su). The request is the ioctl
libsec-ril falls back to, sent as uid 1001 with CAP_NET_ADMIN on an AF_QIPCRTR socket,
but from the root shell's SELinux domain. The rild domain and rild's own decision to
ask are not exercised here. If rild itself asks during a case, that request joins and
the case fails on the exact count: read the saved log before blaming the kernel.
"""
import pathlib
import re
import subprocess
import sys
import time

MODEM = '4080000.remoteproc-mss'
REMOTE = '/data/local/tmp/ril-reset-probe'
BAD = re.compile(r'Kernel panic|Panicking|failed to recover|BUG:|Unable to handle kernel|sleeping function called|'
                 r'possible (?:recursive|circular) locking|blocked for more than|timed out on wait|start timed out|'
                 r'refcount_t:|WARNING: CPU')


def judge(log, probe, requests, joins):
    """Kernel log after the marker plus the probe output. Returns a list of problems."""
    bad = []
    count = lambda text: len(re.findall(text, log))
    calls = re.findall(r'REQUEST start=([\d.]+) ms=([\d.]+) ret=(-?\d+) errno=(\d+)', probe)
    if len(calls) != requests:
        bad.append(f'{len(calls)} request results, expected {requests}')
    for start, ms, ret, err in calls:
        if ret != '0':
            bad.append(f'request returned {ret} errno {err}')
        if float(ms) > 1000:
            bad.append(f'request blocked for {ms} ms')
    handled = count(r'handling crash #\d+ in ' + re.escape(MODEM))
    if handled != 1:
        bad.append(f'{handled} "handling crash" lines, expected exactly 1')
    ups = count(r'remote processor ' + re.escape(MODEM) + r' is now up')
    if ups != 1:
        bad.append(f'{ups} modem starts, expected exactly 1')
    if count(r'restart requested, reason bits 0x20') != 1:
        bad.append('silent request not logged exactly once')
    if count(r'restart request joins the one in progress') != joins:
        bad.append(f'expected {joins} joined requests')
    bad += sorted({'log: ' + m.group(0) for m in BAD.finditer(log)})
    return bad


def during_restart(log, probe):
    """The second request must arrive after the recovery began and before the modem was up."""
    t = lambda text: [float(x) for x in re.findall(r'\[\s*([\d.]+)\][^\n]*' + text, log)]
    join, begin, up = t('restart request joins'), t(r'handling crash #\d+ in ' + re.escape(MODEM)), \
        t('remote processor ' + re.escape(MODEM) + ' is now up')
    return bool(join and begin and up and begin[0] < join[0] < up[0])


def selftest():
    line = lambda t, s: f'[{t:12.6f}] {s}\n'
    one = line(1, f'qcom_q6v5_pas {MODEM}: restart requested, reason bits 0x20')
    crash = line(1.1, f'remoteproc remoteproc1: handling crash #1 in {MODEM}')
    up = line(3, f'remoteproc remoteproc1: remote processor {MODEM} is now up')
    join = line(1.5, f'qcom_q6v5_pas {MODEM}: restart request joins the one in progress')
    call = 'REQUEST start=1.0 ms=0.4 ret=0 errno=0\n'
    assert not judge(one + crash + up, call, 1, 0)
    assert not judge(one + crash + join + up, call * 2, 2, 1)
    assert during_restart(one + crash + join + up, '')
    assert not during_restart(one + crash + up + join.replace('1.5', '3.5'), '')
    wrong = [(one + crash + up + crash + up, call * 2, 2, 1), (one + up, call, 1, 0), (one + crash, call, 1, 0),
             ('', call, 1, 0), (one + crash + up, call.replace('ret=0 errno=0', 'ret=-1 errno=16'), 1, 0),
             (one + crash + up, call.replace('ms=0.4', 'ms=2400.0'), 1, 0), (one + crash + up, '', 1, 0),
             (one + crash + up + line(4, f'qcom_q6v5_pas {MODEM}: timed out on wait'), call, 1, 0),
             (one + crash + up + line(4, 'Kernel panic - not syncing: x'), call, 1, 0),
             (one + crash + up, call * 2, 2, 1)]
    for i, case in enumerate(wrong):
        assert judge(*case), i
    print(f'selftest: 2 good logs accepted, {len(wrong)} bad logs rejected')


class Gone(Exception):
    """The phone left adb: a panic or reboot until shown otherwise."""


class Phone:
    def __init__(self, serial):
        self.base = ['adb', '-s', serial]

    def run(self, *args, timeout=60):
        r = subprocess.run(self.base + list(args), capture_output=True, text=True, errors='replace', timeout=timeout)
        if 'device offline' in r.stderr or ('not found' in r.stderr and 'device' in r.stderr):
            raise Gone(r.stderr.strip())
        return r

    def root(self, cmd, timeout=60):
        r = self.run('shell', "su -c '" + cmd + "'", timeout=timeout)
        return r.stdout + r.stderr


def main():
    if sys.argv[1:] == ['selftest']:
        return selftest()
    serial, probe, out = sys.argv[1:]
    if serial != 'PHONE1':
        raise SystemExit('Only for the lab phone "broken"')
    selftest()
    out = pathlib.Path(out)
    out.mkdir(parents=True)
    p = Phone(serial)
    failures, skipped = [], []

    def note(name, text):
        print(f'{name}: {text}', flush=True)
        with (out / 'summary.txt').open('a') as f:
            f.write(f'{name}: {text}\n')

    def need(name, ok, text):
        note(name, ('ok ' if ok else 'FAIL ') + text)
        if not ok:
            failures.append(name)
        return ok

    if 'uid=0' not in p.root('id'):
        raise SystemExit('no root')
    boot = p.root('cat /proc/sys/kernel/random/boot_id').strip()
    note('kernel', p.root('uname -r').strip())
    rproc = p.root(f'grep -l {MODEM} /sys/class/remoteproc/*/name').strip().rsplit('/', 1)[0]
    if not rproc.startswith('/sys/class/remoteproc/'):
        raise SystemExit('modem remoteproc not found: ' + rproc)
    read = lambda n: p.root(f'cat {rproc}/{n}').strip()
    syms = p.root('grep -wE "yupik_ril_silent_ssr|qcom_q6v5_request_restart" /proc/kallsyms')
    need('kallsyms', all(s in syms for s in ('yupik_ril_silent_ssr', 'qcom_q6v5_request_restart')),
         'r11 modules loaded (r9 has neither name, r10 only the first)')
    note('sysfs ssr file', p.root(f'ls /sys/devices/platform/soc/{MODEM}/ssr').strip()
         + ' (present: rild uses it first and this proof covers only its fallback)')
    note('coredump', read('coredump') + ' (recorded only)')
    note('restart_level', p.root('cat /sys/bus/msm_subsys/devices/*/restart_level | sort | uniq -c').strip()
         + ', prop ' + repr(p.root('getprop persist.vendor.ssr.restart_level').strip()))
    ready = need('recovery', read('recovery') == 'enabled', read('recovery'))
    ready &= need('state', read('state') == 'running', read('state'))
    if failures:
        raise SystemExit('Not started: preconditions failed')

    if p.run('push', probe, REMOTE).returncode:
        raise SystemExit('push failed')
    p.root(f'chmod 755 {REMOTE}')
    services = lambda: set(re.findall(r'SERVICE (\d+)', p.root(f'{REMOTE} lookup')))
    was = None
    try:
        before = services()
        need('modem services before', {'3', '11'} <= before, f'{len(before)} QMI services, NAS and UIM present')
        need('unprivileged', 'ret=-1 errno=1' in p.root(f'{REMOTE} refused'), 'uid 2000 gets EPERM')

        cases = [('single request', 1, 0), ('two requests at once', 2, 0), ('second request 300 ms later', 2, 300)]
        for number, (name, requests, gap) in enumerate(cases, 1):
            if failures:
                skipped.append(name)
                continue
            marker = f'ril-restart-proof {boot[:8]} {number}'
            p.root(f'echo "{marker}" > /dev/kmsg')
            p.root('logcat -b radio -c')
            sent = p.root(f'{REMOTE} reset {requests} {gap} 1')
            back = False
            deadline = time.time() + 60
            while time.time() < deadline and not back:
                time.sleep(2)
                back = read('state') == 'running' and before <= services()
            time.sleep(10)	# a second restart would show up here
            log = p.root('dmesg').split(marker, 1)
            (out / f'{number}-dmesg.txt').write_text(log[-1])
            (out / f'{number}-probe.txt').write_text(sent)
            (out / f'{number}-radio.txt').write_text(p.root('logcat -b radio -d -v threadtime'))
            if not need(f'{name}: log', len(log) == 2, 'marker found in dmesg'):
                continue
            problems = judge(log[1], sent, requests, requests - 1)
            need(name, not problems, '; '.join(problems) or 'exactly one restart')
            if gap and not problems and not during_restart(log[1], sent):
                need(name + ': timing', False, 'second request did not fall inside the recovery, change the gap')
            need(f'{name}: modem back', back and before <= services(), 'running and every earlier QMI service offered again')
            need(f'{name}: no reboot', p.root('cat /proc/sys/kernel/random/boot_id').strip() == boot, 'boot id')

        # The radio stack talks to the restarted modem: power it down and up, then put the setting back.
        if not failures:
            was = p.root('settings get global airplane_mode_on').strip()
            p.root('logcat -b radio -c')
            for state in (('enable', 'disable') if was != '1' else ('disable', 'enable')):
                p.root(f'cmd connectivity airplane-mode {state}')
                time.sleep(12)
            radio = p.root('logcat -b radio -d -v threadtime')
            (out / 'radio-power.txt').write_text(radio)
            answers = re.findall(r'< RADIO_POWER\b[^\n]*', radio)
            need('radio answers', bool(answers) and not any('error' in a.lower() for a in answers),
                 f'{len(answers)} RADIO_POWER responses without error')
            need('airplane mode restored', p.root('settings get global airplane_mode_on').strip() == was, was)
            avc = [x for x in p.root('dmesg').splitlines() if 'avc:' in x and 'rild' in x]
            note('rild denials (recorded only)', str(len(avc)))
    except (Gone, subprocess.TimeoutExpired) as e:
        need('phone reachable', False, f'{e}. Treat as panic or reboot, collect last_kmsg')
    finally:
        try:
            if was in ('0', '1'):
                p.root('cmd connectivity airplane-mode ' + ('enable' if was == '1' else 'disable'))
            p.root(f'unlink {REMOTE}')
        except (Gone, subprocess.TimeoutExpired):
            note('cleanup', f'NOT DONE: airplane mode was {was}, {REMOTE} may remain')
    if skipped:
        note('NOT RUN', ', '.join(skipped))
    note('RESULT', 'FAIL ' + ', '.join(failures) if failures else 'PASS')
    raise SystemExit(bool(failures))


if __name__ == '__main__':
    main()
