// Pure historical replay. No device API.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
#include <iostream>
#include "session.h"
using namespace m2local;
int main(){
  Session s;
  Frame f{};
  f.healthy=true;
  bool on,start;
  while(std::cin>>f.seq>>f.sample>>f.imu){
    for(auto& a:f.acc)std::cin>>a;
    for(auto& a:f.gyro)std::cin>>a;
    for(auto& a:f.q)std::cin>>a;
    V g,w;
    std::cin>>g.x>>g.y>>g.z>>w.x>>w.y>>w.z>>on>>start;
    if(!std::cin)return 2;
    s.compute(f,f.sample,on,start||s.phase==Starting||s.phase==Capturing,s.phase==Holding);
    uint16_t raw[15]{};
    bool output=s.finish(f.sample,raw);
    auto& c=s.cycle;
    auto& e=s.entry;
    uint32_t t=f.sample-c.origin-c.waitingUs;
    auto v=e.filter.w;
    std::cout<<f.seq<<" "<<s.phase<<" "<<s.error<<" "<<t-prep-457*20000
             <<" "<<c.quiet<<" "<<t-c.quietAt<<" "<<f.imu-c.quietImu
             <<" "<<c.rejected<<" "<<c.fading<<" "<<v.norm()<<" "<<v.x<<" "<<v.y<<" "<<v.z
             <<" "<<e.feet.flat<<" "<<fminf(e.feet.height[0],e.feet.height[1])
             <<" "<<headTilt(e.filter.g,f.q)<<" "<<output;
    for(auto r:raw)std::cout<<" "<<2047-int(r);
#ifdef M2_HOLD_INPUTS
    if(s.phase==Holding)
      std::cout<<" "<<e.back(0).fresh<<" "<<(v.norm()<=2)<<" "
               <<(e.feet.flat && fminf(e.feet.height[0],e.feet.height[1])>=.9f*139.158f &&
                  headTilt(e.filter.g,f.q)<=12);
#endif
    std::cout<<"\n";
  }
}
