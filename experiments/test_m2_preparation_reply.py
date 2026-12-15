"""Compile the exact receive-window fragment against synthetic bytes only."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_preparation_reply import BUS, decode_preparation_word

HEAD = r"""
#include <cstdint>
#include <cstdio>
static uint8_t servoParserFlag;
"""
BODY = r"""
static void setup(uint8_t words = 2) {
  preparationReplies = {};
  preparationReplies.watching = true;
  preparationReplies.address = 50;
  preparationReplies.id = 11;
  preparationReplies.count = words;
}
static void read(uint8_t code, uint8_t n=4, uint8_t a=8, uint8_t b=7,
                 uint8_t id=11, bool valid=true) {
  uint8_t raw[32] = {255,255,id,n,code,a,b};
  preparationReplies.capture(id,n,raw,valid);
}
static void report() { std::printf("%u\n", unsigned(preparationReplies.first)); }
int main() {
  setup(); read(0); read(0); report();
  setup(); read(2); read(0); read(4); report();
  setup(); read(0); read(2,2); report();
  setup(); read(2,4,50,2); read(0); report();
  setup(0); read(3,5,50); report();
  setup(); read(2,4,8,7,11,false); report();
  setup(); read(2,4,8,7,10); report();
  setup(); read(0,12); report();
  setup(); read(0); read(0,4,9,7); report();
  setup(); servoParserFlag=2; preparationReplies.incomplete(); report();
  setup(0); read(2,2); report();
  setup(0); read(0,2); report();
  setup(); preparationReplies.watching=false; read(2); report();
}
"""


class PreparationDiagnostics(unittest.TestCase):
    def test_parser_evidence_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "replies"
            subprocess.run(
                ["c++", "-std=c++17", "-x", "c++", "-", "-o", exe],
                input=HEAD + BUS + BODY,
                text=True,
                check=True,
            )
            raw = [int(x) for x in subprocess.check_output([exe]).splitlines()]
        self.assertEqual(len(raw), 13)
        self.assertEqual([raw[i] for i in (0, 11, 12)], [0, 0, 0])
        rows = [decode_preparation_word(v) for v in raw[1:11]]
        self.assertEqual(
            [r["defect"] for r in rows],
            [
                "nonzero_header",
                "nonzero_header",
                "possible_echo",
                "possible_echo",
                "checksum",
                "unexpected_id",
                "unexpected_shape",
                "conflicting_payload",
                "partial",
                "nonzero_header",
            ],
        )
        self.assertEqual([r["header"] for r in rows], [2, 2] + [None] * 7 + [2])
        self.assertTrue(
            all(not r["hardware_clearance"] and r["root_cause"] is None for r in rows)
        )

    def test_bad_length_and_untagged_values(self):
        row = decode_preparation_word(0x88320B01)
        self.assertEqual(row["invalid_length"], 1)
        self.assertEqual(row["address"], 50)
        self.assertIsNone(row["header"])
        for v in (
            0,
            True,
            None,
            -1,
            0x1180A,
            0x80000000,
            0x84320B00,
            0x89320B02,
            2**32,
        ):
            with self.assertRaises(ValueError):
                decode_preparation_word(v)
