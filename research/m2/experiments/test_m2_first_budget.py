"""Compile the staged control tail and page handler with synthetic MCU clocks."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_first_reader as reader
from m2_first_budget import stage
from test_m2_cycle_budget import BOOT, HEADER, POST, TAG, compile_page

FINAL = 183000


def build(root):
    post = POST.replace("int main(){", """int main(){
 unsigned target,arrival;
 assert(fread(&target,4,1,stdin)==1 && fread(&arrival,4,1,stdin)==1);""")
    post = post.replace("   /* exact scheduled tail */", """
   if(i==arrival)incident.refused=target;
   /* exact scheduled tail */""")
    post = post.replace(" auto good=", """
 if(arrival>183001)incident.refused=target;
 auto good=""")
    return compile_page(root, stage, reader.STAMP, post)


def run(exe, target, arrival, *, aggregate=False):
    offset, count = (reader.budget.OFFSET, 40) if aggregate else (reader.OFFSET, 20)
    header = HEADER.pack(b"M2P1", TAG, 109, offset, count)
    data = subprocess.check_output([exe], input=struct.pack("<II", target, arrival) + header,
                                   timeout=10)
    if len(data) != 192 or data[:32] != header or any(data[32+4*count:]):
        raise ValueError("J2 envelope")
    return list(struct.unpack_from(f"<{count}I", data, 32))


def correlate(words, aggregate, target):
    incident = dict(rows=[], first_refusal=target or None, final_tick=FINAL)
    attempts = []
    if target:
        # Send times are independent of whether the J2 ring still contains the row.
        base = 0xfffffff0 - 10000 + (target - 3000) * 10000
        if target > 157155:
            base += 10000  # Exactly one injected overrun moves the next deadline.
        check = base + (9950 if target == 157155 else 2910)
        attempts = [dict(reason=3, start_us=(check+20) & 0xffffffff,
                         returned_us=(check+120) & 0xffffffff)]
    return reader.joint(words, aggregate, BOOT, incident, dict(rows={}), dict(rows=[]),
                        dict(rows=[], refusal=target or None), dict(seq=target, attempts=attempts))


class FirstBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = build(Path(tmp.name))
        cls.aggregate = run(cls.exe, 0, 0, aggregate=True)

    def test_notice_boundary(self):
        for target in (3000, 3001, 157154, 157155, FINAL-1):
            for delay in range(12):
                with self.subTest(target=target, delay=delay):
                    words = run(self.exe, target, target+delay)
                    result = correlate(words, self.aggregate, target)
                    match = result["first_refusal"]
                    retained = min(FINAL, target+delay-2) - target < 8
                    self.assertEqual(match["ring"], "retained" if retained else "overwritten")
                    self.assertEqual("refusal_tick" in result, retained)
                    if retained:
                        self.assertEqual(result["refusal_tick"]["seq"], target)
                    if retained or target == 157155:
                        self.assertEqual(match["status"], "same_tick")
                        self.assertEqual(match["slack_us"], 0 if target == 157155 else 6100)
                    else:
                        self.assertEqual(match["status"], "not_retained")
                        self.assertNotIn("slack_us", match)
                    self.assertFalse(result["hardware_clearance"])

    def test_no_notice(self):
        result = correlate(run(self.exe, 0, 0), self.aggregate, 0)
        self.assertEqual(result["first_refusal"]["ring"], "no_refusal")
        self.assertNotIn("refusal_tick", result)

    def test_identity_and_cross_page(self):
        words = run(self.exe, 157155, 157156)
        for i in range(20):
            bad = words.copy()
            bad[i] ^= 1
            with self.subTest(i=i), self.assertRaises(ValueError):
                correlate(bad, self.aggregate, 157155)
        with self.assertRaises(ValueError):
            correlate(words[:19], self.aggregate, 157155)
        stale = run(self.exe, 157154, 157164)
        stale[10:] = words[10:]
        with self.assertRaises(ValueError):
            correlate(stale, self.aggregate, 157154)
