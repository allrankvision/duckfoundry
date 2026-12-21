import json
import unittest
from m2_short_settings import DIAG, decode, review


class RegisterTest(unittest.TestCase):
    def test_archives(self):
        rows = review()['snapshots']
        self.assertEqual(len(rows), 5)
        for snapshot, goal in zip(rows, [308,308,0,308,308]):
            self.assertEqual(snapshot['axes'], [dict(mode33=4, protection28=308,
                                                     goal44=goal, speed46=0)] * 15)

    def test_reject(self):
        capture = json.loads((DIAG/'pre.json').read_bytes())['settings_capture']
        packets = list(map(bytes.fromhex, capture['packets']))
        for index, message in [(15,'header'), (16,'reply'), (22,'torque'),
                               (212,'torque'), (72,'digest')]:
            corrupt = bytearray(packets[0])
            corrupt[index] ^= 1
            with self.assertRaisesRegex(ValueError, message):
                decode([corrupt, *packets[1:]])
        with self.assertRaisesRegex(ValueError, 'count'):
            decode(packets[:-1])


if __name__ == '__main__':
    unittest.main()
