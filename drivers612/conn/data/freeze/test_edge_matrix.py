"""Cross-check queue identity and timing across hexadecimal mq indices."""
import unittest
from test_freeze import capture, classify, DISABLE, MATCH

class QueueMatrix(unittest.TestCase):
    def test_matrix(self):
        for index in range(16):
            event = DISABLE.replace('txq=0', f'txq={index}')
            for major in ('0', '', '77'):
                args = dict(queued=True, handle=(major or '0')+':',
                            parent=f'{major}:{index+1:x}')
                with self.subTest(index=index, major=major):
                    self.assertEqual(classify(capture([event], **args)), MATCH)
                    self.assertEqual(classify(capture([event, event.replace('100.100','102.500')],
                                                      **args)), MATCH)
                    for onset in ('98.100', '100.740'):
                        self.assertNotEqual(classify(capture([event.replace('100.100',onset)],
                                                             **args)), MATCH)
                    for wrong in (f'88:{index+1:x}', f'{major}:{index+2:x}'):
                        self.assertNotEqual(classify(capture([event], **dict(args,parent=wrong))), MATCH)
