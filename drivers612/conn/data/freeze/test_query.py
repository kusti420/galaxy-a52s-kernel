import subprocess
import unittest
from pathlib import Path
from test_freeze import capture
from query import summarize

def sample(*records):
    return capture(records).replace('N cpu0','QUERY\nN cpu0')

class QueryTest(unittest.TestCase):
    def test_query(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        rx = tx[:-1]+'1'
        def states(*records):
            return [r[2] for r in summarize(sample(*records))]
        self.assertEqual(states(tx), ['OPEN_IN_CAPTURE'])
        self.assertEqual(states(rx,tx), ['REPLY'])
        self.assertEqual(states(tx,rx,rx), ['AMBIGUOUS_OR_UNMATCHED'] * 2)
        self.assertEqual(states(tx,rx.replace('mux=1','mux=2')), ['OPEN_IN_CAPTURE','AMBIGUOUS_OR_UNMATCHED'])
        self.assertEqual(states(tx,rx.replace('result=0','result=-61')), ['REPLY_REJECTED'])
        self.assertEqual(states(tx.replace('tx_id=7','tx_id=0').replace('result=0','result=-12')), ['LOCAL_ERROR'])
        for bad in (capture(),sample(),sample(tx).replace('cpu0 1','cpu0 0'),sample(tx+' data'),sample(tx.replace('mux=1','mux=256'))):
            with self.assertRaises(ValueError):
                list(summarize(bad))
        awk = Path(__file__).with_name('sample.sh').read_text().split("done\nawk '",1)[1].split("'",1)[0]
        line = ' private-name-123 [002] .... 100.100: dfc_query: '+tx.split(': ')[1]+'\n'
        self.assertEqual(subprocess.check_output(['awk',awk],input=line,text=True),tx+'\n')

    def test_short_responses(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        errors = [f'T 101.200: tx_id=7 mux=1 bearer=-1 result={rc} response=1'
                  for rc in (-90, -71, -108)]
        ambiguous = 'AMBIGUOUS_OR_UNMATCHED'
        for rc, response in zip((-90, -71, -108), errors):
            with self.subTest(rc=rc):
                rows = list(summarize(sample(tx, response)))
                self.assertEqual(rows, [(100.1, (7, 1, 3), ambiguous, 0),
                                        (101.2, (7, 1, -1), ambiguous, rc)])
        rows = list(summarize(sample(tx, *errors)))
        self.assertEqual([r[3] for r in rows], [0, -90, -71, -108])
        # A partial response on another mux cannot close this request.
        other = errors[0].replace('mux=1', 'mux=2')
        self.assertEqual(list(summarize(sample(tx, other)))[0][2], 'OPEN_IN_CAPTURE')

    def test_reused_id(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        rx = tx[:-1] + '1'
        ambiguous = 'AMBIGUOUS_OR_UNMATCHED'
        for second in (tx.replace('mux=1', 'mux=2'), tx.replace('bearer=3', 'bearer=4')):
            with self.subTest(second=second):
                rows = list(summarize(sample(tx, rx, second, second[:-1]+'1')))
                self.assertEqual([r[2] for r in rows], [ambiguous, ambiguous])
        error = tx.replace('result=0', 'result=-70')
        rows = list(summarize(sample(tx, rx, error)))
        self.assertEqual([r[2] for r in rows], ['LOCAL_ERROR', ambiguous])
        # A pre-allocation failure does not consume even a wrapped zero ID.
        tx = tx.replace('tx_id=7', 'tx_id=0')
        error = tx.replace('result=0', 'result=-12')
        rows = list(summarize(sample(error, tx, tx[:-1]+'1')))
        self.assertEqual([r[2] for r in rows], ['LOCAL_ERROR', 'REPLY'])

    def test_reply_clock(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        rx = tx[:-1] + '1'
        for t, expected in [('100.099', 'AMBIGUOUS_OR_UNMATCHED'),
                            ('100.100', 'REPLY'), ('100.101', 'REPLY')]:
            with self.subTest(t=t):
                rows = list(summarize(sample(rx.replace('100.100', t), tx)))
                self.assertEqual([r[2] for r in rows], [expected])

    def test_truncation(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        lines = sample(tx).splitlines(keepends=True)
        for end in range(len(lines)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                list(summarize(''.join(lines[:end])))
        result = subprocess.run(['python3', '-B', Path(__file__).with_name('query.py'), '/dev/null'],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'INCOMPLETE truncated\n')

    def test_ambiguous_rejections(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        early = 'T 100.010: tx_id=7 mux=1 bearer=3 result=-61 response=1'
        late = early.replace('100.010', '101.250')
        for replies in ((early,), (early, late), (late, late)):
            with self.subTest(replies=replies):
                rows = list(summarize(sample(tx, *replies)))
                self.assertEqual(rows, [(float(r.split()[1][:-1]), (7, 1, 3),
                                         'AMBIGUOUS_OR_UNMATCHED', -61) for r in replies])

    def test_query_producer_codes(self):
        tx = 'T 100.100: tx_id=7 mux=1 bearer=3 result=0 response=0'
        local = tx.replace('result=0', 'result=-70')
        for rx, allowed in ((0, {-70, 0}), (1, {-108, -71, -61, 0})):
            for code in (-4095, -110, -108, -90, -71, -70, -61, -12, -1, 0):
                event = tx.replace('result=0 response=0', f'result={code} response={rx}')
                with self.subTest(rx=rx, code=code):
                    if code in allowed:
                        self.assertTrue(list(summarize(sample(event))))
                    else:
                        # Even a valid preceding local failure must not leak a partial verdict.
                        with self.assertRaises(ValueError):
                            next(summarize(sample(local, event)))
