"""Offline comparison of idle requests. Preserve the post-start checks."""

import os
import subprocess
import tempfile
import unittest
from functools import partial
from pathlib import Path

from m2_seat_direction import (
    confirm_repeat_entry,
    early_pitch_vote_variant,
    flat_seat_clearance_variant,
    graded_pitch_variant,
    hip_roll_support_variant,
    hip_roll_taper_variant,
    late_pitch_variant,
    repeat_180ms_variant,
    seat_clearance_variant,
    smooth_repeat_variant,
)


class RepeatEntry(unittest.TestCase):
    def test_wrong_session(self):
        with self.assertRaises(ValueError):
            confirm_repeat_entry(b"other build")

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_confirmation(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        root = fw.parent.parent
        src = (fw / "m2_local_session.h").read_bytes()
        candidate = confirm_repeat_entry(src)
        old = "if(phase==Idle && stand && (state==Aligning || state==Settled)){"
        new = "if(phase==Idle && confirmRequest(stand,state,f)){"
        self.assertEqual(
            candidate[candidate.index("  void compute(") :].replace(new, old),
            src.decode()[src.decode().index("  void compute(") :],
        )
        self.compile_test(fw, root, candidate, repeat_180ms_variant, TEST)
        triple = confirm_repeat_entry(src, samples=3)
        self.assertEqual(triple, candidate.replace("matching>=2", "matching>=3"))
        self.compile_test(fw, root, triple, repeat_180ms_variant, TRIPLE)
        four = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes(), samples=4)
        self.assertEqual(four, triple.replace("matching>=3", "matching>=4"))
        self.compile_test(fw, root, four, smooth_repeat_variant, FOUR)
        for invalid in (1, True, 2.0, 5):
            with self.assertRaisesRegex(ValueError, "sample count"):
                confirm_repeat_entry(src, samples=invalid)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_late_ankle(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        src = (fw / "m2_local_cycle.h").read_bytes()
        marker = "      if(t>=prep+457*20000)phase=Holding;"
        self.assertEqual(
            late_pitch_variant(src).split(marker)[1],
            repeat_180ms_variant(src).split(marker)[1],
        )
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes())
        for ticks in (8, 10):
            variant = partial(late_pitch_variant, ticks=ticks)
            self.assertEqual(
                variant(src),
                late_pitch_variant(src).replace(
                    "rounded(8*curve(z))", f"rounded({ticks}*curve(z))"
                ),
            )
            self.compile_test(
                fw,
                fw.parent.parent,
                session,
                variant,
                ANKLE.replace("PEAK", str(ticks)),
            )
        for value in (True, 8.0, 0, 9, 11, 20):
            with self.assertRaisesRegex(ValueError, "amplitude"):
                late_pitch_variant(src, ticks=value)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_seat_clearance(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        src = (fw / "m2_local_cycle.h").read_bytes()
        text = seat_clearance_variant(src)
        before = late_pitch_variant(src, ticks=10)
        start = text.index("        if(!retreatAt && !rejected){", text.index("seatGoal(t,goal);"))
        end = text.index("\n        }", start) + len("\n        }")
        dwell = "\n      if(phase==Seated && !rejected && !relax && t-seatAt<300000)still=false;"
        self.assertEqual((text[:start-1] + text[end:]).replace(dwell, ""), before)
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes())
        self.compile_test(
            fw, fw.parent.parent, session, seat_clearance_variant,
            CLEARANCE.replace("OFFSET_BODY", text[start:end]),
        )

        gated = flat_seat_clearance_variant(src)
        begin = gated.index("      if(phase==Seated && p.fresh && !checkedSeat)")
        end = gated.index("      if(phase==Seated && p.fresh)trimSeat", begin)
        self.compile_test(
            fw, fw.parent.parent, session, flat_seat_clearance_variant,
            SEAT_GATE.replace("GATE_BODY", gated[begin:end]),
        )

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_hip_roll_support(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        source = (fw / "m2_local_cycle.h").read_bytes()
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes())
        self.assertEqual(hip_roll_support_variant(source), hip_roll_support_variant(source, ticks=3))
        for ticks in (2, 3, 4):
            variant = partial(hip_roll_support_variant, ticks=ticks)
            candidate = variant(source)
            delta = f"\n      goal[hip]+=rounded(weight*(i?-{ticks}:{ticks}));"
            self.assertEqual(candidate.count(delta), 1)
            self.assertEqual(candidate.replace(delta, ""), flat_seat_clearance_variant(source))
            self.compile_test(
                fw, fw.parent.parent, session, variant, HIP_ROLL.replace("BIAS", str(ticks))
            )
        for invalid in (True, 2.0, 1, 5, -3):
            with self.assertRaisesRegex(ValueError, "amplitude"):
                hip_roll_support_variant(source, ticks=invalid)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_independent_hip_taper(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        source = (fw / "m2_local_cycle.h").read_bytes()
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes())
        for ms in (1200, 1500, 1800, 2100, 2400):
            variant = partial(hip_roll_taper_variant, taper_ms=ms)
            call = next(line for line in variant(source).splitlines()
                        if "support(goal,1.-curve" in line)
            self.compile_test(
                fw, fw.parent.parent, session, variant,
                TAPER.replace("DESCENT", "c." + call.strip()).replace("MS", str(ms)),
            )
        for invalid in (True, 1.5, 1500.0, 0, 2500):
            with self.assertRaisesRegex(ValueError, "taper"):
                hip_roll_taper_variant(source, taper_ms=invalid)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_early_pitch_vote(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        source = (fw / "m2_local_cycle.h").read_bytes()
        self.assertEqual(
            early_pitch_vote_variant(source),
            hip_roll_taper_variant(source).replace("testPitch=liftPitch(e);",
                                                   "testPitch=liftPitch(e,.5);"),
        )
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes(), samples=3)
        self.compile_test(fw, fw.parent.parent, session, early_pitch_vote_variant, EARLY)
        quarter = partial(early_pitch_vote_variant, quarter_degree=True)
        self.assertEqual(
            quarter(source),
            hip_roll_taper_variant(source).replace("testPitch=liftPitch(e);",
                                                   "testPitch=liftPitch(e,.25);"),
        )
        self.compile_test(fw, fw.parent.parent, session, quarter, EARLY)

    def test_pitch_vote_requires_explicit_flag(self):
        for invalid in (0, 1, None, "false", .25):
            with self.assertRaises(TypeError):
                early_pitch_vote_variant(b"", quarter_degree=invalid)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_graded_pitch_trim(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes(), samples=3)
        self.compile_test(fw, fw.parent.parent, session, graded_pitch_variant, GRADED)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_close_repeat_reference(self):
        fw = Path(os.environ["M2_EXIT_POLICY"]).resolve().parent
        session = confirm_repeat_entry((fw / "m2_local_session.h").read_bytes(), samples=3)
        self.compile_test(fw, fw.parent.parent, session, smooth_repeat_variant, SMOOTH)

    def compile_test(self, fw, root, candidate, variant, test):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            (d / "session.h").write_text(candidate)
            cycle = variant((fw / "m2_local_cycle.h").read_bytes())
            (d / "m2_local_cycle.h").write_text(cycle)
            (d / "repeat.cpp").write_text(test)
            subprocess.run(
                [
                    os.environ.get("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    fw,
                    "-I",
                    root / "runs/m2-adaptive-20261218/powered/voltage01",
                    "-I",
                    root / "runs/m2-adaptive-20261217/mcu/observe01",
                    d / "repeat.cpp",
                    "-o",
                    d / "test",
                ],
                check=True,
            )
            subprocess.run([d / "test"], check=True)


TAPER = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include "session.h"
using namespace m2local;
int main(){
  Cycle c{};
  c.roll[0]=4;c.roll[1]=-2;c.hipPair=1;c.split=3;c.lean=2;
  int hold[14]={};
  c.support(hold,1.);
  assert(hold[1]==6 && hold[6]==-4);
  uint32_t lowerAt=0xffff0000u;
  for(unsigned dt=0;dt<=2500000;dt+=10000){
    uint32_t t=lowerAt+dt;
    int goal[14]={};
    DESCENT
    double w=1.-curve(clip(dt/1800000.,0,1));
    int extra=rounded(2*(1.-curve(clip(dt/(MS*1000.),0,1))));
    assert(goal[1]==rounded(4*w)+extra && goal[6]==rounded(-2*w)-extra);
    assert(goal[2]==rounded(w) && goal[7]==rounded(w));
    assert(goal[4]==rounded(w) && goal[9]==rounded(5*w));
  }
}
"""

HIP_ROLL = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include "session.h"
using namespace m2local;
int main(){
  Cycle c{};
  c.roll[0]=4;c.roll[1]=-2;c.hipPair=1;c.split=3;c.lean=2;
  for(int step=0;step<=100;step++){
    double w=step/100.;
    int goal[14]={};
    c.support(goal,w);
    assert(goal[1]==rounded(4*w)+rounded(BIAS*w));
    assert(goal[6]==rounded(-2*w)-rounded(BIAS*w));
    assert(goal[2]==rounded(w) && goal[7]==rounded(w));
    assert(goal[4]==rounded(w) && goal[9]==rounded(5*w));
    for(int j=0;j<14;j++)
      if(j!=1 && j!=2 && j!=4 && j!=6 && j!=7 && j!=9)assert(!goal[j]);
  }
}
"""

SEAT_GATE = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  for(int mode=0;mode<9;mode++){
    bool liftSeat=false,checkedSeat=false,rejected=mode==1,relax=mode==8;
    bool still=true;
    auto phase=Seated;
    struct {bool fresh;} p{false};
    struct {bool flat; double tilt[2],height[2];}
      feet{mode!=2,{mode==3?4.:5.,mode==4?2.:1.},{mode==5?72.:69.,71.}};
    const uint32_t seatAt=0xffffe000u;
    auto check=[&](uint32_t t){
      GATE_BODY
    };
    check(seatAt);
    assert(!checkedSeat && !liftSeat && still);
    p.fresh=true;
    check(seatAt+(mode==6?20001:20000));
    assert(checkedSeat && liftSeat==(mode==0 || mode>=7));
    assert(still==(!liftSeat || relax));
    feet={true,{5.,1.},{69.,71.}};
    rejected=false;
    still=true;
    check(seatAt+300000);
    assert(still && liftSeat==(mode==0 || mode>=7));
  }
}
"""

CLEARANCE = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  const uint32_t seatAt=0xffff0000u;
  for(bool rejected : {false,true})for(int retreatAt : {0,1})
    for(unsigned dt : {0u,150000u,300000u,3000000u}){
      uint32_t t=seatAt+dt;
      int goal[15]={};
      OFFSET_BODY
      int k=(rejected || retreatAt || !dt)?0:(dt==150000?3:6);
      assert(goal[3]==k && goal[8]==-k);
      assert(goal[2]==goal[4] && goal[7]==goal[9] && goal[2]==-goal[7]);
      assert(goal[2]==(k==6?-3:k==3?-2:0));
      for(int j : {0,1,5,6,10,11,12,13,14})assert(!goal[j]);
    }
}
"""

FOUR = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  for(State st : {Aligning,Settled}){
    Session s{};
    Frame f{};
    auto ask=[&](State state,bool requested=true,unsigned gap=10000){
      f.sample+=10000; f.imu+=gap;
      return s.confirmRequest(requested,state,f);
    };
    assert(ask(st));
    s.cycle.seatReleased=true;
    f.sample=f.imu=UINT32_MAX-25000;
    for(State bad : {Waiting,Moving,Outside,Stopped}){
      assert(!ask(st) && !ask(st) && !ask(st) && !ask(bad));
      assert(!ask(st) && !ask(st) && !ask(st) && ask(st));
    }
    assert(!ask(st) && !ask(st) && !ask(st) && !ask(st,false));
    assert(!ask(st) && !ask(st) && !ask(st) && !ask(st,true,0));
    assert(!ask(st) && !ask(st) && !ask(st,true,20001));
    State other=st==Aligning?Settled:Aligning;
    assert(!ask(st) && !ask(st) && !ask(other));
    assert(!ask(st) && !ask(st) && !ask(st) && ask(st));
  }
}
"""

TRIPLE = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  for(State st : {Aligning,Settled}){
    Session s{};
    Frame f{};
    auto ask=[&](State state,bool requested=true){
      f.sample+=10000; f.imu+=10000;
      return s.confirmRequest(requested,state,f);
    };
    assert(ask(st));
    s.cycle.seatReleased=true;
    for(State bad : {Waiting,Moving,Outside,Stopped,st==Settled?Aligning:Settled}){
      assert(!ask(st) && !ask(st) && !ask(bad));
      assert(!ask(st) && !ask(st) && ask(st));
    }
    assert(!ask(st) && !ask(st) && !ask(st,false));
    assert(!ask(st) && !ask(st) && ask(st));
    for(bool imu : {false,true}){
      for(unsigned gap : {0u,20000u,20001u}){
        assert(!ask(st) && !ask(st));
        f.sample+=imu?10000:gap; f.imu+=imu?gap:10000;
        assert(s.confirmRequest(true,st,f)==(gap==20000));
        assert(!ask(Waiting));
      }
    }
    f.sample=f.imu=UINT32_MAX-25000;
    assert(!ask(st) && !ask(st) && ask(st));
  }
}
"""

TEST = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  for(State st : {Aligning,Settled}){
    Session s{};
    Frame f{};
    auto ask=[&](State state,bool request=true){
      f.sample+=10000;f.imu+=10000;
      return s.confirmRequest(request,state,f);
    };
    assert(ask(st)); // Initial entry still uses the existing 700 ms assessment.
    s.cycle.seatReleased=true;
    for(State bad : {Moving,Waiting,Outside,Stopped}){
      assert(!ask(st));assert(!ask(bad));assert(!ask(st));assert(ask(st));
    }
    assert(!ask(st));assert(!ask(st,false));assert(!ask(st));assert(ask(st));
    assert(!ask(st));assert(!ask(st==Aligning?Settled:Aligning));
    assert(!ask(st));assert(ask(st));
    for(unsigned gap : {0u,10000u,20000u,20001u,UINT32_MAX}){
      for(bool imu : {false,true}){
        assert(!ask(st));
        f.sample+=imu?10000:gap;f.imu+=imu?gap:10000;
        bool eligible=gap>0 && gap<=20000;
        assert(s.confirmRequest(true,st,f)==eligible);
        assert(!ask(Waiting));
      }
    }
    f.sample=f.imu=UINT32_MAX-15000;
    assert(!ask(st));assert(ask(st)); // Adjacent across wrap.
  }
}
"""

SMOOTH = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include "session.h"
using namespace m2local;
int main(){
  Cycle c{};
  for(int j=0;j<14;++j)c.start[j]=motion[2006][j];
  c.settled=true;
  int changed=0;
  for(unsigned t=0;t<=9140000;t+=10000){
    int goal[14]={};
    c.returned=false;
    c.riseReference(t,goal);
    for(int j=0;j<14;++j)assert(goal[j]==motion[t/20000][j]);
    c.returned=true;
    assert(c.nearSeat());
    c.riseReference(t,goal);
    for(int j=0;j<14;++j){
      if(!t || t==9140000 || j>=10){
        assert(goal[j]==motion[t/20000][j]);
        continue;
      }
      unsigned elapsed=c.legTime(t),k=elapsed/20000;
      double w=(elapsed%20000)/20000.;
      auto ref=[j](int n){
        double v=motion[n][j];
        if(n>0 && n<457)v+=.25*(motion[n-1][j]+motion[n+1][j]-2*v);
        return v;
      };
      assert(goal[j]==rounded((1-w)*ref(k)+w*ref(k+1)));
      if(goal[j]!=motion[t/20000][j])++changed;
    }
  }
  assert(changed>0);
  c.start[3]+=100;
  assert(!c.nearSeat());
}
"""

GRADED = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include "session.h"
using namespace m2local;
int main(){
  Entry e{};
  e.count=Entry::N;
  e.head=3;
  auto point=[&](unsigned i)->Entry::Point& {
    return e.points[(e.head+Entry::N-1-i)%Entry::N];
  };
  for(unsigned i=0;i<e.count;++i){
    point(i).fresh=i%2 || i>=10;
    point(i).g={.1f,0,-1};
  }
  int prev=0;
  for(int i=-10;i<=60;++i){
    float x=float(i*.01*3.141592653589793/180);
    point(1).g={1,0,-1};
    point(3).g={-1,0,-1};
    point(5).g={sinf(x),0,-cosf(x)};
    point(7).g={1,0,-1};
    point(9).g={-1,0,-1};
    int value=Cycle::onsetTrim(e);
    assert(value>=prev && value<=20 && value-prev<=1);
    if(i<=0)assert(value==0);
    if(i==25)assert(value==10);
    if(i>=50)assert(value==20);
    prev=value;
  }
  point(9).fresh=false;
  assert(Cycle::onsetTrim(e)==0);
  point(9).fresh=true;
  point(9).g.x=NAN;
  assert(Cycle::onsetTrim(e)==0);
}
"""

EARLY = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include "session.h"
using namespace m2local;
int main(){
  for(unsigned mask=0;mask<32;++mask){
    Entry e{};
    unsigned votes=0;
    for(int i=0;i<5;++i){
      auto& p=e.points[e.head++];
      p.fresh=true;
      bool above=(mask>>i)&1;
      votes+=above;
      p.g=above?V{.013f,0,-.9999155f}:V{.007f,0,-.9999755f};
      ++e.count;
    }
    assert(!Cycle::liftPitch(e));
    assert(Cycle::liftPitch(e,.5)==(votes>=3));
    e.points[2].fresh=false;
    assert(!Cycle::liftPitch(e,.5));
    for(int i=0;i<5;++i){
      auto& p=e.points[i];
      p.fresh=true;
      p.g=((mask>>i)&1)?V{.005f,0,-.9999875f}:V{.004f,0,-.999992f};
    }
    assert(!Cycle::liftPitch(e,.5));
    assert(Cycle::liftPitch(e,.25)==(votes>=3));
    e.points[2].fresh=false;
    assert(!Cycle::liftPitch(e,.25));
  }
}
"""

ANKLE = r"""
#define M2_OFFLINE_REPLAY
#include <cassert>
#include <initializer_list>
#include "session.h"
using namespace m2local;
int main(){
  const unsigned first=prep+2000000, last=prep+4200000, end=prep+8100000;
  for(unsigned mask=0; mask<32; ++mask){
    Entry e{};
    unsigned votes=0;
    e.head=94;
    for(unsigned i=0;i<5;++i){
      bool above=(mask>>i)&1;
      votes+=above;
      for(int repeat=1;repeat>=0;--repeat){
        auto& a=e.points[e.head];
        a.fresh=!repeat;
        a.g=above?V{.060f,0,-.9982f}:V{.035f,0,-.999387f};
        e.head=(e.head+1)%Entry::N;
        ++e.count;
      }
    }
    assert(Cycle::liftPitch(e));
    assert(Cycle::liftPitch(e,3.)==(votes>=3));
    for(unsigned t: {first-1, first, last, last+1}){
      Cycle c{};
      assert(c.lateAnkle(t,e)==0);
      bool start=votes>=3 && t>=first && t<=last;
      assert(c.lateAt==(start?t:0));
      if(!start)continue;
      int prior=0;
      for(unsigned now=t;now<=end;now+=10000){
        int value=c.lateAnkle(now,e);
        assert(value>=0 && value<=PEAK && abs(prior-value)<=1);
        if(now>=t+500000 && now<=end-2000000)assert(value==PEAK);
        if(now==end)assert(!value);
        prior=value;
      }
      assert(!c.lateAnkle(end+1,e));
    }
    Cycle inhibited{};
    inhibited.testPitch=true;
    assert(!inhibited.lateAnkle(first,e) && !inhibited.lateAt);
    inhibited.testPitch=false;
    inhibited.returned=true;
    assert(!inhibited.lateAnkle(first,e) && !inhibited.lateAt);
    inhibited.returned=false;
    e.points[(e.head+Entry::N-1)%Entry::N].fresh=false;
    assert(!inhibited.lateAnkle(first,e) && !inhibited.lateAt);
  }
}
"""
