#pragma once
#include "m2_slot_window.h"

// Read-only alternative view of the same frozen ring. Never run under commandMu.
// M2C2 stays available at its original offset, including out-of-range values.
namespace m2compact {
constexpr uint32_t Magic=0x4d324333, Width=4;
constexpr uint32_t Offset=m2slot::Offset+m2slot::Header+m2slot::Capacity*m2slot::Width;

inline uint32_t encode(const m2slot::Event& row,uint32_t expected,uint32_t last){
    const uint32_t dt=row.at-row.begin;
    if(row.event!=expected || dt>65535u || row.batch>255u ||
       (row.tick && last-row.tick>=m2slot::Capacity))return UINT32_MAX;
    const uint32_t back=row.tick?1u+last-row.tick:0u;
    return dt | (back<<16) | (row.batch<<24);
}

inline uint32_t read(const m2slot::Trace& log,uint32_t i,const uint8_t *boot,uint32_t finalTick){
    if(i<m2slot::Header){
        const uint32_t word=log.read(i,boot,finalTick);
        if(i==0 && word==m2slot::Magic)return Magic;
        if(i==2 && word==m2slot::Width)return Width;
        return word;
    }
    const uint32_t count=log.read(3,boot,finalTick);
    i-=m2slot::Header;
    if(i>=count*Width)return 0;
    const uint32_t index=log.end-count+i/Width;
    const auto& row=log.rows[index%m2slot::Capacity];
    switch(i%Width){
        case 0:return encode(row,index+1,log.last);
        case 1:return row.at;
        case 2:return row.command;
        default:return row.source;
    }
}
}
