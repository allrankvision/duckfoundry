// Offline IMU substitution. Default one tick, optional matched-prefix follow-up.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
#include <iostream>
#include <algorithm>
#ifdef M2_CLOCK_REVIEW
#include "m2_balance_clock.h"
static m2clock::Reading observation{};
static bool called;
static int controlMs,imuMs;
#endif
#include "session.h"
using namespace m2local;
struct Outcome {
    uint16_t raw[15]{};
    bool output;
};
static Outcome simulateTick(Session& s,const Frame& f,bool on,bool start,uint32_t delay=0){
    Outcome result{};
#ifdef M2_CLOCK_REVIEW
    called=false;
#endif
    s.compute(f,f.sample,on,start||s.phase==Starting||s.phase==Capturing,s.phase==Holding);
    result.output=s.finish(f.sample+delay,result.raw);
    return result;
}
#ifdef M2_CLOCK_REVIEW
static void recordClock(unsigned seq,bool branch,const Session& s,const Outcome& out){
    if(!called)return;
    auto& r=observation;
    std::cout<<seq<<" "<<branch<<" "<<r.prior<<" "<<r.control<<" "<<r.imu<<" "
             <<r.age<<" "<<controlMs<<" "<<imuMs<<" "<<r.issues()<<" "
             <<s.error<<" "<<out.output<<"\n";
}
#endif
#include <vector>
#include "m2_imu_dwell.h"
int main(int argc,char**){
    std::vector<Branch> branches;
    Session s;
    Frame f{},prev{};
    f.healthy=true;
    bool on,start;
    while(std::cin>>f.seq>>f.sample>>f.imu){
        for(auto& a:f.acc)std::cin>>a;
        for(auto& a:f.gyro)std::cin>>a;
        for(auto& a:f.q)std::cin>>a;
        V g,w;
        std::cin>>g.x>>g.y>>g.z>>w.x>>w.y>>w.z>>on>>start;
        if(!std::cin)return 2;
        Session before=s;
        auto base=simulateTick(s,f,on,start);
#ifdef M2_HISTORICAL_CLOCK
        auto& r=observation;
        std::cout<<f.seq<<" "<<s.phase<<" "<<s.error<<" "<<base.output<<" "
                 <<called<<" "<<r.prior<<" "<<r.control<<" "<<r.imu<<" "<<r.issues()
                 <<" "<<controlMs<<" "<<imuMs<<" "<<s.cycle.quiet;
        for(auto raw:base.raw)std::cout<<" "<<2047-int(raw);
        std::cout<<"\n";
        continue;
#elif defined(M2_CLOCK_REVIEW)
        recordClock(f.seq,false,s,base);
#endif
        if(on){
            if(!prev.healthy || s.error || f.imu==prev.imu || f.seq!=prev.seq+1)return 3;
            Frame dup=f;
            dup.imu=prev.imu;
            memcpy(dup.acc,prev.acc,sizeof dup.acc);
            memcpy(dup.gyro,prev.gyro,sizeof dup.gyro);
            if(argc>1){
                size_t retained=0;
                for(size_t i=0;i<branches.size();++i){
                    if(!branches[i].step(f,on,start,s,base))continue;
                    if(retained!=i)branches[retained]=branches[i];
                    ++retained;
                }
                branches.resize(retained);
                auto& c=before.cycle;
                if(c.quiet && (before.phase==Seated || (before.phase==Holding &&
                   !c.fading && !c.rejected))){
                    Branch b{before,f.seq,c.quietAt,c.quietImu,unsigned(before.phase)};
                    if(b.step(dup,on,start,s,base))branches.push_back(b);
                }
                prev=f;
                continue;
            }
            auto branch=before;
            auto alt=simulateTick(branch,dup,on,start);
            int peak=0;
            if(base.output && alt.output)
                for(int i=0;i<15;i++)peak=std::max(peak,abs(int(base.raw[i])-int(alt.raw[i])));
            unsigned age=dup.sample-dup.imu;
            if(alt.output){
                if(age>20000)return 4;
                auto edge=before,late=before;
                if(!simulateTick(edge,dup,on,start,20000-age).output ||
                   simulateTick(late,dup,on,start,20001-age).output || late.error!=19)return 5;
            }
            std::cout<<f.seq<<" "<<before.phase<<" "<<s.phase<<" "<<branch.phase
                     <<" "<<branch.error<<" "<<base.output<<" "<<alt.output<<" "
                     <<peak<<" "<<age<<" "<<f.sample-f.imu<<" "<<s.cycle.quiet
                     <<" "<<branch.cycle.quiet;
            for(auto raw:base.raw)std::cout<<" "<<2047-int(raw);
            std::cout<<"\n";
        }
        if(!on && !branches.empty())return 6;
        prev=f;
    }
    return branches.empty()?0:7;
}
