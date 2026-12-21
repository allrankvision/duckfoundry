#pragma once
#include <stdint.h>

// One report writer under the same transport lock as Rates::observe.
// Only read after the existing link and report freeze barriers.
namespace m2identity {
constexpr uint32_t Magic=0x4d324c31u, Offset=5346, Words=10;
struct Log {
    uint32_t count=0, generation=0, board=0, router=0, changed=0;
    void observe(uint32_t session,uint32_t local,uint32_t peer){
        if(count==UINT32_MAX){changed=1;return;}
        if(!count){generation=session;board=local;router=peer;}
        else if(session!=generation || local!=board || peer!=router)changed=1;
        ++count;
    }
    uint32_t read(unsigned index,const uint8_t* boot) const {
        if(!count || index>=Words)return 0;
        if(index<6){
            const uint32_t h[]={Magic,count,generation,board,router,changed};
            return h[index];
        }
        uint32_t v;
        __builtin_memcpy(&v,boot+4*(index-6),4);
        return v;
    }
};
inline Log& log(){
    static Log value{};
    return value;
}
}
