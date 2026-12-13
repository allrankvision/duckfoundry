import unittest

from m2_boot_survey import decode, FIELDS, IDS, HOST, MCU


class BootSurvey(unittest.TestCase):
    def test_missing_status_cannot_look_healthy(self):
        row = b'\xff\x1f' + bytes(range(14))
        packet = b'DQB1' + row*15
        result = decode(packet)
        self.assertEqual(tuple(result), IDS)
        for fields in result.values():
            self.assertEqual(tuple(fields), FIELDS)
            self.assertIsNone(fields['status'])
            self.assertEqual(fields['temperature_c'], 12)
            self.assertEqual(fields['torque'], 0)

    def test_invalid_packets(self):
        for packet in [b'DQB1', bytes(244), b'DQB1'+bytes(241),
                       b'DQB1'+b'\xff'*240]:
            with self.assertRaises(ValueError):
                decode(packet)

    def test_cached_data_and_nonzero_status(self):
        ns = {}
        exec(HOST, ns)
        read = ns['boot_survey']
        self.assertIsNone(read()['packet'])
        packet = b'DQB1' + (b'\xff\x3f' + bytes(13) + b'\x02')*15
        ns['receive_boot_survey'](packet)
        ns['receive_boot_survey'](b'bad')
        self.assertTrue(read()['boot_only'])
        self.assertEqual(decode(bytes.fromhex(read()['packet']))[11]['status'], 2)
        self.assertIn('readServoByte', MCU)
        self.assertNotIn('setTorqueEnable', MCU)
