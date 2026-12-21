"""Compile the DISARM observer and replay wrapped MCU clocks without a device."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import m2_tick_reader as timing


class TickCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "cost"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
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
#include <cassert>
#include <initializer_list>
#include <cstdio>
#include "m2_tick_cost.h"
using namespace m2cost;
int main(){
    Trace trace{},gap{},bad{},none{};
    for (unsigned s=First;s<First+Count;s++){
        unsigned start=0xfffffff0u+(s-First)*10000u;
        unsigned check=start+(s==3700?5000:4000);
        unsigned age=s==3500?75000:s==3800?75001:74999;
        Row r{s,start,start+100,start+(s==3100?350:102),check,
            start+(s==3300?10000:s==3600?10001:s==3700?5200:4200),start+10000,
            s!=First,s==First?0:check-age,0,0};
        r.stats=r.finish-(s==3300?1:0);
        r.ready=r.finish+(s==4100?5800:1);
        assert(!trace.read(0));
        trace.record(r);
        if(s!=3200) gap.record(r);
        r.seen=r.source=0;
        auto flat=r; flat.end=start+102; flat.check=start+4000; flat.finish=flat.stats=flat.ready=start+4200; none.record(flat);
        if(s==3201)r.end=r.check+1;
        bad.record(r);
    }
    assert(!bad.read(0)&&!gap.read(0)&&trace.read(Words)==0);
    for(auto p:{&trace,&none}){
        assert(p->read(0)==Magic);
        for(unsigned i=0;i<Words;i++)printf("%u ",p->read(i));
    }
    trace.record({});
    assert(!trace.read(0));
}
""",
            )
            raw = list(map(int, subprocess.check_output([exe]).split()))
            cls.w = raw[:120]
            cls.none = raw[120:]

    def test_same_tick_and_equal_boundaries(self):
        data = timing.decode(self.w)
        self.assertEqual((data["late"], data["expired"], data["seen"]), (2, 2, 2003))
        rows = data["rows"]
        self.assertEqual(
            [rows[k]["seq"] for k in timing.SLOTS],
            [3100, 3700, 3600, 3600, 3600, 3800, 3300, 3500, 3300, 4100],
        )
        self.assertEqual(rows["diagnostic_us"]["diagnostic_us"], 250)
        self.assertEqual(rows["first_expired"]["old_age_us"], 75000)
        self.assertEqual(rows["first_late"]["slack_us"], 0)
        self.assertEqual(rows["slack_us"]["slack_us"], -1)
        self.assertIsNone(timing.decode(self.none)["rows"]["old_age_us"])
        self.assertEqual((data["no_sleep"], data["crossed"]), (1, 1))
        self.assertEqual(rows["remaining_us"]["remaining_us"], 0)
        self.assertEqual(rows["first_late"]["remaining_us"], 9999)
        self.assertFalse(data["hardware_clearance"])

    def test_unstable_or_impossible(self):
        for i, v in (
            (0, 0),
            (3, 100),
            (5, 1),
            (6, 0),
            (8, 0),
            (9, 0),
            (10, 0),
            (10 + 11 * 4 + 1, 0),
        ):
            data = self.w.copy()
            data[i] = v
            with self.subTest(i=i), self.assertRaises(ValueError):
                timing.decode(data)
        values = iter([self.w[:80], self.w[80:], self.none[:80], self.none[80:]])
        with self.assertRaisesRegex(ValueError, "unstable"):
            timing.read_spans(lambda *_: next(values))
        with self.assertRaisesRegex(ValueError, "M2C1"):
            timing.cross_check(
                timing.decode(self.none),
                {"rows": []},
                {"takes": [NS(tick=3000, start_us=1)]},
            )
        with self.assertRaisesRegex(ValueError, "M2I1"):
            timing.cross_check(
                timing.decode(self.w), {"rows": [NS(seq=3100, start=1)]}, {"takes": []}
            )
