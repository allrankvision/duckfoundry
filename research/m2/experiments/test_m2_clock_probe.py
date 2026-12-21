import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_clock_probe as probe


class Alarm(unittest.TestCase):
    def test_tick_bounds(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / "boundary"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-Wall",
                    "-Werror",
                    "-I",
                    probe.HERE,
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    exe,
                ],
                text=True,
                check=True,
                input=r"""
#include "m2_alarm_plan.h"
#include <cassert>
using namespace m2alarm;
static_assert(plan(1,33,33)==-1 && plan(-1,0,1000)==-1);
static_assert(plan(1,0,20002)==-1 && plan(1,0,UINT64_MAX)==-1);
static_assert(plan(INT64_MAX-1,0,101)==-1);
static_assert(plan(INT64_MAX-2,0,101)==INT64_MAX-1);
static_assert(!pending(9,8,12) && !pending(9,9,-1));
int main(){
    for(unsigned i=1;i<=20001;i++){
        auto t=plan(777,UINT64_MAX-i,UINT64_MAX);
        if(i<=100){assert(t==-1);continue;}
        auto ticks=unsigned(t-777);
        assert(ticks*100<i && (ticks+1)*100>=i);
        assert(pending(777,t-1,t) && !pending(777,t,t));
    }
}
""",
            )
            subprocess.run([exe], check=True)

    def test_bad_windows(self):
        for spans in [[], [False], [0], [20002], [1.5]]:
            with self.assertRaises(ValueError):
                probe.audit(spans)

    @unittest.skipUnless(
        (probe.BOARD / "syms-static.ld").is_file() and probe.TOOLS.exists(),
        "local UNO Q EDK",
    )
    def test_local_edk(self):
        result = probe.audit([1, 99, 100, 101, 200, 3799, 20001])
        self.assertEqual(result["ceil_late"], 5)
        self.assertEqual(result["early_us"], [1, 100])
        self.assertTrue(result["iwdg"]["okay"])
        self.assertFalse(result["watchdog_config"])
        self.assertFalse(result["wwdg"]["okay"])
        for mode in ["static", "dynamic"]:
            self.assertEqual(result["timer"][mode], [])
            self.assertEqual(result["iwdg"][mode], ["__device_dts_ord_181"])
            for k in ["counter_matrix", "counter_servo"]:
                self.assertEqual(result[k][mode], [])
        self.assertFalse(result["independent_stop_verified"])

class CallbackGaps(unittest.TestCase):
    def test_observation_boundaries(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / "gaps"
            subprocess.run(
                ["c++", "-std=c++17", "-DM2_OFFLINE_REPLAY", "-Wall", "-Wextra",
                 "-Werror", "-I", probe.HERE, "-x", "c++", "-", "-o", exe],
                text=True, check=True, input=r"""
#include "m2_irq_gaps.h"
#include <cassert>
using m2alarm::Gaps;
int main() {
    Gaps silent;
    silent.close(1600000);
    assert(silent.closed && !silent.invalid && !silent.calls && silent.tail==1600000);
    silent.record(1600000);
    assert(silent.invalid);
    Gaps once;
    once.record(0);
    once.close(610240);
    assert(once.calls==1 && !once.longest && !once.repeated && once.tail==610240);
    once.close(610241);
    assert(once.invalid);
    Gaps sample;
    const uint64_t first=(1ULL<<32)-16000;
    sample.record(first);
    sample.record(first+16000);
    sample.record(first+16000);
    sample.record(first+16000+3819*160);
    sample.record(first+16000+3819*160+1);
    sample.close(first+16000+3819*160+100);
    assert(sample.calls==5 && sample.repeated==1 && !sample.invalid);
    assert(sample.first==first && sample.longest==3819*160);
    assert(sample.longestEnd==first+16000+3819*160 && sample.tail==99);
    Gaps reverse;
    reverse.record(100);
    reverse.record(99);
    reverse.close(200);
    assert(reverse.invalid);
    Gaps early;
    early.record(1);
    early.close(0);
    assert(early.invalid);
    Gaps full;
    full.calls=UINT32_MAX;
    full.record(1);
    assert(full.invalid && full.calls==UINT32_MAX);
}
""",
            )
            subprocess.run([exe], check=True)
