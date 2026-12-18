#pragma once
#include "m2_local_entry.h"

// Measured start, one common transfer/stand/return skill. This computes proposed
// references only. The independent power, gain and support supervisor owns I/O.
namespace m2local {
#include "m2_local_skill.h"
constexpr double unit = 360./4095.;
constexpr uint32_t prep = 4200000;
inline int rounded(double v){return int(lrint(v));}
inline double clip(double x,double a,double b){return x<a?a:x>b?b:x;}
inline double curve(double u){return u*u*(3.-2.*u);}
inline float headTilt(V g,const float *q){
  V v=headUp;
  for(auto& l:neck){
    float a=q[l.axis]*rad, c=cosf(a),s=sinf(a);
    V w={c*v.x-s*v.y,s*v.x+c*v.y,v.z};
    v={w.dot(l.basis[0]),w.dot(l.basis[1]),w.dot(l.basis[2])};
  }
  return acosf(clip(-v.dot(g)/g.norm(),-1,1))/rad;
}
struct Stabilizer {
  int offset[14]{}, n=0;
  int prev=-1,prevIMU=-1,started=0;
  double zero[2]{};
  bool update(int timeMs,int stamp,V g,V w,const int16_t* q,bool fade,const int* trim){
    if(timeMs<stamp || timeMs-stamp>20 ||
       (prev>=0 && (timeMs<=prev || timeMs-prev>20 || stamp<=prevIMU || stamp-prevIMU>20)))return false;
    if(prev<0)started=stamp;
    int step=prev<0?0:int(.03*clip(timeMs-prev,0,10)/unit);
    prev=timeMs;prevIMU=stamp;
    double angle[]={atan2(double(g.x),-g.z)/rad,atan2(double(-g.y),-g.z)/rad};
    double want[3]{};
    if(n<30 || stamp-started<300){
      if(w.norm()>2)return false;
      ++n;
      for(int j=0;j<2;++j)zero[j]+=(angle[j]-zero[j])/n;
    }else if(!fade){
      double p=angle[0]-zero[0]+.08*w.y;
      want[0]=.45*p;want[1]=1.4*(angle[1]-zero[1]+.08*w.x);want[2]=.8*p;
    }
    int next[14]{};
    const int axis[]={4,1,2};
    for(int k=0;k<3;++k){
      int j=axis[k];
      double demand=want[k]/unit;
      // Near equilibrium, gyro noise can flip a single tick of feedback
      // between opposite directions. Suppress only the tiny correction.
      // Dwell, tilt, timeouts and release checks use unfiltered readings.
      if(!fade && fabs(demand)<=1.5 && fabs(angle[k==1?1:0]-zero[k==1?1:0])<.12 &&
         fabs(k==1?w.x:w.y)<1.5)demand=0;
      int z=(!fade && fabs(demand-offset[j])<.85)?offset[j]:int(clip(rounded(demand),-17,17));
      next[j]=offset[j]+int(clip(z-offset[j],-step,step));
      next[j+5]=k==1?next[j]:-next[j];
    }
    for(int j=0;j<14;++j){
      int err=q[j]-motion[457][j];
      // Match the combined goal that will actually be sent. The cycle also
      // checks measured tracking against the last transmitted command.
      if(fabs(err-clip(offset[j]+trim[j],-17,17))*unit>4 ||
         fabs(err-clip(next[j]+trim[j],-17,17))*unit>3.8)return false;
    }
    memcpy(offset,next,sizeof offset);
    return true;
  }
};
enum Phase { Idle,Starting,Capturing,Align,Transfer,Rising,Holding,Descending,Seated,Releasing,Settling,Fault };
struct Cycle {
  double slew[15]{};
  int16_t out[15]{},start[15]{};
  int trim[14]{};
  float tiltLimit=0;
  bool settled=false,lifted=false,quiet=false,fading=false,balancing=false;
  bool rejected=false;
  int lean=0,split=0,hipPair=0,roll[2]{};
  uint32_t nextAnkle=0,nextLean=0,lowerSkip=0;
  uint32_t origin=0,nextTrim=0,quietAt=0,quietImu=0,fadeAt=0,lowerAt=0;
  uint32_t flatSample=0,flatImu=0,waitingUs=0;
  unsigned checks=0;
  Stabilizer balance;
  // Opposite encoder signs on the two legs pitch the body. A one-sided
  // ankle trim can therefore increase trunk tilt under load. Keep this
  // component under IMU feedback, independent of the sole equalization.
  void trimLean(uint32_t t,V g,const Feet& feet){
    if(t<nextLean || rejected || fading)return;
    nextLean=t+60000;
    float pitch=atan2f(g.x,-g.z)/rad;
    if(pitch<-5.9f && (!feet.flat || pitch<-6.5f) && lean<10)++lean;
    else if(pitch>-4.5f && lean>0)--lean;
  }
  // Equalize foot angles with a paired ankle motion (zero pitch command)
  // or a small hip roll. Keep the entire added correction within 17 ticks.
  void trimStand(uint32_t held,const Frame& f,const Feet& feet,V g,float speed){
    // Finish equalization early so actuator transients can decay before
    // the continuous dwell. Never trim a qualifying unmodified stand.
    if(held<100000 || held<nextAnkle || fading || rejected)return;
    // After the ankle pair saturates the first compliant sample can
    // already be flat while the other sole has over a degree of room.
    // Finish this transfer now, before starting a long quiet interval.
    if(feet.flat && (abs(split)<6 || held>=1350000 ||
       fabsf(feet.tilt[0]-feet.tilt[1])<.6f ||
       fmaxf(feet.tilt[0],feet.tilt[1])<=5.7f))return;
    nextAnkle=held+60000;
    float q[15];memcpy(q,f.q,sizeof q);
    double best=cost(feet);
    int *pick=nullptr,change=0;
    for(int i=0;i<4;++i)for(int d=-2;d<=2;d+=4){
      int& offset=i==3?hipPair:i==2?split:roll[i];
      if(abs(offset+d)>(i==2?6:12))continue;
      int j=i==3?2:i==2?4:1+5*i;
      // After the ankles saturate, transfer only the remaining asymmetric
      // error to the paired hip pitches. Preserve the pitch reserve and
      // leave headroom on the receiving sole and both measured hip errors.
      if(i==3 && abs(offset+d)>abs(offset)){
        if(abs(split)<6 || held<300000 || speed>2 || feet.gap>3 ||
           fabsf(feet.tilt[0]-feet.tilt[1])<.6f ||
           fminf(feet.tilt[0],feet.tilt[1])>5.6f)continue;
        if(fabsf((motion[457][2]+offset+d)*tick-f.q[2])>3 ||
           fabsf((motion[457][7]+offset+d)*tick-f.q[7])>3)continue;
      }
      q[j]=f.q[j]+d*tick;
      if(i>=2)q[j+5]=f.q[j+5]+d*tick;
      Feet trial;trial.compute(g,q);
      q[j]=f.q[j];if(i>=2)q[j+5]=f.q[j+5];
      if(trial.gap<=4 && cost(trial)<best){
        best=cost(trial);pick=&offset;change=d;
      }
    }
    if(pick)*pick+=change;
  }
  void support(int* goal,double weight){
    for(int i=0;i<2;++i){
      const int hip=1+5*i,foot=4+5*i;
      goal[hip]+=rounded(weight*roll[i]);
      goal[hip+1]+=rounded(weight*hipPair);
      goal[foot]+=rounded(weight*(split+(i?lean:-lean)));
    }
  }
  // In the last second of the rise, the reverse trajectory is already
  // close. Join it at the nearest reference without finishing the lift.
  void returnEarly(uint32_t t,Phase& phase){
    int best=4096;
    for(int k=0;k<=60;++k){
      int dist=0;
      for(int j=0;j<14;++j){
        int d=abs(motion[1557+k][j]-out[j]);
        if(d>dist)dist=d;
      }
      if(dist<best){best=dist;lowerSkip=k;}
    }
    rejected=true;quiet=false;lowerAt=t;phase=Descending;
  }
  static double cost(const Feet& f){
    double a=fmax(0.,f.tilt[0]-5.5), b=fmax(0.,f.tilt[1]-5.5), c=fmax(0.,f.gap-3.);
    return a*a+b*b+c*c;
  }
  void trimFeet(uint32_t t,const Frame& f,const Feet& feet,V g,int* goal){
    if(t<prep-1600000 || t>=prep+1800000)return;
    if(t<prep && t+waitingUs>=nextTrim){
      nextTrim=t+waitingUs+50000;
      double best=cost(feet);
      if(best>0){
        const int axes[]={4,9,1,6,2,7,3,8};
        int selected=-1,change=0;
        float q[15]; memcpy(q,f.q,sizeof q);
        for(int j:axes)for(int d=-3;d<=3;d+=6){
          // When the ankle or hip roll reaches its trim limit, permit a
          // small hip or knee pitch correction while waiting at seated height.
          bool pitch=(j==2 || j==7);
          bool knee=(j==3 || j==8);
          if((pitch || knee) && !waitingUs)continue;
          // Once the normal allocation is exhausted under load, a small
          // remaining pitch error may still block the next lift. Within
          // the seated 21-tick envelope, check the actual tracking margin
          // before using the remaining hip or knee travel.
          int magnitude=abs(trim[j]+d);
          if(magnitude>21)continue;
          bool extra=magnitude>(pitch?12:knee?18:21) && magnitude>abs(trim[j]);
          // A one-tick change at the end of transfer can consume the
          // entire margin at 5.93 degrees. Aim inside the accepted region
          // while waiting, never after the first mandatory flat check.
          if(extra && (waitingUs<250000 || checks ||
             fmaxf(feet.tilt[0],feet.tilt[1])<=5.65f ||
             fabsf((goal[j]+trim[j]+d)*tick-f.q[j])>3))continue;
          q[j]=f.q[j]+d*tick;
          Feet trial;trial.compute(g,q);
          q[j]=f.q[j];
          if(trial.gap<=(extra?3.5f:4.f) && cost(trial)<best){
            best=cost(trial);selected=j;change=d;
          }
        }
        if(selected>=0)trim[selected]+=change;
      }
    }
    double u=t<prep?0.:(t-prep)/1800000.;
    for(int j=0;j<14;++j)goal[j]+=rounded(trim[j]*(1.-curve(u)));
  }
  void rise(uint32_t t,const Frame& f,const Feet& feet,V g,int* goal){
    if(t<prep){
      double w=curve(clip((double(t/20000*20000)-140000.)/4060000.,0,1));
      for(int j=0;j<14;++j)
        goal[j]=rounded((start[j]+(settled?0.:bias[j]))*(1.-w)+motion[0][j]*w);
      if(settled){
        double u=clip(fmin(t/1000000.,(3500000.-t)/1500000.),0,1);
        int ext=rounded(16*u*u*(3-2*u));
        goal[2]-=ext;goal[7]+=ext;
      }
    }else{
      unsigned k=(t-prep)/20000;
      for(int j=0;j<14;++j)goal[j]=motion[k<457?k:457][j];
    }
    trimFeet(t,f,feet,g,goal);
    double pitch=atan2(double(g.x),-g.z)*57.29577951308232;
    double w=clip(fmin((t-200000.)/500000.,(3900000.-t)/900000.),0,1);
    int d=rounded(w*clip((pitch-3)*.7,0,4)/unit);
    goal[4]-=d; goal[9]+=d;
  }
  // A naturally seated, unloaded pose is a local reference for reducing
  // elastic recoil. Never reuse a distant or non-flat start at landing.
  uint32_t seatAt=0,retreatAt=0;
  bool relax=false;
  static constexpr uint32_t relaxUs=1200000;
  void enterSeat(uint32_t t){
    seatAt=t;
    int distance=0;
    for(int j=0;j<10;++j){
      int err=abs(start[j]-motion[2006][j]);
      if(err>distance)distance=err;
    }
    relax=settled && distance*tick>2 && distance*tick<=5;
  }
  bool adjustingSeat(uint32_t t,bool still){
    if(!relax)return false;
    // If the captured pose no longer fits, roll back once at low height.
    if(!retreatAt && t-seatAt>=relaxUs+800000 && !still)retreatAt=t;
    return t-(retreatAt?retreatAt:seatAt)<relaxUs;
  }
  void seatGoal(uint32_t t,int* goal) const {
    if(!relax)return;
    double w=curve(clip(double(t-(retreatAt?retreatAt:seatAt))/relaxUs,0,1));
    if(retreatAt)w=1.-w;
    for(int j=0;j<10;++j)
      goal[j]+=rounded(.75*w*(start[j]-motion[2006][j]));
  }
  void begin(uint32_t sample,const int16_t* hold,bool alreadyFlat,float tilt){
    *this=Cycle{};
    origin=sample;settled=alreadyFlat;tiltLimit=fminf(10.87f,tilt+8);
    for(int j=0;j<15;++j)slew[j]=out[j]=start[j]=hold[j];
  }
  unsigned update(Phase &phase,const Frame& f,const Entry& e,bool lower,uint32_t age,uint32_t dt){
    const auto& p=e.back(0);
    V g=p.g, w=e.filter.w;
    const auto& feet=e.feet;
    uint32_t elapsed=f.sample-origin;
    uint32_t t=elapsed-waitingUs;
    float tilt=atan2f(hypotf(g.x,g.y),-g.z)/rad;
    if(tilt>tiltLimit)return 20;
    if(elapsed>50000000)return 26;
    for(int j=0;j<15;++j)
      if(fabs(p.q[j]-slew[j])*unit>4 || abs(p.q[j]-out[j])*unit>4)return 21;
    int goal[15]{};
    if(phase<=Rising){
      if(!feet.flat)flatSample=flatImu=0;
      else if(p.fresh && e.count>=2 && e.back(1).flat && t){
        flatSample+=dt;
        uint32_t di=f.imu-e.back(1).imu;
        flatImu+=(!e.back(1).fresh && di>dt)?dt:di;
      }
      if(t>=prep-600000)phase=Transfer;
      // Stop advancing the common reference BEFORE the first pre-lift
      // check. Keep sampling and correcting at wall-clock rate. Once the
      // checked interval starts, any subsequent loss is still terminal.
      if(!checks && t>=prep-180000 && (flatSample<150000 || flatImu<150000)){
        if(waitingUs+dt>1200000)return 22;
        waitingUs+=dt;
        t-=dt;
      }else if(!lifted && t>=prep-180000){
        if(flatSample<150000 || flatImu<150000 || w.norm()*rad>1 ||
            fabsf(feet.height[0]-70.9f)>15 || fabsf(feet.height[1]-70.9f)>15)return 22;
        ++checks;lifted=t>=prep;
      }
      if(t>=prep)phase=Rising;
      rise(t,f,feet,g,goal);
      if(t>=prep+457*20000)phase=Holding;
    }
    if((phase==Rising && t>=prep+407*20000) || phase==Holding){
      if(tilt>=tiltLimit-1.2f){
        returnEarly(t,phase);
      }else{
        if(p.fresh)trimLean(t,g,feet);
        if(phase==Rising)support(goal,1.);
      }
    }
    if(phase==Holding || phase==Seated){
      bool still=feet.flat && w.norm()<=2;
      if(phase==Holding)still=still && fminf(feet.height[0],feet.height[1])>=.9f*139.158f && headTilt(g,f.q)<=12;
      else still=still && fabsf(feet.height[0]-70.9f)<=15 && fabsf(feet.height[1]-70.9f)<=15;
      if(phase==Seated && adjustingSeat(t,still))still=false;
      if(!still)quiet=false;
      else if(!quiet && p.fresh){quiet=true;quietAt=t;quietImu=f.imu;}
      uint32_t dwell=quiet && p.fresh?t-quietAt:0;
      // A sample interval can exceed the IMU interval by a fraction of
      // a frame. Require the full window on both clocks before release.
      if(quiet && f.imu-quietImu<dwell)dwell=f.imu-quietImu;
      if(phase==Holding){
        // A quality timeout is not an emergency. Reserve time to sit under
        // power. The independent health/tilt/tracking limits still apply.
        uint32_t held=t-prep-457*20000;
        // The qualification deadline applies to reaching 10 s, not to
        // completing the subsequent 300 ms fade. Never turn a timeout
        // into success. Loss of quiet during a late fade still rejects.
        if(held>=12500000 && !rejected && !(fading && quiet && lower)){
          rejected=true;
          if(!fading)fadeAt=t;
          fading=true;
        }
        if(!rejected){
          if(!lower || !quiet)fading=false;
          else if(dwell>=10000000 && !fading){fadeAt=t;fading=true;}
          if(dwell>=300000)balancing=true;
          if(p.fresh && w.norm()*rad<=1)trimStand(held,f,feet,g,w.norm());
        }
        if(balancing && !quiet && (balance.n<30 || balance.prevIMU-balance.started<300)){
          balance=Stabilizer{};balancing=false;
        }
        int correction[14]{};
        support(correction,1.);
        if(balancing && p.fresh && !balance.update((elapsed+age)/1000,(f.imu-origin)/1000,g,w,p.q,fading,correction))return 23;
        bool neutral=true;
        for(int j=0;j<14;++j){
          goal[j]=motion[457][j]+int(clip(balance.offset[j]+correction[j],-17,17));
          if(balance.offset[j])neutral=false;
        }
        if(fading && t-fadeAt>=300000 && (rejected || dwell>=10000000) && neutral){
          phase=Descending;lowerAt=t;quiet=false;
        }
      }else if(dwell>=3000000){phase=Releasing;return 0;}
    }
    if(phase==Descending || phase==Seated){
      unsigned k=1557+lowerSkip+(t-lowerAt)/20000;
      if(k>=1857 && phase==Descending){enterSeat(t);phase=Seated;}
      for(int j=0;j<14;++j)goal[j]=motion[k<2007?k:2006][j];
      if(phase==Seated)seatGoal(t,goal);
      // Avoid removing the load compensation at full height.
      support(goal,1.-curve(clip((t-lowerAt)/1800000.,0,1)));
    }
    goal[14]=start[14];
    double step=30.*(dt<10000?dt:10000)/1e6/unit;
    for(int j=0;j<15;++j){
      double bounded=clip(goal[j],p.q[j]-3.8/unit,p.q[j]+3.8/unit);
      slew[j]=clip(bounded,slew[j]-step,slew[j]+step);
      int z=rounded(slew[j]);
      if(z< -2048 || z>2047 || abs(z-p.q[j])*unit>4)return 24;
      out[j]=z;
    }
    return 0;
  }
};
} // namespace m2local
