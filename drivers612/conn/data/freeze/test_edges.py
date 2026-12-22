"""One regression per DFC attribution boundary."""
import unittest
from test_freeze import capture, classify, DISABLE, ENABLE, MATCH, RADIO

class Edges(unittest.TestCase):
    def test_incomplete(self):
        for part in ('root','77:1'):
            text = capture(target='active',ipa='active')
            bad = '\n'.join(l for l in text.splitlines()
                            if not l.startswith('Q rmnet_data0 '+part+' '))+'\n'
            with self.subTest(part=part), self.assertRaises(ValueError):
                classify(bad)

    def test_wrong_major(self):
        self.assertNotEqual(classify(capture(target='active',ipa='active',parent='88:1')), RADIO)

    def test_overlap(self):
        self.assertNotEqual(classify(capture([DISABLE.replace('100.100','99.000'),ENABLE],
                                            target='active',ipa='active')), RADIO)

    def test_duplicate(self):
        self.assertEqual(classify(capture([DISABLE,DISABLE.replace('100.100','102.500')],
                                          queued=True)), MATCH)

    def test_late(self):
        self.assertNotEqual(classify(capture([DISABLE.replace('100.100','100.740')],
                                             queued=True)), MATCH)

    def test_zero_major(self):
        self.assertEqual(classify(capture([DISABLE],queued=True,handle='0:',parent='0:1')), MATCH)

    def test_stale(self):
        self.assertNotEqual(classify(capture([DISABLE.replace('100.100','98.100')],
                                             queued=True)), MATCH)

if __name__ == '__main__':
    unittest.main()
