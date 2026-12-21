import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_irq_pair import compare


def fixture():
    return (dict(capture="A", source="synthetic", hz=160000000, closed=True,
                 invalid=False, calls=2, ticks=[0, 16000, 32000, 48000]),
            dict(capture="A", source="synthetic", complete=True, lost=0,
                 calibration="fixture", rate_ppm=100, marker_error_ns=10,
                 markers_ns=[["start", 0], ["callback", 100000],
                             ["callback", 200000], ["end", 300000]]))


class PairTest(unittest.TestCase):
    def test_same_aggregate_can_hide_a_pause(self):
        b, o = fixture()
        b.update(calls=5, ticks=[0, 16000, 19200, 48000, 80000, 96000, 112000])
        o["markers_ns"] = [["start", 0], *[["callback", i * 1000]
                           for i in (100, 200, 300, 500, 600)], ["end", 700000]]
        r = compare(b, o)
        self.assertTrue(r["outside_bounds"])
        self.assertEqual([a["observer_minus_board_ns"] for a in r["adjacent"]],
                         [0, 80000, -80000, 0, 0, 0])
        b["ticks"][2] = 32000
        self.assertFalse(compare(b, o)["outside_bounds"])

    def test_repeat_and_catchup(self):
        b, o = fixture()
        self.assertFalse(compare(b, o)["outside_bounds"])
        b["ticks"] = [0, 16000, 16000, 48000]
        result = compare(b, o)
        self.assertEqual(result["repeated_callbacks"], 1)
        self.assertEqual([a["observer_minus_board_ns"] for a in result["adjacent"]],
                         [0, 100000, -100000])
        self.assertTrue(result["outside_bounds"])
        self.assertFalse(result["independent_stop_verified"])

    def test_exact_bound_and_accumulation(self):
        b, o = fixture()
        o["rate_ppm"] = 0
        for i, row in enumerate(o["markers_ns"]):
            row[1] += 10 * i
        report = compare(b, o)
        self.assertFalse(any(x["outside_bounds"] for x in report["adjacent"]))
        self.assertTrue(report["outside_bounds"])
        o["markers_ns"][-1][1] -= 10
        self.assertFalse(compare(b, o)["outside_bounds"])
        o["markers_ns"][-1][1] += 1
        self.assertTrue(compare(b, o)["outside_bounds"])

    def test_silent_and_frozen(self):
        b, o = fixture()
        o["markers_ns"] = [["start", 200], ["end", 10000200]]
        for cycles, bad in [(0, True), (1600000, False)]:
            r = compare(b | dict(calls=0, ticks=[0, cycles]), o)
            self.assertEqual(r["outside_bounds"], bad)
            self.assertEqual(r["adjacent"][0]["observer_ns"], 10000000)
            self.assertFalse(r["independent_stop_verified"])

    def test_reject_incomplete_inputs(self):
        b, o = fixture()
        for k, v in dict(closed=False, invalid=True, calls=257, ticks=[0, 2, 1, 3],
                         hz=160000000.0, source="external", capture="B").items():
            with self.assertRaises(ValueError):
                compare(b | {k: v}, o)
        for k, v in dict(complete=False, lost=1, marker_error_ns=False,
                         rate_ppm=-1, calibration="", markers_ns=[]).items():
            with self.assertRaises(ValueError):
                compare(b, o | {k: v})
        for event in [["end", 5], ["callback", 200000], ["callback", True]]:
            o["markers_ns"][1] = event
            with self.assertRaises(ValueError):
                compare(b, o)

    def test_cpp_capacity_closure_and_order(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "probe"
            subprocess.run(["c++", "-std=c++17", "-DM2_OFFLINE_REPLAY", "-Wall",
                            "-Werror", "-I", Path(__file__).parent,
                            "-x", "c++", "-", "-o", exe], check=True, text=True,
                           input=r"""
#include "m2_irq_gaps.h"
#include <cassert>
int main(){
  m2alarm::Window a, b, c;
  for (unsigned i=0;i<256;i++) a.record((1ULL<<32)+i);
  assert(!a.complete());
  b=a;
  b.record(1ULL<<33);
  b.gaps.close(1ULL<<34);
  assert(!b.complete() && b.gaps.calls==257);
  a.gaps.close(1ULL<<34);
  assert(a.complete() && a.ticks[255]==(1ULL<<32)+255);
  a.record(1ULL<<34);
  assert(!a.complete());
  c.record(10); c.record(9); c.gaps.close(11);
  assert(!c.complete());
}
""")
            subprocess.run([exe], check=True)
