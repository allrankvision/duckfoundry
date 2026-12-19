import json
import unittest

from m2_alarm_frames import summarize_servo_alarms
from m2_alarm_history import analyze


class AlarmHistory(unittest.TestCase):
    def test_missing_reply_cannot_clear_or_retrigger(self):
        def row(seq, online, codes, **kw):
            return dict(event='servo_alarm_changed', seq=seq, time='test', mode='servo_debug',
                        torque_enabled=False, online=online, alarm_codes=codes, **kw)
        def check(middle):
            rows = [row(0xffffffff, 15, {'24':2}), middle, row(1, 15, {'24':2}), row(2,15,{})]
            return analyze(b'\n'.join(json.dumps(x).encode() for x in rows))
        for absent in (row(0,0,{}), row(0,14,{}), row(0,14,{},missing_ids=[24]),
                       row(0,14,{},missing_ids=[])):
            result = check(absent)
            self.assertEqual(result['bit1']['count'],1)
            self.assertEqual(result['bit1']['missing_next_reply'],1)
            self.assertEqual(result['transitions'][0]['clear_seq_delta'],3)
        present = check(row(0,14,{},missing_ids=[23]))
        self.assertEqual(present['bit1']['count'],2)
        self.assertEqual(present['bit1']['cleared_next_frame'],2)

    def test_per_motor_transitions(self):
        rows = [dict(event='servo_alarm_changed', alarm_codes=codes, time='test', mode='policy',
                     seq=i, torque_enabled=True, online=15) for i, codes in enumerate(
                         ({"13": 2}, {"13": 2, "31": 8}, {"31": 8}, {"13": 2}, {}))]
        data = b'\0\0' + b'\n'.join(json.dumps(r).encode() for r in rows)
        result = analyze(data)
        self.assertEqual(result['nul_padded_lines'], 1)
        self.assertEqual(result['bit1']['count'], 2)
        self.assertEqual(result['bit1']['powered_both_frames'], 1)
        rows.insert(-1, dict(event='monitor_started'))
        result = analyze(b'\n'.join(json.dumps(r).encode() for r in rows))
        self.assertEqual(result['bit1']['cleared_next_frame'], 0)

    def test_only_exact_unique_voltage_matches(self):
        sample = dict(kind='feedback', epoch=0, seq=31607, sample_us=316682436,
                      enabled=True, mask=1, targets=[97.05], angles=[97.14], servo_errors=[2])
        edge = dict(kind='edge_voltage', epoch=0, seq=31607, sample_us=316682436, volts=[8.0])

        def report(events):
            return summarize_servo_alarms(events, [13])['alarms'][0]['same_frame_voltage_v']

        self.assertEqual(report([sample, edge]), 8.0)
        self.assertEqual(report([edge, sample]), 8.0)
        for rows in ([], [edge, edge], [dict(edge, epoch=1)], [dict(edge, sample_us=0)],
                     [dict(edge, seq=31606)], [dict(edge, volts=[None])]):
            self.assertIsNone(report([sample, *rows]))
