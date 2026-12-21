// Host only. Reconstruct timing alternatives, not a device implementation.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error Host only
#endif
#include <algorithm>
#include <cassert>
#include <cstring>
#include <iostream>
#include <new>
#include "m2_output_clock.h"
using namespace m2output;
static FrameTime trace;
static uint32_t now;
static uint32_t micros(){return now;}
struct Block {};
static int motorsMu,stall;
constexpr int K_FOREVER=0;
static void k_mutex_lock(int*,int){if(stall==1)throw Block{};now+=10;}
static void k_mutex_unlock(int*){now+=5;}
struct Motor {uint8_t id;uint16_t desPos;float desAngleDeg;} motors[15];
struct Port {
    unsigned tail;
    size_t write(const uint8_t* data,size_t n){
        assert(n==113 && data[5]==42);
        if(stall==2)throw Block{};
        now+=40;
        return stall==4?n-1:n;
    }
    void flush(){
        if(stall==3)throw Block{};
        now+=tail;
    }
} Serial1;
struct {unsigned flags=1,servoMask=32767,overruns=0,seq=42;} s;
struct {unsigned liveVoltage[15],liveTemp[15];} survey;
static unsigned pairValid,begin;
static bool valid=true;
static bool probeHealthy(){return true;}
static bool bridgeSessionReady(){return true;}
static bool pendingStop(){return false;}
struct {bool timely(uint32_t){return true;}} session;
#include "pinned_output.h"

static void cases(){
    uint16_t q[15]{};
    for(unsigned i=0;i<15;i++)motors[i].id=MOTOR_IDS[i];
    for(stall=1;stall<=4;stall++){
        trace={};trace.sample=now=0xfffffff0u;
        for(auto stage:{Begin,Computed,Consumed})trace.mark(stage,now);
        uint32_t writes=0;
        try {output(q,writes);}catch(Block&){}
        assert(!trace.invalid && !trace.fullWrite());
        assert(trace.count==(stall==1?4u:stall==2?6u:stall==3?8u:9u));
        assert(trace.complete()==(stall==4));
        if(stall==4)assert(trace.bytes==112 && busShort==1);
    }
    trace={};trace.mark(Begin,12);trace.mark(Computed,11);assert(trace.invalid);
    trace={};trace.mark(Computed,14);assert(trace.invalid);
    stall=0;
}

int main(){
    cases();
    Session state;
    Frame f{};
    f.healthy=true;
    int on,start,span;
    while(std::cin>>f.seq>>f.sample>>f.imu){
        for(auto& a:f.acc)std::cin>>a;
        for(auto& a:f.gyro)std::cin>>a;
        for(auto& a:f.q)std::cin>>a;
        V g,w;
        std::cin>>g.x>>g.y>>g.z>>w.x>>w.y>>w.z>>on>>start>>span;
        if(!std::cin)return 2;
        const bool stand=start||state.phase==Starting||state.phase==Capturing;
        const bool lower=state.phase==Holding;
        Session before=state;
        state.compute(f,f.sample,on,stand,lower);
        uint16_t original[15]{};
        bool reference=state.finish(f.sample,original);
        if(!span)continue;
        assert(reference && state.phase==Holding);
        for(unsigned cost:{100u,400u}){
            Session branch=before;
            trace={};trace.seq=f.seq;trace.sample=f.sample;trace.imu=f.imu;
            now=f.sample;
            trace.mark(Begin,now);
            branch.compute(f,now,on,stand,lower);
            now+=cost;
            trace.mark(Computed,now);
            uint16_t raw[15]{};
            assert(branch.finish(now,raw));
            assert(!memcmp(raw,original,sizeof raw));
            now+=20;
            trace.mark(Consumed,now);
            assert(span>cost+75);
            Serial1.tail=span-cost-75;
            uint32_t writes=0;
            output(raw,writes);
            assert(writes==1 && trace.fullWrite() && now-f.sample==unsigned(span));
            std::cout<<trace.seq<<" "<<trace.sample<<" "<<trace.imu;
            for(auto t:trace.time)std::cout<<" "<<t;
            for(auto v:raw)std::cout<<" "<<2047-int(v);
            std::cout<<"\n";
        }
    }
}
