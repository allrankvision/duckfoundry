import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_voltage_reader import OFFSET, WORDS, decode, read_frozen


class VoltageReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "span"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-I",
                    Path(__file__).parent,
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    exe,
                ],
                check=True,
                text=True,
                input=r"""
#include "m2_voltage_trace.h"
#include <cassert>
#include <cstdio>
using namespace m2voltage;
int main(){
    Trace t;
    for(unsigned s=First;s<First+Length;s++){
      Window w;
      w.observed=32767;
      for(auto& v:w.deciV)v=81;
      if(s==3100){w.observed-=1;w.deciV[0]=0;}
      if(s==3200){w.alarm=4;w.deciV[2]=74;w.outside=4;}
      if(s==3900){w.deciV[3]=90;w.outside=8;}
      assert(!t.read(0));
      t.record(s,w);
    }
    assert(t.read(Words)==0);
    for(unsigned i=0;i<Words;i++)printf("%u ",t.read(i));
}
""",
            )
            cls.words = list(map(int, subprocess.check_output([exe]).split()))

    def test_roundtrip(self):
        def pages(i, n):
            self.assertEqual((i, n), (OFFSET, WORDS))
            return self.words

        report = read_frozen(pages)
        self.assertFalse(report["hardware_clearance"])
        self.assertEqual(report["axes"][0]["count"], 2003)
        self.assertEqual(report["axes"][3]["high_at"], 3900)
        self.assertEqual(report["quality"]["count"], 2)
        self.assertEqual(report["excursion"]["first"], 3200)
        self.assertEqual(report["excursion"]["count"], 2)

    def test_bad_block(self):
        for raw in [self.words[1:], self.words[:-1], self.words + [0]]:
            with self.assertRaises(ValueError):
                decode(raw)
        for pos in (0, 1, 2, 3, 4, 5, 6, 7, 68, 69, 72, 77, 80, 84):
            raw = self.words.copy()
            raw[pos] = 2**32 - 1
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                decode(raw)
        for pos, value in [(7, 1999), (77, 3100), (77, 3201), (12, 3002)]:
            raw = self.words.copy()
            raw[pos] = value
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                decode(raw)
        data = iter((self.words, [0] * WORDS))
        with self.assertRaisesRegex(ValueError, "unstable"):
            read_frozen(lambda *_: next(data))
