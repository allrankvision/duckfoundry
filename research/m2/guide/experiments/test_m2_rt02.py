"""Regression tests for the second DISARM profile, run without any device."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from m2_rt_host import IdleClock
from m2_rt_probe import SEND, H, extend_reporting
from m2_rt_review import MAGIC, clock_slots, decode_rt, verify_late_samples


class ProfileTest(unittest.TestCase):
    def test_cpu(self):
        fb = NS(seq=4100)
        obj = IdleClock(None, extended=True)
        self.assertEqual(obj.profile, "rt02")
        obj.late(fb, 1, 1200000, 20000000, 6300000, 2100000, 4000000)
        for seq in (2999, 183000):
            obj.late(NS(seq=seq), 1, 0, 21000000, 4000000, 0, None)
        self.assertEqual(obj.late_total, 1)
        obj.boot_collect = [0, 300000, [700, 10, 10]]
        verify_late_samples(vars(obj))
        obj.late_total += 1
        with self.assertRaises(ValueError):
            verify_late_samples(vars(obj))
        obj.late_total -= 1
        obj.late_starts[0][3] = 1
        with self.assertRaises(ValueError):
            verify_late_samples(vars(obj))

    def test_spacing_is_observed_separately(self):
        slots = clock_slots(
            {"first": 1500, "last": 1501, "sends": 2, "skipped": 0},
            [
                NS(source=3000, mode=0, begin=1000000),
                NS(source=3002, mode=0, begin=14999999),
            ],
            1500,
            1502,
        )
        self.assertEqual(slots["missing"], 0)
        self.assertEqual(slots["tx_below_14ms"], 1)

    def test_versioned_bound(self):
        c = {"first_seq": 3000, "last_seq": 3010, "packets": 5, "notify_drops": 1}
        d = {"primary": 0, "other": 1, "first": None, "failures": {}}
        for i, k in [(2, "boot_survey"), (6, "pair"), (7, "raw")]:
            w = [0] * 142
            w[:15] = [MAGIC, 5, 5, 0, 0, 0, 0, 0, 0x40100, 0, 4100, 0, 1, 10, 10]
            d["first"] = {"seq": 3007, "channel": k, "reason": "capacity"}
            d["failures"] = {k: {"capacity": 1}}
            w[13 + 5 * i : 18 + 5 * i] = [1, 0, 3, 1, 0]
            w[126:130] = [3007, 0x03030400 | i, 64 << 16 | 20, 4000 << 16 | 263]
            for version in ("rt01", "unknown"):
                with self.assertRaises(ValueError):
                    decode_rt(w, c, d, profile=version)
            if i == 7:
                with self.assertRaises(ValueError):
                    decode_rt(w, c, d, profile="rt02")
            else:
                self.assertEqual(
                    decode_rt(w, c, d, profile="rt02")["final_events"][0]["tries"], 4
                )

    def test_native_extension(self):
        compiler = shutil.which(os.environ.get("CXX", "c++"))
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        send, h = extend_reporting(SEND, H.read_text())
        self.assertIn("channel==2 || channel==6", send)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "m2_rt.h").write_text(h)
            (path / "test.cpp").write_text("""#include <cstdint>
#include <cassert>
#include "m2_rt.h"
int main(){
  using namespace m2rt;
  for(unsigned r=1;r<=5;r++) for(unsigned i=1;i<=4;i++){
    assert(retry(r,false,i,4199,false,true,true)==(r==3 && i<4));
    assert(!retry(r,false,i,4200,false,true,true));
    assert(!retry(r,false,i,0,true,true,true));
    assert(!retry(r,false,i,0,false,false,true));
    assert(!retry(r,false,i,2700,false,true));
    assert(!retry(r,true,i,3400,false,true));
  }
}
""")
            exe = path / "test"
            subprocess.run(
                [
                    compiler,
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(path / "test.cpp"),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            subprocess.run([str(exe)], check=True)

    def test_order_preserved_but_old_source_expires(self):
        # Synthetic timeline, derived from the 3577 transition. Delay BOTH
        # successors, so no out-of-order adoption can explain the new fault.
        from m2_shadow_review import Receive, Send, analyze

        def sample(tick):
            return 700000 + 10000 * tick + {2: 57, 7: 44, 8: 35}.get(tick, 0)

        def outcome(delay):
            frames = []
            for i in range(14):
                cmd = (
                    0
                    if i < 2
                    else 1
                    if i < 7 + delay
                    else 2
                    if i < 8 + delay
                    else 3
                    if i < 11
                    else 4
                )
                first = [0, 2, 7 + delay, 8 + delay, 11][cmd]
                host_ns = 500000000 + i * 10000000
                frames.append(
                    Receive(
                        i + 100,
                        sample(i),
                        sample(i) - 500,
                        cmd,
                        sample(i) - sample(first),
                        sample(i) - sample(i - 1),
                        1200,
                        0xE1,
                        32767,
                        0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        host_ns,
                        host_ns + 2000,
                    )
                )
            tx = []
            for cmd, i in enumerate([-2, 0, 4, 6, 9, 11]):
                begin = 500000000 + i * 10000000 + 3000
                tx.append(Send(cmd, i + 100, sample(i), 0, 0, begin, begin + 50000))
            return analyze(frames, tx, [], 101, 110)

        original, delayed = outcome(0), outcome(1)
        self.assertEqual(original["blockers"], [])
        self.assertEqual(delayed["blockers"], ["observed_expiry"])
        self.assertEqual(delayed["echo_skips"], [])
        self.assertEqual(
            delayed["timing_us"]["mcu_previous_source_adjacent"]["p100"], 80035
        )
        self.assertLess(delayed["timing_us"]["mcu_current_source"]["p100"], 75000)
        self.assertEqual(sample(8) - sample(2), 59978)
