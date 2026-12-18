// Cross the real holding timeout, then use a labeled model tail to test
// sequencing only. The model says nothing about real landing stability.
#include <cassert>
#include <cstdio>
#include <cstdlib>
#define M2_ARCHIVE_FUSION
#include "m2_local_session.h"
using namespace m2local;

int main(int argc,char** argv){
  const bool nearLimit=argc==2;
  Session s;
  Frame f{};
  s.phase=nearLimit?Rising:Holding;
  s.cycle.lifted=true;
  s.cycle.checks=19;
  s.cycle.tiltLimit=nearLimit?atof(argv[1]):10.87f;
  unsigned kind,first=0,stamp=0,descentAt=0,released=0,skip=0;
  unsigned start=nearLimit?407:457;
  while(scanf("%u%u",&kind,&stamp)==2){
    float v[21];
    for(auto& x:v)assert(scanf("%f",&x)==1);
    memcpy(&f.gravity,v,12);memcpy(&f.rate,v+3,12);memcpy(f.q,v+6,60);
    if(!f.seq){
      first=stamp;
      for(int j=0;j<15;++j)
        s.cycle.slew[j]=s.cycle.out[j]=s.cycle.start[j]=
              j<14?motion[start][j]:lrintf(f.q[j]/tick);
    }
    if(!kind && descentAt)continue;
    if(kind){
      assert(descentAt);
      if(skip){--skip;continue;}
    }
    f.sample=f.imu=kind?f.sample+10000:prep+start*20000+stamp-first;
    ++f.seq;f.healthy=true;
    s.compute(f,f.sample+1000,!released,false,true);
    uint16_t raw[15]{};
    bool wrote=s.finish(f.sample+1400,raw);
    if(!kind){
      assert(wrote && !s.error && !s.completed);
      if(s.phase==Descending){
        descentAt=stamp-first;
        assert(s.cycle.rejected);
        if(nearLimit)assert(descentAt<2000000);
        else assert(descentAt>=12800000 && descentAt<12840000);
        assert(s.cycle.lean>0 && s.cycle.lean<=10 && abs(s.cycle.split)<=6 && abs(s.cycle.hipPair)<=12);
        skip=2*s.cycle.lowerSkip;
        Session tipped=s;
        Frame tilted=f;
        ++tilted.seq;tilted.sample+=10000;tilted.imu+=10000;
        tilted.gravity={-.5f,0,-.8660254f};
        tipped.compute(tilted,tilted.sample+1000,true,false,false);
        assert(tipped.phase==Fault && tipped.error==20);
        Session stale=s;
        Frame bad=f;
        ++bad.seq;bad.sample+=10000;bad.imu+=10000;
        stale.compute(bad,bad.sample+21000,true,false,false);
        assert(stale.phase==Fault && stale.error==8);
        Session deviated=s;
        bad.q[4]+=10;
        deviated.compute(bad,bad.sample+1000,true,false,false);
        assert(deviated.phase==Fault && deviated.error==21);
        printf("real feedback to descent decision %u us, pitch %d paired %d ticks, skip %u\n",
               descentAt,s.cycle.lean,s.cycle.split,skip);
      }else assert(s.phase==Holding || (nearLimit && s.phase==Rising));
    }else if(s.phase==Releasing){
      assert(!wrote && !released && s.cycle.rejected);
      released=f.sample;
    }else if(s.phase==Fault)break;
    else if(!released)assert(wrote && (s.phase==Descending || s.phase==Seated));
    else assert(!wrote && s.phase==Settling);
  }
  printf("model tail release %u, stop %u, error %u, completed %u\n",
         released,f.sample,s.error,s.completed);
  assert(descentAt && released && f.sample-released>=3000000 && s.error==25 && !s.completed);
}
