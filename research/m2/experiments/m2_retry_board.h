// Frozen companion to M2W1. One writer (reportTask), no payload or extra lock.
#pragma once
#include <stdint.h>
namespace m2gates {
constexpr uint32_t Offset=4202, Magic=0x4d324731, Header=8, Width=7;
constexpr uint32_t Capacity=m2window::Capacity;
struct Row {
    uint32_t seq, tag, since, ackUs, preUs, postUs, flags;
};
static_assert(sizeof(Row)==4*Width);
struct Log {
    uint32_t count=0;
    Row rows[Capacity]{};
    Row* add(uint32_t seq,unsigned channel,unsigned attempt,uint8_t reason,
             uint32_t since,uint32_t ackUs) {
        if(attempt==1 && !reason) return nullptr;
        if(count>=Capacity) return nullptr;
        auto& r=rows[count++];
        r={seq,channel|(attempt<<8)|(uint32_t(reason)<<16),since,ackUs,0,0,0};
        return &r;
    }
    uint32_t read(uint32_t i,const m2window::Log& w,const uint8_t* startup) const {
        if(w.words[6] || count!=w.words[5] || i>=Header+count*Width) return 0;
        if(i>=4 && i<Header) {
            uint32_t value;
            __builtin_memcpy(&value,startup+4*(i-4),4);
            return value;
        }
        if(i<4) {
            const uint32_t head[]={Magic,Width,Capacity,count};
            return head[i];
        }
        uint32_t value;
        __builtin_memcpy(&value,reinterpret_cast<const uint8_t*>(rows)+4*(i-Header),4);
        return value;
    }
};
// Record only evaluated expressions, including short-circuit exits.
enum Result : uint32_t { Before=1, Newer, Offline, Session, Budget, Again };
struct Gate {
    Row* out;
    uint32_t preUs=0,postUs=0;
    bool newer=false,same=false,next=false;
    Result result=Before;
    void save(Result value) {
        if(!out) return;
        out->preUs=preUs;
        out->postUs=postUs;
        out->flags=uint32_t(value)|(uint32_t(newer)<<8)|(uint32_t(same)<<9);
    }
    bool before(bool retry) { if(!retry) save(Before); return retry; }
    bool offline() { result=Offline; return true; }
    bool changed() { result=Session; return true; }
    uint32_t elapsed(uint32_t t) { postUs=t; result=Budget; return t; }
    bool after(bool stop) {
        save(!stop ? Again : next ? Newer : result);
        return stop;
    }
};
}
