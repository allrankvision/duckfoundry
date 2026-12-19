import json
from pathlib import Path
import struct
import unittest

from m2_boot_survey import IDS
from m2_status_survey import decode


class Paired(unittest.TestCase):
    def test_frame_alignment(self):
        raw = json.loads((Path(__file__).parent/'fixtures/m2-encoder/paired15.json').read_text())
        s = raw['snapshot']
        packet = struct.pack('<6I2H', *(s[k] for k in (
            'seq','complete','incomplete','alarms','mismatch','last','valid','alarm_mask')))
        packet += b''.join(bytes(s[k]) for k in (
            'header','status','alarm_voltage','alarm_temp','temp','voltage'))
        # MCU struct has two trailing alignment bytes.
        self.assertEqual(decode(packet + bytes(2)), s)
        i = IDS.index(raw['motor'])
        self.assertEqual(s['alarm_mask'], 1 << i)
        self.assertEqual((s['header'][i], s['status'][i]), (2, 2))
        self.assertEqual((s['alarm_voltage'][i], s['alarm_temp'][i]), (77, 28))
        a, b = raw['frames'][-2:]
        self.assertEqual((s['last'], a[0], b[0]), (5222, 5222, 5223))
        self.assertEqual((a[2], a[5], b[2], b[5], b[1]-a[1]), (True, 2, False, 0, 9269))

    def test_bad_packet(self):
        for packet in (bytes(3), bytes(119), bytes(121), bytes(25)+b'\x80'+bytes(94)):
            with self.assertRaises(ValueError):
                decode(packet)

    def test_missing_status(self):
        packet = bytearray(120)
        packet[43] = 255
        self.assertEqual(decode(packet)['status'][0], 255)

    def test_duty_pair_v2(self):
        alarm = [65535]*15
        alarm[9] = 1072
        previous = [65535]*15
        previous[9] = 18
        packet = bytes(118) + struct.pack('<33H', 512, *alarm, *previous, 512, 2)
        d = decode(packet)
        self.assertEqual(d['alarm_duty_raw'][9],1072)
        self.assertEqual(d['previous_duty_raw'][9],18)
        self.assertIsNone(d['alarm_duty_raw'][0])
        for invalid in (packet[:-1], packet[:-2]+bytes(2), packet[:118]+bytes([0,128])+packet[120:]):
            with self.assertRaises(ValueError):
                decode(invalid)
