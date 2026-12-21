// Diagnostic only: no bus, no output path or automatic entry.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
#include <iostream>
#include "m2_local_entry.h"
namespace legacy {
#include "candidate/m2_posture_cycle.h"
}
#include "candidate/alternate_seat_table.h"
int main() {
  m2local::Entry entry;
  m2local::Frame f{};
  f.healthy=true;
  while(std::cin>>f.seq>>f.sample>>f.imu){
    for(auto& a:f.acc)std::cin>>a;
    for(auto& a:f.gyro)std::cin>>a;
    for(auto& a:f.q)std::cin>>a;
    m2local::V g,w;
    std::cin>>g.x>>g.y>>g.z>>w.x>>w.y>>w.z;
    if(!std::cin)return 2;
#ifdef M2_ARCHIVE_FUSION
    f.gravity=g;f.rate=w;
#endif
    entry.sample(f);
    auto result=entry.finish(f.sample); // earliest possible, not actual MCU processing
    if(entry.error){std::cerr<<f.seq<<" error "<<entry.error<<"\n";return 3;}
    int worst[2]{},axis[2]{};
    for(int j=0;j<15;++j){
      const int raw=2047-entry.back(0).q[j];
      for(int k=0;k<2;++k){
        const int delta=raw-int(k?seatRaw[j]:legacy::seatRaw[j]);
        if(abs(delta)>abs(worst[k])){worst[k]=delta;axis[k]=j;}
      }
    }
    std::cout<<f.seq<<" "<<int(result)<<" "<<axis[0]<<" "<<worst[0]<<" "
             <<axis[1]<<" "<<worst[1]<<" "<<entry.feet.flat<<"\n";
  }
}
