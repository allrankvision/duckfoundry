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
