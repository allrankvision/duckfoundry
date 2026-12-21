#pragma once
#include <stdint.h>

// Single control writer. No reads before both existing freeze barriers.
// Row i represents first+i on the unwrapped sequence, modulo MCU time.
namespace m2timing {
constexpr unsigned Offset=5266, Words=40, Magic=0x4d324431, First=3000, Count=2004;
struct Row {
    uint32_t off,offSent,offFlushed,querySent,queryFlushed,sample,imu,lock,locked,check;
};
static_assert(sizeof(Row)==40);
struct Log {
    Row rows[3]{};
    uint32_t count=0,first=First,repeats=0,trigger=0,peak=0,peakSeq=0,lastImu=0;
    bool broken=false;
    void record(uint32_t seq,const Row& r){
        if(broken || seq!=First+count || count>=Count){broken=true;return;}
        // Preserve the first repeat with its preceding and following samples.
        // When it falls on the final tick retain two preceding samples.
        if(!trigger || seq==trigger+1){
            if(count<3)rows[count]=r;
            else {rows[0]=rows[1];rows[1]=rows[2];rows[2]=r;++first;}
        }
        if(count && lastImu==r.imu){
            if(!repeats++)trigger=seq;
        }
        lastImu=r.imu;
        ++count;
    }
    void cost(uint32_t seq,uint32_t elapsed){
        if(!count || seq!=First+count-1 || elapsed>=0x80000000u){broken=true;return;}
        if(!peakSeq || elapsed>peak){peakSeq=seq;peak=elapsed;}
    }
    uint32_t read(unsigned i,const uint8_t* boot) const {
        if(broken || count!=Count || !peakSeq || i>=Words)return 0;
        if(i<6){
            const uint32_t h[]={Magic,first,repeats,trigger,peak,peakSeq};
            return h[i];
        }
        uint32_t v;
        if(i<10)__builtin_memcpy(&v,boot+4*(i-6),4);
        else __builtin_memcpy(&v,reinterpret_cast<const uint8_t*>(rows)+4*(i-10),4);
        return v;
    }
};
}
