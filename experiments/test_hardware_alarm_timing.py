import json
from pathlib import Path
import unittest

from hardware_alarm_timing import between, timing


class AlarmTiming(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(source='a', epoch=0, seq=i, enabled=i < 2,
                          servo_errors=[2 if i == 1 else 0],
                          ns=t*1000000, sample_us=s*1000)
                     for i, (t,s) in enumerate([(0,0), (10,10), (190,111)])]
        self.report = dict(motor_ids=[24], sources=[dict(group='a')],
                           events=[dict(source='a', seq=1, motor=24, new_bits=2, code=2)])

    def test_times(self):
        event, = timing(self.rows, self.report)
        self.assertEqual(event['before']['receipt_ms'], 10)
        self.assertEqual(event['after']['receipt_ms'], 180)
        self.assertEqual(event['after']['sample_ms'], 101)
        self.assertIsNone(timing(self.rows[:2], self.report)[0]['after'])
        self.assertIsNone(timing(self.rows[1:], self.report)[0]['before'])

    def test_unpaired(self):
        a, b = self.rows[:2]
        for change in (dict(source='b'), dict(epoch=1), dict(seq=2), dict(ns=0)):
            self.assertIsNone(between(a, dict(b, **change)))
        self.assertEqual(between(dict(a, sample_us=2**32-1), b)['sample_ms'], 10.001)
        for rows in (self.rows*2, [a]):
            with self.assertRaises(ValueError):
                timing(rows, self.report)

    def test_public_archive(self):
        root = Path(__file__).resolve().parents[1]/'datasets/hardware'
        events = json.loads((root/'observations-v1.json').read_text())['events']
        windows = json.loads((root/'alarm-timing-v1.json').read_text())
        self.assertEqual(len(events), len(windows))
        for x in events:
            w, = [y for y in windows if (y['seq'], y['motor']) == (x['seq'], x['motor'])]
            self.assertEqual(w['after']['receipt_ms'], x['context']['host_gap_ms'])
            self.assertEqual(w['after']['sample_ms'], x['context']['next_off_ms'])
