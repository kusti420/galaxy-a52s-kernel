"""Decode a bounded sample. Require an independently observed stall interval."""
import argparse
import math
import re
import sys
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(s):
    require(re.fullmatch(r'[0-9]{1,20}', s), 'invalid counter')
    return int(s)


def parse(text, queries=None):
    lines = iter(text.splitlines())
    trace = next(lines)
    require(trace in ('TRACE', 'NO_TRACE'), 'trace status')
    tag, count, kernel, epoch = next(lines).split()
    require(tag == 'BEGIN' and number(epoch) > 0 and 3 <= number(count) <= 2400, 'header')
    samples = []
    previous = {}
    for i in range(int(count)):
        tag, index, ts = next(lines).split()
        t = float(ts)
        require(tag == 'S' and number(index) == i and math.isfinite(t) and t >= 0, 'sample')
        if samples:
            require(0 < t - samples[-1][0] <= 1.00001, 'sampling gap')
        dev, queues, topology = {}, {}, {}
        while True:
            kind, name, *values = next(lines).split()
            if kind == 'E':
                require(not values and 0 <= float(name)-t <= .25, 'slow sample')
                break
            require(re.fullmatch('rmnet_(data[0-9]+|ipa0)', name), 'bad device')
            if kind == 'D':
                require(name not in dev and len(values) == 6, 'duplicate or invalid device')
                dev[name] = tuple(map(number, values))
                require(all(x >= y for x,y in zip(dev[name], previous.get(name, ()))), 'reset')
            else:
                require(kind == 'Q' and name in dev and len(values) == 4, 'queue')
                parent, packets, discipline, handle = values
                require(re.fullmatch('[a-zA-Z0-9_]+',discipline) and
                        re.fullmatch('[a-fA-F0-9]*:',handle),'qdisc')
                topology[name,parent] = discipline, handle
                require(parent == 'root' or re.fullmatch('[a-fA-F0-9]*:[a-fA-F0-9]+',parent),'parent')
                require(parent not in queues.setdefault(name, {}), 'duplicate queue')
                queues[name][parent] = number(packets)
        require('rmnet_ipa0' in dev and 'rmnet_ipa0' in queues, 'missing IPA')
        require(not previous or previous.keys() == dev.keys(), 'interface change')
        require(not samples or samples[-1][3] == topology, 'queue change')
        samples.append((t, dev, queues, topology))
        previous = dev
    counts, events, records = [], [], []
    query_mode = False
    for line in lines:
        if line == 'END':
            break
        fields = line.split()
        if line == 'QUERY':
            require(not counts and not events and not query_mode and trace=='TRACE','query mode')
            query_mode = True
        elif fields[0] == 'T':
            m = re.fullmatch(r'T ([0-9]+[.][0-9]+): tx_id=([0-9]+) mux=([0-9]+) bearer=(-?[0-9]+) result=(-?[0-9]+) response=([01])',line)
            require(query_mode and len(counts)==8 and m, 'malformed query')
            stamp = float(m[1])
            tx, mux, bearer, rc, rx = map(int,m.groups()[1:])
            require(samples[0][0]-2 <= stamp <= samples[-1][0]+2 and tx < 2**32
                    and mux < 256 and -rx <= bearer < 256 and -4095 <= rc <= 0, 'query bounds')
            records.append((stamp,tx,mux,bearer,rc,rx))
        elif fields[0] == 'N':
            require(not events and len(fields) == 3 and fields[1] == f'cpu{len(counts)}', 'trace stats')
            counts.append(number(fields[2]))
        else:
            m = re.fullmatch(r'F ([0-9]+[.][0-9]+): dev=(rmnet_data[0-9]+) txq=([0-9]+) (enable|disable)',line)
            require(m, 'malformed DFC')
            stamp, name, q, action = m.groups()
            require(name in previous and samples[0][0]-2 <= float(stamp) <= samples[-1][0]+2,'DFC clock/device')
            require(not events or events[-1][0] < float(stamp), 'ambiguous event order')
            events.append((float(stamp),name,number(q),action))
    else:
        raise ValueError('missing completion')
    require(next(lines,None) is None and len(counts) == (8 if trace=='TRACE' else 0)
            and sum(counts) == len(events)+len(records), 'trace loss or trailing data')
    if queries is not None:
        require(query_mode and records, 'no query evidence')
        queries.extend(records)
    return samples, events, trace, kernel, int(epoch)


def decide(parsed, name, start, end):
    rows, events, trace, _, _ = parsed
    require(rows[0][0] <= start < end <= rows[-1][0], 'outside capture')
    window = [r for r in rows if start <= r[0] <= end]
    require(len(window) >= 5 and window[-1][0]-window[0][0] >= 3, 'short interval')
    ipa = 'rmnet_ipa0'
    require(name.startswith('rmnet_data') and name in rows[0][1], 'no target')
    def delta(dev):
        return tuple(b-a for a,b in zip(window[0][1][dev],window[-1][1][dev]))
    v, p = delta(name), delta(ipa)
    print('rx tx rxerr rxdrop txerr txdrop',name,*v,ipa,*p)
    peers = [d for d in rows[0][1] if d not in (name,ipa) and any(delta(d))]
    if peers:
        return 'MIXED_BEARERS'
    if any(v[2:]) or any(p[2:]):
        return 'LOCAL_DROP_OR_ERROR'
    require(all(row[2].get(name) for row in window),'missing queue')
    def backlog(d):
        return [max(row[2][d].values()) for row in window]
    require(all(row[2][name].keys() == window[0][2][name].keys() for row in window),'queue change')
    q = backlog(name)
    def leaves(dev):
        queues = window[0][2][dev]
        require('root' in queues, 'missing root')
        kind,handle = window[0][3][dev,'root']
        if kind != 'mq':
            return {}
        require(len(queues)>1, 'missing mq children')
        major = int(handle[:-1] or '0',16)
        result = {}
        for parent in queues:
            if parent == 'root':
                continue
            group,minor = parent.split(':')
            idx = int(minor,16)-1
            if int(group or '0',16) != major or idx < 0:
                return None
            require(idx not in result, 'duplicate mq leaf')
            result[idx] = parent
        return result

    mapping, ipa_mapping = leaves(name), leaves(ipa)
    stopped = {}
    overlap = False
    for t,d,idx,action in events:
        if d != name or t > end:
            continue
        if action == 'disable':
            stopped.setdefault(idx,t)
        elif stopped.pop(idx,None) is not None and t >= start:
            overlap = True
    # A queue wake outside this tracepoint can invalidate old disables.
    # Require a fresh edge before the first post-start backlog sample.
    blocked = [idx for idx,t in stopped.items() if start <= t <= window[1][0]]
    print('DFC', trace, 'disable/enable',
          [sum(d==name and start<=t<=end and a==kind for t,d,_,a in events)
           for kind in ('disable','enable')],
          'unmatched disables',blocked,'max queue',max(q),'max IPA queue',max(backlog(ipa)))
    if not v[1] and min(q[1:]) > 0:
        if blocked:
            for idx in blocked:
                parent = (mapping or {}).get(idx)
                if parent and all(row[2][name].get(parent,0)>0 for row in window[1:]):
                    return 'DFC_DISABLE_WITH_BACKLOG'
            return 'TX_BACKLOG_DFC_UNMATCHED'
        return 'TX_BACKLOG_UNATTRIBUTED'
    if v[1] and not p[1] and min(backlog(ipa)[1:]) > 0:
        return 'KERNEL_IPA_TX_BACKLOG'
    if p[0] >= 3 and not v[0]:
        return 'IPA_RX_WITHOUT_VND_RX'
    def sustained(dev):
        origin = window[0][0]
        third = (window[-1][0] - origin)/3
        intervals = {min(2, int(((a[0]+b[0])/2-origin)/third))
                     for a,b in zip(window, window[1:])
                     if b[1][dev][1] > a[1][dev][1]}
        return intervals == {0, 1, 2}
    if (sustained(name) and sustained(ipa) and not any(
            d == name and start <= t <= end and action == 'disable'
            for t,d,_,action in events) and v[1] >= 3 and p[1] >= 3 and not p[0] and not v[0]
            and not max(q) and not max(backlog(ipa)) and trace=='TRACE'
            and mapping is not None and ipa_mapping is not None and not stopped and not overlap):
        return 'POST_IPA_SUBMIT_RADIO_POSSIBLE'
    return 'INCONCLUSIVE'


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('capture',type=Path)
    cli.add_argument('device')
    cli.add_argument('start',type=float,help='boot seconds')
    cli.add_argument('end',type=float,help='boot seconds')
    a = cli.parse_args()
    try:
        data = parse(a.capture.read_text())
        result = decide(data,a.device,a.start,a.end)
        print(result)
        sys.exit(4 if result in ('DFC_DISABLE_WITH_BACKLOG','KERNEL_IPA_TX_BACKLOG','LOCAL_DROP_OR_ERROR') else 2)
    except (ValueError, StopIteration, IndexError, OSError) as exc:
        sys.exit('INCOMPLETE '+(str(exc) or 'truncated capture'))
