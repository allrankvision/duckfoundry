import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_balance_clock import collect, summary
from m2_settling import ROOT


class Precision(unittest.TestCase):
    def test_unsigned_clock(self):
        source = """
#include "m2_balance_clock.h"
#include <cassert>
using m2clock::Observer;
int main(){
    for(unsigned p=0;p<1000;++p){
        for(unsigned dt=19999;dt<=20001;++dt){
            for(unsigned di=19999;di<=20001;++di){
                Observer observer;
                unsigned begin=0xfffff000u+p;
                auto first=observer.observe(begin,begin-5300);
                assert(!first.prior && !first.issues());
                auto r=observer.observe(begin+dt,begin-5300+di);
                assert(r.prior && r.control==dt && r.imu==di);
                assert(r.issues()==unsigned((dt>20000)+2*(di>20000)));
                observer=Observer{};
                assert(!observer.observe(begin,begin-20000).issues());
                assert(observer.observe(begin,begin-20000).issues()==3);
                assert(observer.observe(begin+2,begin-19999).issues()==4);
            }
        }
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "clock"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-Wall",
                    "-Werror",
                    "-I",
                    str(Path(__file__).parent),
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    str(exe),
                ],
                input=source,
                text=True,
                check=True,
            )
            subprocess.run([str(exe)], check=True)

    @unittest.skipUnless((ROOT / "evidence.sha256").exists(), "requires archived holds")
    def test_pinned_calls(self):
        rows = list(collect())
        stats = summary(rows)
        self.assertEqual(stats["baseline"], 6210)
        self.assertEqual(stats["baseline_clear"], 6210)
        self.assertEqual(stats["repeat"], 6013)
        self.assertEqual(stats["repeat_error"], 454)
        self.assertEqual(stats["repeat_extra"], 3402)
        self.assertEqual(stats["repeat_max_us"], 20638)
        for row in rows:
            if row["error"]:
                self.assertEqual((row["error"], row["output"]), (23, 0))
                self.assertTrue(row["mask"])
                self.assertEqual(max(row["dt"], row["di"]), 21)
            elif row["mask"]:
                self.assertEqual(row["output"], 1)
                self.assertLessEqual(max(row["dt"], row["di"]), 20)
        (example,) = [
            r for r in rows if r["branch"] and r["name"] == "yaw02" and r["seq"] == 8454
        ]
        self.assertEqual(
            (example["control"], example["imu"], example["mask"]), (20004, 19999, 1)
        )

    @unittest.skipUnless(
        (ROOT.parent / "m2-controller-20261218-charged/cycles.csv").exists(),
        "requires historical cycles",
    )
    def test_real_charge_windows(self):
        from m2_hold_history import history

        cycles = list(history())
        self.assertEqual([c[2] for c in cycles], [48, 0, 0, 153, 0, 0, 0])
        self.assertEqual(
            [c[4] >= 10000000 for c in cycles],
            [False, True, True, False, True, True, True],
        )
        self.assertEqual([len(c[-1]) for c in cycles], [27, 0, 0, 66, 0, 0, 0])
        self.assertTrue(all(c[6] == 0 for c in cycles))
        for *_, events in cycles:
            for _, control, imu, dt, di in events:
                self.assertGreater(max(control, imu), 20000)
                self.assertLessEqual(max(dt, di), 20)
