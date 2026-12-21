#pragma once
#include "m2_disarm_timing.h"

// Supervisor writes. The report task only publishes incident.refused.
// Read after BOTH freeze barriers, including a refusal published on the tail.
namespace m2refusal {
constexpr unsigned Offset=m2timing::Offset+m2timing::Words, Magic=0x4d325231;
constexpr unsigned Depth=8, Start=m2timing::First;
struct Log {
    m2timing::Row ring[Depth]{};
    uint32_t last=Start-1;
    bool broken=false, stopped=false;

    void push(uint32_t seq, const m2timing::Row& r, uint32_t refused) {
        if(stopped || broken) return;
        if(seq!=last+1 || (refused && (refused<Start || refused>seq))){
            broken=true;
            return;
        }
        if(refused && last>=refused+1 && last>=Start+2){stopped=true;return;}
        ring[seq%Depth]=r;
        last=seq;
        if(refused && last>=refused+1 && last>=Start+2) stopped=true;
    }

    uint32_t read(unsigned i,const uint8_t* boot,uint32_t refused,uint32_t finalTick) const {
        if(broken || i>=m2timing::Words || last<Start+2 || last>finalTick ||
           (refused && (refused<Start || refused>last)) ||
           (last<finalTick && (!stopped || !refused || last<=refused)))return 0;
        // A late notice must never substitute a nearby tick for the missing one.
        uint32_t first=refused==Start?Start:refused-1;
        bool covered=refused && last-first<Depth && first+2<=last;
        if(!covered)first=0;
        if(i<6){
            const uint32_t h[]={Magic,first,refused,last,finalTick,Depth};
            return h[i];
        }
        uint32_t v;
        if(i<10)__builtin_memcpy(&v,boot+4*(i-6),4);
        else {
            if(!covered)return 0;
            const auto& row=ring[(first+(i-10)/10)%Depth];
            __builtin_memcpy(&v,reinterpret_cast<const uint8_t*>(&row)+4*((i-10)%10),4);
        }
        return v;
    }
};
}
