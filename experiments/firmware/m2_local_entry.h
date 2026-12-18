#pragma once
#include <stdint.h>
#include <math.h>
#include <string.h>

// All times are from the same wrapping micros() clock. No I/O or torque API.
namespace m2local {
constexpr float rad = 0.017453292519943295f, tick = 360.f/4095.f;
struct V {
  float x,y,z;
  float dot(V b) const { return x*b.x+y*b.y+z*b.z; }
  V operator*(float a) const { return {x*a,y*a,z*a}; }
  V operator+(V b) const { return {x+b.x,y+b.y,z+b.z}; }
  float norm() const { return sqrtf(dot(*this)); }
};
struct Link { int axis; V offset, basis[3]; };
#include "m2_local_data.h"

struct Fusion {
  V g{}, w{};
  bool initialized=false;
  // Same body axes and gravity filter as the deployment's proc.py / rl_core.py.
  bool update(const int16_t* acc, const int16_t* gyro, uint32_t elapsed) {
    V a=V{float(acc[0]),float(acc[1]),float(acc[2])}*(9.8f/16384.f)+accOffset;
    w=V{float(gyro[0]),float(gyro[1]),float(gyro[2])}*(1.f/32.f)+gyroOffset;
    float n=a.norm();
    if (!(n>1.e-6f)) return false;
    a=a*(1.f/n);
    if (!initialized) { g=a; initialized=true; return true; }
    float dt=fmaxf(.001f,elapsed*1.e-6f);
    V rate={w.z*g.y-w.y*g.z,w.x*g.z-w.z*g.x,w.y*g.x-w.x*g.y};
    V p=g+rate*(rad*dt);
    float gain=(1.f-expf(-dt/.3f))*fmaxf(0.f,1.f-fabsf(n/9.8f-1.f)*5.f);
    p=p*((1.f-gain)/p.norm())+a*gain;
    g=p*(1.f/p.norm());
    return fabsf(g.norm()-1.f)<.001f;
  }
};
struct Feet {
  float tilt[2],height[2],gap;
  bool flat;
  void compute(V gravity,const float q[15]) {
    V up=gravity*(-1.f/gravity.norm());
    for(int i=0;i<2;++i){
      V u=up;
      float h=0;
      for(const Link &l:legs[i]){
        h+=u.dot(l.offset);
        V v={u.dot(l.basis[0]),u.dot(l.basis[1]),u.dot(l.basis[2])};
        if(l.axis>=0){
          float a=q[l.axis]*rad, c=cosf(a), s=sinf(a);
          v={c*v.x+s*v.y,-s*v.x+c*v.y,v.z};
        }
        u=v;
      }
      float normal=(u.x*.999f+u.y*.045f)/sqrtf(.999f*.999f+.045f*.045f);
      tilt[i]=acosf(fminf(1.f,fmaxf(-1.f,-normal)))/rad;
      height[i]=-1000.f*h-3.07f*normal;
    }
    gap=fabsf(height[0]-height[1]);
    flat=gap<=4 && tilt[0]<=6 && tilt[1]<=6;
  }
  bool low(const float* q,V g,V w) const {
    return q[3]>=45 && q[3]<=100 && -q[8]>=45 && -q[8]<=100 &&
      atan2f(hypotf(g.x,g.y),-g.z)<=8*rad && w.norm()<=2 &&
      tilt[0]<=9 && tilt[1]<=18 && gap<=4 &&
      fabsf(height[0]-70.9f)<=15 && fabsf(height[1]-70.9f)<=15;
  }
};
struct Frame {
  uint32_t seq,sample,imu;
  int16_t acc[3],gyro[3];
  float q[15];
  bool healthy;
#ifdef M2_ARCHIVE_FUSION
  V gravity,rate;
#endif
};
enum State : uint8_t { Waiting, Moving, Outside, Aligning, Settled, Stopped };
struct Entry {
  struct Point {
    uint32_t sample,imu;
    V g;
    int16_t q[15];
    bool fresh,quiet,flat;
  };
  static constexpr unsigned N=96;
  Point points[N]{};
  unsigned head=0,count=0,error=0;
  Fusion filter;
  Feet feet{};
  uint32_t seq=0;
  int16_t acc[3]{},gyro[3]{};
  bool pending=false;
  State result=Waiting;
  const Point& back(unsigned n) const {return points[(head+N-1-n)%N];}
  State fail(unsigned code) {
    if(!error) error=code;
    pending=false;
    return result=Stopped;
  }
  // 'result' stays unavailable until finish() checks the post-compute time.
  void sample(const Frame& f){
    if(error) return;
    if(pending || !f.healthy){fail(1);return;}
    pending=true;
    result=Waiting;
    const Point& last=back(0);
    uint32_t dt=count?f.imu-last.imu:10000;
    if(f.sample-f.imu>20000 || (count && (f.seq-seq!=1 || f.sample==last.sample ||
        f.sample-last.sample>=25000 || dt>=25000))){fail(2);return;}
    if(!dt && (!last.fresh || memcmp(acc,f.acc,sizeof acc) ||
               memcmp(gyro,f.gyro,sizeof gyro))){fail(3);return;}
#ifdef M2_ARCHIVE_FUSION
    if(!dt && (memcmp(&filter.g,&f.gravity,sizeof(V)) || memcmp(&filter.w,&f.rate,sizeof(V)))){fail(3);return;}
    filter.g=f.gravity; filter.w=f.rate;
    if(!(fabsf(filter.g.norm()-1.f)<.01f && isfinite(filter.w.norm()))){fail(4);return;}
#else
    if(dt && !filter.update(f.acc,f.gyro,dt)){fail(4);return;}
#endif
    memcpy(acc,f.acc,sizeof acc); memcpy(gyro,f.gyro,sizeof gyro);
    seq=f.seq;
    Point& p=points[head];
    p.sample=f.sample; p.imu=f.imu; p.fresh=dt!=0;
    p.g=filter.g;
    p.quiet=filter.w.norm()<=2;
    for(int j=0;j<15;++j){
      if(!isfinite(f.q[j]) || fabsf(f.q[j])>181){fail(5);return;}
      int t=lrintf(f.q[j]/tick);
      if(t< -2048 || t>2047){fail(5);return;}
      p.q[j]=t;
    }
    feet.compute(p.g,f.q);
    p.flat=feet.flat;
    head=(head+1)%N;
    if(count<N)++count;
    candidate=Waiting;
    if(!p.fresh || count<71)return;
    int16_t lo[15],hi[15];
    memcpy(lo,p.q,sizeof lo); memcpy(hi,p.q,sizeof hi);
    bool still=true,flat=true;
    for(unsigned k=0;k<count;++k){
      const Point& r=back(k);
      still=still && r.quiet && r.g.dot(p.g)>=cosf(.75f*rad);
      flat=flat && r.flat;
      for(int j=0;j<15;++j){
        if(lo[j]>r.q[j])lo[j]=r.q[j];
        if(hi[j]<r.q[j])hi[j]=r.q[j];
        if(hi[j]-lo[j]>11)still=false;
      }
      if(k>=70 && r.fresh && p.sample-r.sample>=700000 && p.imu-r.imu>=700000){
        candidate=!still?Moving:!feet.low(f.q,p.g,filter.w)?Outside:flat?Settled:Aligning;
        return;
      }
    }
  }
  State finish(uint32_t now){
    if(error || !pending)return fail(6);
    pending=false;
    if(now-back(0).sample>20000 || now-back(0).imu>20000)return fail(7);
    return result=candidate;
  }
 private:
  State candidate=Waiting;
};
} // namespace m2local
