import os
import unittest
from pathlib import Path

import m2_seat_direction as direction


class Direction(unittest.TestCase):
    def test_release_is_not_enough(self):
        row = {
            "phase": "holding",
            "rejected": True,
            "completed": 0,
            "decision": 4,
            "hard": 0,
            "revoked": 1,
            "released": 2,
            "verified": 3,
            "tail": {
                "steady_seat_us": 3000000,
                "unpowered_us": 3000000,
                "off_violations": 0,
                "first_bad": None,
            },
        }
        self.assertTrue(direction.low_exit(row))
        for k, v in (("decision", 5), ("verified", 2), ("completed", 1), ("hard", 13)):
            self.assertFalse(direction.low_exit({**row, k: v}))
        for k, v in (
            ("unpowered_us", 2999999),
            ("steady_seat_us", 2999999),
            ("off_violations", 1),
            ("first_bad", {}),
        ):
            self.assertFalse(direction.low_exit({**row, "tail": {**row["tail"], k: v}}))
        row.update(phase=None, single_model_pass=True)
        self.assertFalse(direction.low_exit(row))
        row["completed"] = 1
        self.assertTrue(direction.low_exit(row))

    def test_pin(self):
        with self.assertRaises(ValueError):
            direction.variant(b"unknown")

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_only_change_compensation(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        out = direction.variant(src)
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", out)
        self.assertEqual(
            src.decode().split("void seatGoal")[0], out.split("void seatGoal")[0]
        )
        self.assertEqual(
            src.decode().split("void begin(")[1], out.split("void begin(")[1]
        )

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_guard_and_transfer_preserve_checks(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        with self.assertRaises(TypeError):
            direction.variant(src, one_tick_guard=1)
        guarded = direction.variant(src, one_tick_guard=True)
        self.assertEqual(
            guarded,
            direction.variant(src).replace(
                "start[3]>motion[2006][3] && start[8]<motion[2006][8]",
                "start[3]-motion[2006][3]>1 && motion[2006][8]-start[8]>1",
            ),
        )
        combined = direction.transfer_variant(src)
        self.assertIn("rounded(10*curve(fraction))", combined)
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", combined)
        self.assertEqual(
            guarded,
            combined[: combined.index("    // Keep the original trim")]
            + combined[combined.index("    trimFeet(t,f,feet,g,goal);") :],
        )

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_frozen_reference_keeps_motion_checks(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        transfer = direction.transfer_variant(src)
        frozen = direction.fixed_reference_variant(src)
        self.assertEqual(
            frozen.split("void enterSeat")[0], transfer.split("void enterSeat")[0]
        )
        self.assertEqual(
            frozen.split("void begin(")[1], transfer.split("void begin(")[1]
        )
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", frozen)
        self.assertIn("if(retreatAt)w=1.-w;", frozen)
        self.assertIn(".875*w*reference[j]", frozen)
        self.assertNotIn(
            "start[j]", frozen.split("void seatGoal")[1].split("void begin")[0]
        )
        with self.assertRaises(ValueError):
            direction.fixed_reference_variant(src + b" ")

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_retreat_cannot_reset_limits(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        fixed = direction.fixed_reference_variant(src)
        retreat = direction.retreat_variant(src)
        self.assertEqual(
            retreat.replace(
                """      // Check the hip residual only when the IMU sample advances.
      if(phase==Seated && p.fresh && !retreatAt && t-seatAt>=relaxUs+300000 &&
         abs(p.q[7]-out[7])>=3)retreatAt=t;
""",
                "",
            ),
            fixed,
        )
        self.assertIn("if(retreatAt)w=1.-w;", retreat)
        self.assertIn(
            "if(phase==Seated && adjustingSeat(t,still))still=false;", retreat
        )


class PitchAblation(unittest.TestCase):
    def test_reject_unpinned(self):
        with self.assertRaises(ValueError):
            direction.pitch_variant(b"unknown")

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_pitch_only_changes_rise_and_cycle_state(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        base = direction.transfer_variant(src)
        out = direction.pitch_variant(src)
        self.assertIn("defined(ARDUINO) || !defined(M2_OFFLINE_REPLAY)", out)
        self.assertEqual(out.count("testPitch=pitch>1."), 1)
        self.assertIn("t>=prep && !seenPitch", out)
        self.assertIn("goal[4]+=u; goal[9]-=u;", out)
        self.assertIn("int u=rounded(20*curve(z));", out)
        a = out.index("\n    if(t>=prep && !seenPitch)")
        b = out.index("\n  }", a)
        self.assertEqual(
            (out[:a] + out[b:]).replace("bool testPitch=false,seenPitch=false; ", ""),
            base,
        )

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_paired_roll_keeps_guards(self):
        src = (
            Path(os.environ["M2_EXIT_POLICY"])
            .with_name("m2_local_cycle.h")
            .read_bytes()
        )
        out = direction.hold_roll_variant(src)
        a = out.index("    if(testPitch && (phase==Holding")
        b = out.index("    goal[14]=start[14];", a)
        self.assertEqual(out[:a] + out[b:], direction.pitch_variant(src))
        self.assertIn("for(int j=1;j<=6;j+=5)", out[a:b])
        self.assertIn("rounded(-2*w)", out[a:b])
        self.assertIn("clip(goal[j]-motion[457][j]+delta,-17,17)", out[a:b])
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", out)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_vote_distinct_fresh_samples_in_ring(self):
        import subprocess
        import tempfile

        firmware = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        root = firmware.parent.parent
        header = direction.pitch_vote_variant(
            (firmware / "m2_local_cycle.h").read_bytes()
        )
        self.assertNotIn("testPitch=pitch>1.", header)
        self.assertIn("if(t>=prep && !seenPitch){testPitch=liftPitch(e);", header)
        self.assertEqual(
            header.split("      rise(t,f,feet,g,goal);")[1],
            direction.pitch_variant((firmware / "m2_local_cycle.h").read_bytes()).split(
                "      rise(t,f,feet,g,goal);"
            )[1],
        )
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            (p / "vote.h").write_text(header)
            (p / "vote.cpp").write_text(r"""
#define M2_OFFLINE_REPLAY
#include "vote.h"
#include <cassert>
using namespace m2local;
int main(){
  for(unsigned high=0;high<32;++high)for(unsigned repeat=0;repeat<32;++repeat){
    Entry e{};
    e.head=94;
    unsigned votes=0;
    for(unsigned i=0;i<5;++i){
      bool yes=(high>>i)&1;
      votes+=yes;
      for(int j=0;j<=int((repeat>>i)&1);++j){
        auto &p=e.points[e.head];
        p.g=V{yes?.035f:0.f,0.f,yes?-.999387f:-1.f};
        p.fresh=!j;
        p.imu=0xffffa000u+10000*i;
        e.head=(e.head+1)%Entry::N;
        ++e.count;
      }
      assert(Cycle::liftPitch(e)==(i==4 && votes>=3));
    }
    auto &p=e.points[e.head];
    p.g=V{0.f,0.f,-1.f};p.fresh=true;
    e.head=(e.head+1)%Entry::N;
    ++e.count;
    assert(Cycle::liftPitch(e)==(votes-(high&1)>=3));
  }
}
""")
            subprocess.run(
                [
                    os.environ.get("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    str(firmware),
                    "-I",
                    str(root / "runs/m2-adaptive-20261218/powered/voltage01"),
                    "-I",
                    str(root / "runs/m2-adaptive-20261217/mcu/observe01"),
                    str(p / "vote.cpp"),
                    "-o",
                    str(p / "vote"),
                ],
                check=True,
            )
            subprocess.run([str(p / "vote")], check=True)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_low_seat_trim_limits(self):
        import subprocess
        import tempfile

        firmware = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        root = firmware.parent.parent
        src = (firmware / "m2_local_cycle.h").read_bytes()
        header = direction.seat_split_variant(src)
        base = direction.pitch_vote_variant(src)
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", header)
        for start, end in (
            ("      if(!still)quiet=false;", "      if(phase==Seated)"),
            ("    goal[14]=start[14];", "} // namespace m2local"),
        ):
            self.assertEqual(
                header.split(start)[1].split(end)[0], base.split(start)[1].split(end)[0]
            )
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            (p / "seat.h").write_text(header)
            (p / "seat.cpp").write_text(r"""
#define M2_OFFLINE_REPLAY
#include "seat.h"
#include <cassert>
using namespace m2local;
int main(){
  // Rounded simulation input at six seconds, before any seat trim.
  Frame f{};
  V g{.0586236f,-.0114962f,-.998214f};
  float q[15]={-3.165f,-5.187f,88.44f,86.857f,-5.89f,
               2.462f,2.462f,-91.956f,-82.022f,7.033f};
  memcpy(f.q,q,sizeof q);
  Feet feet; feet.compute(g,f.q);
  assert(!feet.flat && feet.tilt[1]>6 && feet.tilt[1]<7);
  Cycle c{};
  c.seatAt=15000000;
  auto step=[&](uint32_t age,float speed=1){
    c.trimSeat(c.seatAt+age,f,feet,g,speed);
    return c.seatSplit;
  };
  assert(step(5999999)==0 && step(6000000,1.01f)==0);
  c.relax=true; assert(step(6000000)==0); c.relax=false;
  c.rejected=true; assert(step(6000000)==0); c.rejected=false;
  Feet saved=feet;
  feet.tilt[1]=6; assert(step(6000000)==0);
  feet.tilt[1]=8; assert(step(6000000)==0);
  feet=saved; feet.gap=3; assert(step(6000000)==0);
  feet=saved; feet.height[1]=85; assert(step(6000000)==0);
  feet=saved; feet.tilt[0]=4; assert(step(6000000)==0);
  feet=saved;
  for(int i=0;i<6;++i){
    assert(step(6000000+i*300000)==2*(i+1));
    assert(step(6299999+i*300000)==2*(i+1));
  }
  assert(step(8000000)==12 && !feet.flat && !c.quiet);
  c.seatSplit=-2; assert(step(8100000)==-2);
  c.begin(0,c.out,false,0);
  assert(c.seatSplit==0 && c.nextSeat==0);
}
""")
            subprocess.run(
                [
                    os.environ.get("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    str(firmware),
                    "-I",
                    str(root / "runs/m2-adaptive-20261218/powered/voltage01"),
                    "-I",
                    str(root / "runs/m2-adaptive-20261217/mcu/observe01"),
                    str(p / "seat.cpp"),
                    "-o",
                    str(p / "seat"),
                ],
                check=True,
            )
            subprocess.run([str(p / "seat")], check=True)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_close_seat_hip_profile(self):
        for fn, peak in (
            (direction.retimed_rise_variant, 200000),
            (direction.repeat_180ms_variant, 180000),
        ):
            with self.subTest(advance_us=peak):
                self.check_profile(fn, peak)

    def check_profile(self, fn, peak):
        import subprocess
        import tempfile

        firmware = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        root = firmware.parent.parent
        src = (firmware / "m2_local_cycle.h").read_bytes()
        original = direction.close_seat_variant(src)
        header = fn(src)
        # All corrections after the table lookup are still applied as before.
        marker = "    trimFeet(t,f,feet,g,goal);"
        self.assertEqual(header.split(marker)[1], original.split(marker)[1])
        self.assertIn("!defined(M2_OFFLINE_REPLAY)", header)
        # Protect the entire transition to stand, descent and final slew checks.
        start = "      if(t>=prep+457*20000)phase=Holding;"
        self.assertEqual(
            header.split(start)[1].replace("seatReleased=true;", ""),
            direction.seat_split_variant(src).split(start)[1],
        )
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            (p / "hips.h").write_text(header)
            (p / "hips.cpp").write_text(r"""
#define M2_OFFLINE_REPLAY
#include "hips.h"
#include <cassert>
using namespace m2local;
int main(){
  Cycle c{};
  for(int i=0;i<10;++i)c.start[i]=motion[2006][i];
  assert(!c.nearSeat() && c.seatHip(prep)==0);
  int16_t hold[15]{};
  memcpy(hold,c.start,sizeof hold);
  c.begin(0,hold,true,0);
  assert(!c.nearSeat());
  c.seatReleased=true;
  c.rejected=true;
  c.begin(0,hold,true,0);
  assert(!c.nearSeat());
  c.seatReleased=true;
  c.begin(0,hold,true,0);
  assert(c.nearSeat() && !c.seatReleased);
  for(int i=0;i<10;++i)for(int sign: {-1,1}){
    c.start[i]+=sign*56;
    assert(c.nearSeat() && c.seatHip(prep)==12);
    c.start[i]+=sign;
    assert(!c.nearSeat() && c.seatHip(prep)==0);
    c.start[i]=motion[2006][i];
  }
  // The clock applies only to leg references. Bound each 1 ms increment.
  unsigned previous=0;
  for(unsigned t=0;t<=9140000;t+=1000){
    unsigned tau=Cycle::legTime(t);
    if(t<=4000000 || t>=8140000)assert(tau==t);
    assert(tau>=t && tau-t<=ADVANCE_US);
    if(t)assert(tau-previous>=859 && tau-previous<=1151);
    previous=tau;
  }
  assert(Cycle::legTime(6000000)==6000000+ADVANCE_US);
  for(bool returned: {false,true}){
    c.returned=returned;
    int changes=0;
    for(unsigned k=0;k<=457;++k){
      for(unsigned dt: {0u,1u,5000u,10000u,15000u,19999u}){
        int goal[15]={};
        goal[14]=9876;
        c.riseReference(k*20000+dt,goal);
        assert(goal[14]==9876);
        for(int j=0;j<14;++j){
          const int a=motion[k][j];
          if(!returned || k==457 || j>=10){
            assert(goal[j]==a);
          }else{
            unsigned tau=Cycle::legTime(k*20000+dt);
            unsigned index=tau/20000, rem=tau%20000;
            assert(index<457);
            const int lo=motion[index][j], hi=motion[index+1][j];
            const double expected=((20000.-rem)*lo+rem*double(hi))/20000.;
            assert(fabs(goal[j]-expected)<=.50000001);
            assert(goal[j]>=fmin(lo,hi) && goal[j]<=fmax(lo,hi));
            if(dt==10000 && goal[j]!=a)++changes;
          }
        }
      }
    }
    assert((changes>0)==returned);
  }
  int last=0;
  for(uint32_t t=0;t<=prep+9140000;t+=10000){
    int h=c.seatHip(t);
    assert(h>=0 && h<=12 && abs(h-last)<=1);
    if(t<=prep-1200000 || t>=prep+7700000)assert(h==0);
    if(t>=prep && t<=prep+5900000)assert(h==12);
    if(t<=prep)assert(h>=last);
    else assert(h<=last);
    last=h;
  }
  c.settled=false;
  assert(c.seatHip(prep)==0);
  c.begin(0,hold,true,0);
  assert(!c.nearSeat());
}
""")
            subprocess.run(
                [
                    os.environ.get("CXX", "c++"),
                    "-std=c++17",
                    "-include",
                    "initializer_list",
                    "-I",
                    str(firmware),
                    "-I",
                    str(root / "runs/m2-adaptive-20261218/powered/voltage01"),
                    "-I",
                    str(root / "runs/m2-adaptive-20261217/mcu/observe01"),
                    f"-DADVANCE_US={peak}",
                    str(p / "hips.cpp"),
                    "-o",
                    str(p / "hips"),
                ],
                check=True,
            )
            subprocess.run([str(p / "hips")], check=True)
