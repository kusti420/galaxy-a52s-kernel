"""Replay legacy RMNET stall markers against net1hz rotations, without merging boots."""
import argparse
import re
import tarfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def stamp(raw):
    # Wall labels only. No inference about uptime or ordering across boots.
    dt = datetime.strptime('2026-' + raw.decode(), '%Y-%m-%d %H:%M:%S')
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def classify(window, target, expected):
    if len(window) != 4 or any(b[0]-a[0] != 1 for a,b in zip(window, window[1:])):
        return 'GAP'
    for dev in (target, b'rmnet_ipa0'):
        if any(dev not in row for _,row,_ in window):
            return 'MISSING'
        series = [row[dev] for _,row,_ in window]
        if any(x > y for a,b in zip(series, series[1:]) for x,y in zip(a,b)):
            return 'RESET'
        if series[-1][0] != series[0][0]:
            return 'RX_IN_WALL_WINDOW'
        if series[-1][2:] != series[0][2:]:
            return 'ERROR_OR_DROP'
    if any(len(q) != 1 or q[0] != 0 for _,_,q in window):
        return 'BACKLOG_OR_UNKNOWN'
    first,last = window[0][1],window[-1][1]
    if last[target][1]-first[target][1] != expected:
        return 'TX_MISMATCH'
    if last[b'rmnet_ipa0'][1] <= first[b'rmnet_ipa0'][1]:
        return 'NO_IPA_PROGRESS'
    return 'TX_PROGRESS_NO_RX'


def replay(paths):
    stats = Counter()
    events = defaultdict(set)
    for path in paths:
        stats['archives'] += 1
        with tarfile.open(path) as archive:
            for m in archive:
                if not re.fullmatch(r'k4logs/stalls[.]log(?:[.]\d+)?', m.name):
                    continue
                for line in archive.extractfile(m):
                    match = re.match(rb'=== STALL (.{14}) default=rmnet_data\d+ link=(rmnet_data\d+) tx\+(\d+)', line)
                    if match:
                        events[stamp(match[1])].add((match[2], int(match[3])))
    observations = defaultdict(set)
    wanted = {t-i for t in events for i in range(4)}
    for path in paths:
        with tarfile.open(path) as archive:
            for m in archive:
                if not re.fullmatch(r'k4logs/net1hz[.]log(?:[.]\d+)?', m.name):
                    continue
                stats['rotations'] += 1
                window = []
                for block in archive.extractfile(m).read().split(b'== ')[1:]:
                    if not re.match(rb'12-\d\d \d\d:\d\d:\d\d\n', block):
                        window.clear()
                        stats['bad_headers'] += 1
                        continue
                    t = stamp(block[:14])
                    stats['samples'] += 1
                    stats['adjacent'] += bool(window and t == window[-1][0]+1)
                    stats['dfc'] += b'dfc_qmi_tc:' in block
                    stats['backlog'] += b'backlog ' in block
                    devices = {}
                    queues = []
                    if t in wanted:
                        for line in block.splitlines():
                            f = line.split()
                            if len(f) == 17 and re.fullmatch(rb'rmnet_(?:data\d+|ipa0):', f[0]):
                                devices[f[0][:-1]] = tuple(int(f[i]) for i in (2,10,3,4,11,12))
                        queues = list(map(int, re.findall(rb'^qdisc Sent .*?backlog \S+ (\d+)p', block, re.M)))
                    window = window[-3:] + [(t, devices, queues)]
                    for dev,tx in events.get(t, ()):
                        observations[t,dev,tx].add(classify(window, dev, tx))
    if not stats['samples'] or not stats['rotations'] or stats['bad_headers']:
        raise ValueError(f'incomplete net1hz coverage {stats}')
    print(stats)
    for t,markers in sorted(events.items()):
        for dev,tx in sorted(markers):
            labels = observations[t,dev,tx] or {'NO_MATCH'}
            print(datetime.fromtimestamp(t,timezone.utc).strftime('%m-%d %H:%M:%S'),
                  dev.decode(), tx, ','.join(sorted(labels)), 'SIDE_UNKNOWN')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path, nargs='+')
    replay(parser.parse_args().archives)
