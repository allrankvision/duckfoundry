"""Host-only ablation on the reviewed return trajectory. No hardware build."""

from hashlib import sha256

from m2_exit_boundary import PINS
from m2_host_timing import change


def variant(source: bytes, *, one_tick_guard: bool = False) -> str:
    """Preserve adjustment time, retreat and hard limits even at zero offset."""
    if sha256(source).hexdigest() != PINS["m2_local_cycle.h"]:
        raise ValueError("wrong local cycle")
    if type(one_tick_guard) is not bool:
        raise TypeError("expected boolean guard")
    # An uncertain sign keeps the zero-offset trajectory for this cycle.
    predicate = (
        "start[3]-motion[2006][3]>1 && motion[2006][8]-start[8]>1"
        if one_tick_guard
        else "start[3]>motion[2006][3] && start[8]<motion[2006][8]"
    )
    correction = "goal[j]+=rounded(.75*w*(start[j]-motion[2006][j]));"
    return change(
        source.decode(),
        correction,
        """{
#if defined(ARDUINO) || !defined(M2_OFFLINE_REPLAY)
#error Direction comparison is simulation only
#endif
        // Mirrored knee pitch axes (13, 23), captured before rise.
        if("""
        + predicate
        + """)
          """
        + correction
        + """
      }""",
    )


def low_exit(row):
    """Report a verified interruption separately from a normal cycle."""
    tail = row["tail"]
    quiet = all(
        type(tail[k]) is int and tail[k] >= 3000000
        for k in ("steady_seat_us", "unpowered_us")
    )
    if not quiet or tail["off_violations"] != 0 or tail["first_bad"] is not None:
        return False
    if row["phase"] is None:
        return row["single_model_pass"] is True and row["completed"] == 1
    return (
        row["rejected"] is True
        and row["completed"] == 0
        and row["decision"] == 4
        and row["hard"] == 0
        and 0 < row["revoked"] < row["released"] < row["verified"]
    )


def transfer_variant(source: bytes) -> str:
    """Offline 10-tick mirrored hip offset, with the one-tick knee guard."""
    hook = "    trimFeet(t,f,feet,g,goal);"
    return change(
        variant(source, one_tick_guard=True),
        hook,
        """    // Keep the original trim, slew, tracking, tilt and timing checks.
    double fraction=clip(fmin((t-3000000.)/600000.,(5200000.-t)/1000000.),0.,1.);
    int extra=rounded(10*curve(fraction));
    goal[2]-=extra;goal[7]+=extra;
"""
        + hook,
    )


def fixed_reference_variant(source: bytes) -> str:
    """Offline sensitivity only. Replace captured offsets with one frozen pose.

    The diag02 trace (zero delay, no extra friction) supplied this one
    reference. Keep the transfer offset, bounded slew, retreat and quiet checks.
    Do not condition the simulated target on friction or contact ground truth.
    """
    text = transfer_variant(source)
    text = change(
        text,
        "relax=settled && distance*tick>2 && distance*tick<=5;",
        """// No captured start is applied in this experiment.
    relax=true;""",
    )
    return change(
        text,
        """        // Mirrored knee pitch axes (13, 23), captured before rise.
        if(start[3]-motion[2006][3]>1 && motion[2006][8]-start[8]>1)
          goal[j]+=rounded(.75*w*(start[j]-motion[2006][j]));""",
        """        static constexpr int reference[10]={15,25,55,29,-19,-10,-2,2,-44,47};
        goal[j]+=rounded(.875*w*reference[j]);""",
    )


def retreat_variant(source: bytes) -> str:
    """Model-only, one-way retreat on right hip residual. Never extend deadlines."""
    text = fixed_reference_variant(source)
    hook = "      if(phase==Seated && adjustingSeat(t,still))still=false;"
    return change(
        text,
        hook,
        """      // Check the hip residual only when the IMU sample advances.
      if(phase==Seated && p.fresh && !retreatAt && t-seatAt>=relaxUs+300000 &&
         abs(p.q[7]-out[7])>=3)retreatAt=t;
"""
        + hook,
    )


def pitch_variant(source: bytes) -> str:
    """Simulate a mirrored ankle bias gated once at lift by IMU pitch.

    Keep the existing host-only guard. No contact state, mesh identity,
    condition labels or later frames are available to the decision.
    """
    text = change(
        transfer_variant(source),
        "int lean=0",
        "bool testPitch=false,seenPitch=false; int lean=0",
    )
    hook = "goal[4]-=d; goal[9]+=d;"
    return change(
        text,
        hook,
        hook
        + """
    if(t>=prep && !seenPitch){testPitch=pitch>1.;seenPitch=true;}
    if(testPitch){
       double z=clip(fmin((double(t)-prep)/1500000.,(prep+8100000.-t)/2000000.),0.,1.);
       int u=rounded(20*curve(z));
       goal[4]+=u; goal[9]-=u;
    }""",
    )


def hold_roll_variant(source: bytes) -> str:
    """Offline test of a two-tick paired hip roll, with the original trim cap."""
    text = pitch_variant(source)
    hook = "    goal[14]=start[14];"
    return change(
        text,
        hook,
        """    if(testPitch && (phase==Holding || phase==Descending)){
      double w=phase==Holding?curve(clip((double(t)-prep-9140000.)/300000.,0,1)):
                              1.-curve(clip((t-lowerAt)/800000.,0,1));
      int delta=rounded(-2*w);
      for(int j=1;j<=6;j+=5){
        if(phase==Holding)
          goal[j]=motion[457][j]+int(clip(goal[j]-motion[457][j]+delta,-17,17));
        else
          goal[j]+=delta;
      }
    }
"""
        + hook,
    )


def pitch_vote_variant(source: bytes) -> str:
    """Use five distinct, already validated gravity samples at lift (model only)."""
    text = change(
        pitch_variant(source),
        "    if(t>=prep && !seenPitch){testPitch=pitch>1.;seenPitch=true;}\n",
        "",
    )
    hook = "  unsigned update(Phase &phase,const Frame& f,const Entry& e,bool lower,uint32_t age,uint32_t dt){"
    text = change(
        text,
        hook,
        """  // Entry rejects a second consecutive repeat and IMU gaps >=25 ms.
  // A ten-point suffix therefore covers five fresh readings, even at wrap.
  static bool liftPitch(const Entry& e){
    unsigned seen=0,above=0;
    for(unsigned i=0;i<e.count && i<10 && seen<5;++i){
      const auto& point=e.back(i);
      if(!point.fresh)continue;
      ++seen;
      if(atan2(double(point.g.x),-point.g.z)*57.29577951308232>1.)++above;
    }
    return seen==5 && above>=3;
  }
"""
        + hook,
    )
    call = "      rise(t,f,feet,g,goal);"
    return change(
        text,
        call,
        "      if(t>=prep && !seenPitch){testPitch=liftPitch(e);seenPitch=true;}\n"
        + call,
    )


def seat_split_variant(source: bytes) -> str:
    """Offline paired ankle trim for a persistent right-foot tilt at low seat.

    Keep the normal return path for at least six seconds. A trim can only
    start on a frame that independently fails flatness. Never credit the
    predicted pose for dwell. The original timeout and slew limits apply.
    """
    text = change(
        pitch_vote_variant(source),
        "  Stabilizer balance;",
        """  int seatSplit=0;
  uint32_t nextSeat=0;
  Stabilizer balance;
  void trimSeat(uint32_t t,const Frame& f,const Feet& feet,V g,float speed){
    if(relax || rejected || t-seatAt<6000000 || t<nextSeat || abs(seatSplit)>=12)return;
    if(!(feet.tilt[0]<4 && feet.tilt[1]>6 && feet.tilt[1]<8 &&
         feet.gap<3 && speed<=1 && fabsf(feet.height[0]-70.9f)<10 &&
         fabsf(feet.height[1]-70.9f)<10))return;
    float q[15]; memcpy(q,f.q,sizeof q);
    // Mirrored ankles. Never reverse direction or chase a moving estimate.
    for(int d=-2;d<=2;d+=4){
      if(seatSplit*d<0)continue;
      q[4]=f.q[4]+d*tick;
      q[9]=f.q[9]+d*tick;
      Feet trial;trial.compute(g,q);
      if(trial.tilt[1]+.02f<feet.tilt[1] && trial.tilt[0]<4 && trial.gap<3){
        seatSplit+=d;
        nextSeat=t+300000;
        break;
      }
    }
  }""",
    )
    hook = "      if(phase==Seated && adjustingSeat(t,still))still=false;"
    text = change(
        text,
        hook,
        hook + "\n      if(phase==Seated && p.fresh)trimSeat(t,f,feet,g,w.norm());",
    )
    return change(
        text,
        "      if(phase==Seated)seatGoal(t,goal);",
        """      if(phase==Seated){
        seatGoal(t,goal);
        goal[4]+=seatSplit;
        goal[9]+=seatSplit;
      }""",
    )


def close_seat_variant(source: bytes) -> str:
    """Offline hip trajectory for a flat capture near the final seat.

    Require a previous successful seated release decision in the same session.
    The new capture must independently meet the normal entry requirements.
    Never select from simulator contacts, the solver, or the cycle number.
    """
    text = seat_split_variant(source)
    text = change(
        text,
        "    *this=Cycle{};",
        """    const bool priorSeat=seatReleased && !rejected;
    *this=Cycle{};
    returned=priorSeat;""",
    )
    text = change(
        text,
        "else if(dwell>=3000000){phase=Releasing;return 0;}",
        "else if(dwell>=3000000){seatReleased=true;phase=Releasing;return 0;}",
    )
    hook = "  void rise(uint32_t t,const Frame& f,const Feet& feet,V g,int* goal){"
    text = change(
        text,
        hook,
        """  bool returned=false,seatReleased=false;
  bool nearSeat() const {
    if(!returned || !settled)return false;
    for(int j=0;j<10;++j)
      if(abs(start[j]-motion[2006][j])*tick>5)return false;
    return true;
  }
  int seatHip(uint32_t t) const {
    if(!nearSeat())return 0;
    double z=clip(fmin((double(t)-prep+1200000)/1200000.,
                       (prep+7700000.-t)/1800000.),0.,1.);
    return rounded(12*curve(z));
  }
"""
        + hook,
    )
    text = change(
        text,
        "int ext=rounded(16*u*u*(3-2*u));",
        "int ext=rounded((nearSeat()?8:16)*u*u*(3-2*u));",
    )
    call = "      rise(t,f,feet,g,goal);"
    return change(
        text,
        call,
        call
        + """
      const int hip=seatHip(t);
      goal[2]+=hip;
      goal[7]-=hip;""",
    )


def interpolated_rise_variant(source: bytes) -> str:
    """Offline repeat rise. Interpolate leg references on the existing clock.

    Both endpoints come from the immutable skill, never future observations.
    Keep the head, trims, feedback, release and independent checks unchanged.
    """
    text = close_seat_variant(source)
    hook = "  void rise(uint32_t t,const Frame& f,const Feet& feet,V g,int* goal){"
    text = change(
        text,
        hook,
        """  void riseReference(uint32_t elapsed,int* goal) const {
    unsigned k=elapsed/20000;
    for(int j=0;j<14;++j)goal[j]=motion[k<457?k:457][j];
    if(k>=457 || !nearSeat())return;
    double w=double(elapsed%20000)/20000;
    for(int j=0;j<10;++j)
      goal[j]=rounded(motion[k][j]+w*(motion[k+1][j]-motion[k][j]));
  }
"""
        + hook,
    )
    return change(
        text,
        """      unsigned k=(t-prep)/20000;
      for(int j=0;j<14;++j)goal[j]=motion[k<457?k:457][j];""",
        "      riseReference(t-prep,goal);",
    )


def retimed_rise_variant(source: bytes) -> str:
    """Model-only redistribution of the repeat leg reference over the same rise.

    Advance by up to 200 ms through the slower middle segment, then reduce
    reference speed during hip withdrawal. Do not retime sensors, watchdogs,
    compensation, or phase transitions. Rejoin before the early-return check.
    """
    text = interpolated_rise_variant(source)
    hook = "  void riseReference(uint32_t elapsed,int* goal) const {"
    text = change(
        text,
        hook,
        """  static uint32_t legTime(uint32_t elapsed){
    if(elapsed<=4000000 || elapsed>=8140000)return elapsed;
    double u=fmin((elapsed-4000000.)/2000000.,(8140000.-elapsed)/2140000.);
    return elapsed+rounded(200000*curve(u));
  }
"""
        + hook,
    )
    marker = "    double w=double(elapsed%20000)/20000;"
    return change(
        text,
        marker,
        """    elapsed=legTime(elapsed);
    k=elapsed/20000;
"""
        + marker,
    )


def repeat_180ms_variant(source: bytes) -> str:
    """Model-only comparison. Preserve the original 200 ms counterexample."""
    return change(
        retimed_rise_variant(source),
        "return elapsed+rounded(200000*curve(u));",
        "return elapsed+rounded(180000*curve(u));",
    )


def confirm_repeat_entry(source: bytes, *, samples: int = 2) -> str:
    """Offline only. Require two, three or four matching requests after release.

    Only delay the transition out of idle. Never mask a fault after starting
    or carry an old request across a sampling gap, withdrawal or state change.
    """
    if sha256(source).hexdigest() != PINS["m2_local_session.h"]:
        raise ValueError("wrong local session")
    if type(samples) is not int or samples not in (2, 3, 4):
        raise ValueError("invalid repeat sample count")
    text = change(
        source.decode(),
        "  bool holdOnly=false;",
        """#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
  bool holdOnly=false;
  unsigned matching=0;
  State previousEntry=Waiting;
  uint32_t requestSample=0,requestImu=0;
  bool confirmRequest(bool stand,State state,const Frame& f){
    if(!stand || (state!=Aligning && state!=Settled)){
      matching=0;
      previousEntry=Waiting;
      return false;
    }
    bool first=!cycle.seatReleased;
    bool adjacent=previousEntry==state && f.sample-requestSample>0 &&
        f.sample-requestSample<=20000 && f.imu-requestImu>0 &&
        f.imu-requestImu<=20000;
    matching=adjacent?matching+1:1;
    bool ready=first || matching>=REPEAT_SAMPLES;
    if(ready)matching=0;
    previousEntry=ready?Waiting:state;
    requestSample=f.sample;
    requestImu=f.imu;
    return ready;
  }""".replace("REPEAT_SAMPLES", str(samples)),
    )
    return change(
        text,
        "if(phase==Idle && stand && (state==Aligning || state==Settled)){",
        "if(phase==Idle && confirmRequest(stand,state,f)){",
    )


def late_pitch_variant(source: bytes, *, ticks: int = 8) -> str:
    """Model only. Reassess a missed forward lean once during the first lift.

    Use the existing five-fresh-sample majority. Never combine the two ankle
    offsets. Fade before the pre-existing high-stance support checks begin.
    """
    if type(ticks) is not int or ticks not in (8, 10):
        raise ValueError("unreviewed ankle amplitude")
    text = change(
        repeat_180ms_variant(source),
        "static bool liftPitch(const Entry& e){",
        "static bool liftPitch(const Entry& e,double threshold=1.){",
    )
    text = change(text, "57.29577951308232>1.", "57.29577951308232>threshold")
    hook = "  static uint32_t legTime(uint32_t elapsed){"
    text = change(
        text,
        hook,
        """  uint32_t lateAt=0;
  int lateAnkle(uint32_t t,const Entry& e){
    if(returned || testPitch || t<prep+2000000 || t>=prep+8100000)return 0;
    if(!lateAt && t<=prep+4200000 && e.count && e.back(0).fresh && liftPitch(e,3.))
      lateAt=t;
    if(!lateAt || t<lateAt)return 0;
    double z=clip(fmin((t-lateAt)/500000.,(prep+8100000.-t)/2000000.),0.,1.);
    return rounded(ANKLE_TRIM*curve(z));
  }
""".replace("ANKLE_TRIM", str(ticks))
        + hook,
    )
    call = "      rise(t,f,feet,g,goal);"
    return change(
        text,
        call,
        call + """
      const int ankle=lateAnkle(t,e);
      goal[4]+=ankle;
      goal[9]-=ankle;""",
    )


def seat_clearance_variant(source: bytes) -> str:
    """Host-only seat endpoint comparison, including captured-pose returns.

    The captured adjustment already suppresses dwell for 1.2 s. Suppress
    dwell for the new ramp on ordinary returns too. Keep the original
    rejection, retreat, slew, tracking and deadline checks.
    """
    text = late_pitch_variant(source, ticks=10)
    dwell = "      if(phase==Seated && adjustingSeat(t,still))still=false;"
    text = change(
        text,
        dwell,
        dwell + "\n      if(phase==Seated && !rejected && !relax && t-seatAt<300000)still=false;",
    )
    hook = "        seatGoal(t,goal);"
    return change(
        text,
        hook,
        hook + """
        if(!retreatAt && !rejected){
          double gain=curve(clip(double(t-seatAt)/300000.,0.,1.));
          const int offset[]={-3,6,-3};
          for(int j=0;j<3;++j){
            int bias=rounded(offset[j]*gain);
            goal[j+2]+=bias;
            goal[j+7]-=bias;
          }
        }""",
    )


def flat_seat_clearance_variant(source: bytes) -> str:
    """Test a one-shot seat correction using only measured foot estimates.

    Keep the original trajectory if the first fresh sample is late or feet
    are not flat. The observed asymmetry is a hypothesis, not calibration.
    """
    text = change(
        seat_clearance_variant(source),
        "  int seatSplit=0;",
        "  bool liftSeat=false,checkedSeat=false;\n  int seatSplit=0;",
    )
    text = change(
        text,
        "      if(phase==Seated && !rejected && !relax && t-seatAt<300000)still=false;",
        """      if(phase==Seated && p.fresh && !checkedSeat){
        checkedSeat=true;
        liftSeat=t-seatAt<=20000 && !rejected && feet.flat &&
            feet.tilt[0]>4 && feet.tilt[1]<2 && feet.height[0]<feet.height[1];
      }
      if(phase==Seated && liftSeat && !relax && t-seatAt<300000)still=false;""",
    )
    return change(
        text,
        "        if(!retreatAt && !rejected){",
        "        if(liftSeat && !retreatAt && !rejected){",
    )


def hip_roll_support_variant(source: bytes, *, ticks: int = 3) -> str:
    """Offline comparison of a constant mirrored hip roll bias.

    Reuse the support window, including its descent taper. The stabilizer
    evaluates the combined correction. No simulator observations enter it.
    """
    if type(ticks) is not int or ticks not in (2, 3, 4):
        raise ValueError("unsupported hip roll amplitude")
    hook = "      goal[foot]+=rounded(weight*(split+(i?lean:-lean)));"
    return change(
        flat_seat_clearance_variant(source),
        hook,
        hook + f"\n      goal[hip]+=rounded(weight*(i?-{ticks}:{ticks}));",
    )


def hip_roll_taper_variant(source: bytes, *, taper_ms: int = 1500) -> str:
    """Offline only. Change the descent taper of the added two ticks alone."""
    if type(taper_ms) is not int or taper_ms not in (1200, 1500, 1800, 2100, 2400):
        raise ValueError("unsupported hip roll taper")
    text = change(
        hip_roll_support_variant(source, ticks=2),
        "void support(int* goal,double weight){",
        "void support(int* goal,double weight,double hipWeight=1.){",
    )
    text = change(
        text,
        "      goal[hip]+=rounded(weight*(i?-2:2));",
        "      goal[hip]+=rounded(hipWeight*(i?-2:2));",
    )
    return change(
        text,
        "      support(goal,1.-curve(clip((t-lowerAt)/1800000.,0,1)));",
        "      support(goal,1.-curve(clip((t-lowerAt)/1800000.,0,1)),"
        f"1.-curve(clip((t-lowerAt)/{1000*taper_ms}.,0,1)));",
    )


def early_pitch_vote_variant(source: bytes, *, quarter_degree: bool = False) -> str:
    """Model-only comparison of half- and quarter-degree onset votes.

    Change only the onset vote, including repeat lifts. Retain the five
    fresh measurements, later correction check and all protection limits.
    """
    if type(quarter_degree) is not bool:
        raise TypeError("expected boolean quarter_degree")
    threshold = ".25" if quarter_degree else ".5"
    return change(
        hip_roll_taper_variant(source),
        "testPitch=liftPitch(e);",
        f"testPitch=liftPitch(e,{threshold});",
    )


def graded_pitch_variant(source: bytes) -> str:
    """Offline lift comparison. Scale the onset trim by the median pitch.

    Use the same ten-slot suffix as the majority vote. Quantize once before
    choosing the early or late path so a zero-tick trim cannot mask recovery.
    """
    text = early_pitch_vote_variant(source, quarter_degree=True)
    hook = "  static bool liftPitch(const Entry& e,double threshold=1.){"
    text = change(
        text,
        hook,
        """  int onsetTicks=0;
  static int onsetTrim(const Entry& e){
    double pitch[5];
    unsigned seen=0;
    for(unsigned i=0;i<e.count && i<10 && seen<5;++i){
      const auto& point=e.back(i);
      if(!point.fresh)continue;
      const double v=atan2(double(point.g.x),-point.g.z)*57.29577951308232;
      if(!isfinite(v))return 0;
      unsigned j=seen++;
      while(j && pitch[j-1]>v){pitch[j]=pitch[j-1];--j;}
      pitch[j]=v;
    }
    if(seen<5)return 0;
    return rounded(20*curve(clip(pitch[2]/.5,0.,1.)));
  }
""" + hook,
    )
    text = change(text, "testPitch=liftPitch(e,.25);",
                  "onsetTicks=onsetTrim(e);testPitch=onsetTicks>0;")
    return change(text, "int u=rounded(20*curve(z));",
                  "int u=rounded(onsetTicks*curve(z));")


def smooth_repeat_variant(source: bytes) -> str:
    """Model only. Smooth adjacent archived poses for a close seated repeat.

    Omit the extra preparation extension in that case only. Keep both
    endpoints, the first lift, the head, live feedback and vetoes unchanged.
    """
    text = change(graded_pitch_variant(source), "nearSeat()?8:16", "nearSeat()?0:16")
    return change(
        text,
        "goal[j]=rounded(motion[k][j]+w*(motion[k+1][j]-motion[k][j]));",
        """{
        auto ref=[j](unsigned n)->double{
          if(!n || n>=457)return motion[n][j];
          return (motion[n-1][j]+2.*motion[n][j]+motion[n+1][j])*.25;
        };
        goal[j]=rounded((1.-w)*ref(k)+w*ref(k+1));
      }""",
    )
