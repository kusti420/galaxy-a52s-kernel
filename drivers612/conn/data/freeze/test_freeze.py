"""Offline regression for classify.py. Run with python3 -B test_freeze.py."""
import contextlib
import io
import runpy
import subprocess
import unittest
from pathlib import Path


CLASSIFIER = runpy.run_path(str(Path(__file__).with_name('classify.py')))
DISABLE = 'F 100.100: dev=rmnet_data0 txq=0 disable'
ENABLE = 'F 102.000: dev=rmnet_data0 txq=0 enable'
RADIO = 'POST_IPA_SUBMIT_RADIO_POSSIBLE'
MATCH = 'DFC_DISABLE_WITH_BACKLOG'
UNMATCHED = 'TX_BACKLOG_DFC_UNMATCHED'


def capture(events=(), *, target='idle', ipa='idle', queued=False,
            blocked=False, root='mq', handle='77:', parent='77:1',
            peer=False, trace=True):
    """Nine half-second samples. Each D row owns only its following queues."""
    def tx(mode, i):
        if mode == 'burst':
            return 8 if i else 0
        if mode == 'gap':
            return (0, 1, 2, 2, 2, 2, 2, 3, 4)[i]
        return i if mode == 'active' else 0

    rows = ['TRACE' if trace else 'NO_TRACE', 'BEGIN 9 6.12.81 1700000000']
    for i in range(9):
        t = 100 + i / 2
        rows.extend([
            f'S {i} {t:.2f}',
            f'D rmnet_ipa0 0 {tx(ipa, i)} 0 0 0 0',
            f'Q rmnet_ipa0 root {int(blocked)} fq_codel 0:',
            f'D rmnet_data0 0 {tx(target, i)} 0 0 0 0',
            f'Q rmnet_data0 root {int(queued)} {root} {handle}',
            f'Q rmnet_data0 {parent} {int(queued)} pfifo 23:',
        ])
        if peer:
            rows.extend([f'D rmnet_data1 0 {i} 0 0 0 0',
                         'Q rmnet_data1 root 0 fq_codel 0:'])
        rows.append(f'E {t+.05:.2f}')
    if trace:
        rows.extend(f'N cpu{i} {len(events) if not i else 0}' for i in range(8))
    return '\n'.join([*rows, *events, 'END', ''])


def classify(text):
    with contextlib.redirect_stdout(io.StringIO()):
        parsed = CLASSIFIER['parse'](text)
        return CLASSIFIER['decide'](parsed, 'rmnet_data0', 100, 104)


class FreezeTests(unittest.TestCase):
    def incomplete(self, text):
        with self.assertRaises((ValueError, StopIteration, IndexError)):
            classify(text)

    def test_sampler(self):
        script = Path(__file__).with_name('sample.sh').read_text()
        def awk(marker, data):
            body = script.split(marker, 1)[1].split("'", 1)[0]
            return subprocess.check_output(['awk', body], input=data, text=True)
        for root in ('mq','htb'):
            data = (f'qdisc {root} 77: dev rmnet_data0 root refcnt 2\n'
                    ' backlog 12b 1p requeues 0\n'
                    'qdisc pfifo 23: dev rmnet_data0 parent 77:1 limit 10p\n'
                    ' backlog 12b 1p requeues 0\n')
            self.assertEqual(awk("tc -s qdisc show | awk '", data),
                             f'Q rmnet_data0 root 1 {root} 77:\nQ rmnet_data0 77:1 1 pfifo 23:\n')
        line = ' proc-name-123 [002] .... 100.100: dfc_qmi_tc: dev=rmnet_data0 txq=0 disable\n'
        self.assertEqual(awk("done\nawk '", '# header\n'+line), DISABLE+'\n')
        self.incomplete('=== 12-19 10:00:38\n=== 12-19 10:01:38\n')

    def test_matched_mq(self):
        for handle, parent, index in [('77:', '77:1', 0), ('0:', ':1', 0),
                                      ('77:', '77:a', 9)]:
            with self.subTest(handle=handle, parent=parent):
                event = DISABLE.replace('txq=0', f'txq={index}')
                self.assertEqual(classify(capture([event], queued=True,
                                                 handle=handle, parent=parent)), MATCH)

    def test_unmatched_mq(self):
        for options in [dict(root='htb'), dict(parent='aa:1'), dict(parent='77:2')]:
            with self.subTest(options=options):
                self.assertEqual(classify(capture([DISABLE], queued=True, **options)), UNMATCHED)

    def test_release(self):
        for events in [[], [DISABLE, ENABLE]]:
            self.assertEqual(classify(capture(events, queued=True)), 'TX_BACKLOG_UNATTRIBUTED')

    def test_controls(self):
        self.assertEqual(classify(capture()), 'INCONCLUSIVE')
        self.assertEqual(classify(capture(peer=True)), 'MIXED_BEARERS')
        self.assertEqual(classify(capture(target='active', blocked=True)), 'KERNEL_IPA_TX_BACKLOG')
        self.assertEqual(classify(capture().replace('D rmnet_ipa0 0 ', 'D rmnet_ipa0 7 ', 1)
                                  .replace('D rmnet_ipa0 0 ', 'D rmnet_ipa0 10 ')),
                         'IPA_RX_WITHOUT_VND_RX')
        self.assertEqual(classify(capture(target='active').replace(
            'D rmnet_data0 0 8 0 0 0 0', 'D rmnet_data0 0 8 0 0 0 1')), 'LOCAL_DROP_OR_ERROR')

    def test_radio(self):
        self.assertEqual(classify(capture(target='active', ipa='active')), RADIO)
        for target, ipa in [('gap', 'active'), ('active', 'gap'),
                            ('burst', 'active'), ('active', 'burst')]:
            with self.subTest(target=target, ipa=ipa):
                self.assertEqual(classify(capture(target=target, ipa=ipa)), 'INCONCLUSIVE')
        self.assertEqual(classify(capture(target='active', ipa='active', trace=False)),
                         'INCONCLUSIVE')

    def test_stop_excludes_radio(self):
        for events in [[DISABLE], [DISABLE, ENABLE], [DISABLE.replace('100.100', '103.900')]]:
            with self.subTest(events=events):
                self.assertEqual(classify(capture(events, target='active', ipa='active')),
                                 'INCONCLUSIVE')

    def test_order(self):
        for events in [[ENABLE, DISABLE], [DISABLE, ENABLE.replace('102.000', '100.100')]]:
            with self.subTest(events=events):
                self.incomplete(capture(events, queued=True))

    def test_topology(self):
        text = capture()
        for old, new in [('fq_codel 0:', 'pfifo 0:'), ('fq_codel 0:', 'fq_codel 1:'),
                         ('mq 77:', 'htb 77:'), ('pfifo 23:', 'pfifo 24:'),
                         ('77:1', '77:2'), ('Q rmnet_data0 77:1 0 pfifo 23:\n', '')]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, text)
                self.incomplete(text.replace(old, new, 1))
        self.incomplete('\n'.join(row for row in text.splitlines()
                                  if not row.startswith('Q rmnet_data0 ')))

    def test_integrity(self):
        text = capture()
        for old, new in [('N cpu7 0', 'N cpu6 0'), ('N cpu7 0', 'N cpu8 0'),
                         ('N cpu7 0', 'N cpu7 1'), ('N cpu7 0\n', ''),
                         ('END', ''), ('END', 'END\nEND'), ('S 2 101.00', 'S 2 105.00'),
                         ('E 100.05', 'E 100.40')]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, text)
                self.incomplete(text.replace(old, new))
        self.incomplete(capture(target='active').replace(
            'D rmnet_data0 0 8 ', 'D rmnet_data0 0 0 '))


if __name__ == '__main__':
    unittest.main()
