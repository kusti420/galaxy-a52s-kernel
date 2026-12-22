import unittest
from history import classify


class Windows(unittest.TestCase):
    def test_windows(self):
        target = b'rmnet_data0'
        def sample(i, tx=None, rx=0, queue=0):
            return (i, {k: (rx, i if tx is None else tx, 0, 0, 0, 0)
                        for k in (target,b'rmnet_ipa0')}, [queue])
        controls = [sample(i) for i in range(10,13)]
        for row, expected in [(sample(13),'TX_PROGRESS_NO_RX'),
                              (sample(18),'GAP'), (sample(13,0),'RESET'),
                              (sample(13,rx=1),'RX_IN_WALL_WINDOW'),
                              (sample(13,queue=3),'BACKLOG_OR_UNKNOWN'),
                              (sample(13,18),'TX_MISMATCH')]:
            self.assertEqual(classify(controls+[row],target,3),expected)


if __name__ == '__main__':
    unittest.main()
