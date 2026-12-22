#!/usr/bin/env python3
"""Replay Samsung NFC wake-source ownership with a virtual millisecond clock."""
from pathlib import Path
import re
import sys

if not __debug__:
    raise RuntimeError("run without -O")
source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent/'src/sec_nfc.c'
text = source.read_text()

def section(start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]

def fields(s, op):
    return re.findall(r'\b' + op + r'\(&info->(\w+)[,)]', s)

def one(seq):
    assert len(seq) == 1, seq
    return seq[0]

wake = section('case SEC_NFC_WAKEUP:', 'break;')
sleep = section('case SEC_NFC_SLEEP:', 'break;')
mode = section('static void sec_nfc_set_mode(', '\n}')
close = section('static int sec_nfc_close(', '\n}')
npt = section('new == SEC_NFC_NPT_CMD_OFF', 'break;')
explicit = one(fields(wake, 'wake_lock'))
assert f'if (!wake_lock_active(&info->{explicit}))' in wake
assert fields(sleep, 'wake_lock_active') == [explicit]
assert 'if (info->mode == mode)' in mode
assert 'if (info->mode != SEC_NFC_MODE_BOOTLOADER)' in sleep
assert 'if (info->mode != SEC_NFC_MODE_BOOTLOADER)' in wake
irqs = fields(text, 'wake_lock_timeout')
assert len(irqs) == 2 and text.count(', 2*HZ);') == 2
assert 'sec_nfc_set_mode(info, SEC_NFC_MODE_OFF)' in close

# As in __pm_stay_awake, pm_wakeup_ws_event and pm_wakeup_timer_fn.
# One expiry per source. None is indefinite. Inactive sources are absent.
def replay(events):
    state = {}
    for when, event in events:
        state = {k:v for k,v in state.items() if v is None or v > when}
        if event == 'wake':
            state.setdefault(explicit, None)  # guarded by !wake_lock_active
        elif isinstance(event, int):
            key = irqs[event]
            state[key] = max(state.get(key) or 0, when + 2000)
        elif event != 'tick':
            for key in fields(event, 'wake_unlock'):
                state.pop(key, None)
    return state

failed = []
cases = 0
def check(label, events, expected):
    global cases
    cases += 1
    actual = replay(events)
    if actual != expected:
        failed.append((label, actual, expected))

held = {explicit:None}
for i, irq in enumerate(irqs):
    check('isolated', [(100,i),(2099,'tick')], {irq:2100})
    check('expired', [(100,i),(2100,'tick')], {})
    check('extended', [(100,i),(2000,i),(2100,'tick')], {irq:4000})
    for order in [(i,'wake'),('wake',i)]:
        events = [(100,order[0]), (200,order[1])]
        check(order, events+[(2300,'tick')], held)
        check('sleep during IRQ', events+[(300,sleep)], {irq:2100 if order[0]==i else 2200})
        check('repeated', events+[(400,'wake'),(500,i),(3000,'tick')], held)
        check('mode teardown', events+[(300,mode)], {})
for release in (sleep, mode, npt, close):
    check('release '+release[:24], [(100,'wake'), (200,'wake'), (300,release)], {})
check('indefinite', [(100,'wake'), (10000,'tick')], held)
cleanup = text.split('err_dev_reg:')[1].split('kfree(info);')
assert len(cleanup) == 3
if explicit not in irqs:
    assert f'if (!info->{explicit}.ws)' in text
    assert 'if (info->mode == SEC_NFC_MODE_OFF)' in close
assert irqs[0] == irqs[1]
for name in sorted({explicit, *irqs}):
    assert fields(text, 'wake_lock_init').count(name) == 1
    assert text.index('wake_lock_init(&info->'+name+',') < text.index('misc_register(&info->miscdev)')
for part in cleanup[:2]:
    cases += 1
    destroyed = fields(part, 'wake_lock_destroy')
    if any(destroyed.count(name) != 1 for name in {explicit, *irqs}):
        failed.append(('unbalanced destruction',destroyed))
for error in failed:
    print('FAIL',error)
print(f'{len(failed)}/{cases} failed')
sys.exit(bool(failed))
