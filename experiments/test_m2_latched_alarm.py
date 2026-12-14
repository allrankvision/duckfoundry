import json
from pathlib import Path
import unittest

from m2_latched_alarm import compare, duty


class LatchedAlarm(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent/'fixtures/m2-encoder/paired15.json'
        self.s = json.loads(path.read_text())['snapshot']

    def test_legacy_peer_comparison(self):
        self.s.update(valid=0, voltage=[1]*15)
        result = compare(self.s)
        m, = result['motors']
        self.assertIsNone(result['root_cause'])
        self.assertFalse(result['hardware_clearance'])
        self.assertTrue(m['paired_bit1'])
        self.assertEqual((m['motor'],m['peer_count'],m['delta_dV']), (24,14,0))
        self.assertEqual(m['lower_peer_ids'],[23])
        self.assertIsNone(m['pwm'])
        self.s['status'][9] = 255
        missing, = compare(self.s)['motors']
        for k in ('status','paired_bit1','voltage_dV','delta_dV','temp_C','lower_peer_ids'):
            self.assertIsNone(missing[k])

    def test_pwm_and_status_only(self):
        self.s.update(version=4,alarm_valid=512,previous_valid=0,
                      alarm_duty_raw=[1072]*15,previous_duty_raw=[18]*15)
        self.s['header'][9] = 0
        m, = compare(self.s)['motors']
        self.assertFalse(m['paired_bit1'])
        self.assertEqual(m['pwm'],dict(raw=1072,direction_bit=1,magnitude_pct=4.8))
        self.assertIsNone(m['previous_pwm'])
        self.assertIsNone(m['peer_median_dV'])
        self.s['previous_valid'] = 512
        self.assertEqual(compare(self.s)['motors'][0]['previous_pwm']['magnitude_pct'],1.8)
        for word in (-1, 1001, 2047, 65535, None):
            self.assertIsNone(duty(word))

    def test_inconsistent(self):
        for change in (dict(alarms=0),dict(alarm_mask=16),dict(last=0),dict(header=[2])):
            with self.assertRaises(ValueError):
                compare(dict(self.s,**change))

    def test_voltage_only_requires_all_replies_and_no_other_bits(self):
        self.s.update(alarm_mask=32767, header=[1]*15, status=[1]*15)
        report = compare(self.s)
        self.assertTrue(report['all_voltage_only'])
        self.assertIsNone(report['root_cause'])
        self.assertFalse(report['hardware_clearance'])
        self.assertTrue(all(r['paired_bit0'] for r in report['motors']))
        self.s['status'][9] = 255
        self.assertFalse(compare(self.s)['all_voltage_only'])
        self.s['status'][9] = 3
        self.assertFalse(compare(self.s)['all_voltage_only'])
        self.s['header'][9] = 3
        both = compare(self.s)
        self.assertFalse(both['all_voltage_only'])
        self.assertTrue(both['motors'][9]['paired_bit1'])
        self.assertTrue(both['motors'][9]['paired_bit0'])

    def test_unplugged_voltage_recovers_but_history_remains(self):
        path = Path(__file__).parent/'fixtures/m2-encoder/charger-event.json'
        event = json.loads(path.read_text())
        active, unplugged = event['active'], event['unplugged']
        self.assertEqual(len(event['motor_ids']), 15)
        self.assertTrue(all(v > limit for v,limit in zip(
            active['decivolts'], event['boot_max_dV'], strict=True)))
        for row in (active, unplugged, event['later']):
            self.assertEqual(row['last_header'], [1]*15)
            self.assertEqual(row['last_status'], [1]*15)
            self.assertEqual(row['latched_valid'], 32767)
            self.assertEqual(row['mismatch'], 0)
        self.assertTrue(all(75 <= v <= 86 for v in unplugged['decivolts']))
        self.assertEqual(unplugged['alarm_frames'], event['later']['alarm_frames'])
        self.assertFalse(event['stand_clearance'])
