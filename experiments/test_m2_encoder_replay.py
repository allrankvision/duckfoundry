"""Offline regression against redacted HD-1910 traces. No device or SDK."""
import csv
from pathlib import Path
import unittest

from m2_alarm_history import analyze
from m2_alarm_frames import summarize_servo_alarms

FIXTURES = Path(__file__).parent / 'fixtures' / 'm2-encoder'


class EncoderReplay(unittest.TestCase):
    def test_bit1_transitions(self):
        stats = analyze((FIXTURES / 'events.jsonl').read_bytes())['bit1']
        self.assertEqual(stats['count'], 24)
        self.assertEqual(stats['motors'], 12)
        self.assertEqual(stats['valid_replies'], 24)
        self.assertEqual(stats['cleared_next_frame'], 23)
        self.assertEqual(stats['missing_next_reply'], 1)
        self.assertEqual(stats['individual_torque_unknown'], 1)
        self.assertEqual(stats['powered'], 23)
        self.assertEqual(stats['powered_both_frames'], 18)

    def test_fault_windows(self):
        with (FIXTURES / 'alarm-windows.csv').open() as source:
            data = list(csv.DictReader(source))
        for trial, motor, voltage, delay in [(11,31,7.9,8.775), (14,11,7.8,8.780)]:
            events = []
            rows = [r for r in data if int(r['trial']) == trial]
            self.assertEqual(len(rows), 61)
            for row in rows:
                self.assertEqual(int(row['servo_id']), motor)
                self.assertEqual(int(row['online_mask']), 32767)
                key = dict(epoch=0, seq=int(row['seq']), sample_us=int(row['relative_us']) % 2**32)
                events.append(dict(key, kind='feedback', enabled=row['torque_enabled']=='True',
                                   mask=1, angles=[float(row['angle_deg'])],
                                   targets=[float(row['target_deg'])], servo_errors=[int(row['alarm'])]))
                if row['same_frame_voltage_v']:
                    events.append(dict(key, kind='edge_voltage', volts=[float(row['same_frame_voltage_v'])]))
            alarm, = summarize_servo_alarms(events, [motor])['alarms']
            self.assertEqual(alarm['raw_code'], 2)
            self.assertEqual(alarm['same_frame_voltage_v'], voltage)
            self.assertAlmostEqual(alarm['first_off_delay_ms'], delay)
            self.assertEqual(alarm['first_off_seq'], alarm['seq'] + 1)
