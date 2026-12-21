#pragma once
#include <atomic>
#include <stdint.h>

// All mutations occur under commandMu. Freeze once, independently of M2I1.
// The final tick is known only after the supervisor has released commandMu.
// On the next pick trim callbacks between the final pick and link freeze.
namespace m2slot {
constexpr uint32_t Magic=0x4d324332, Offset=5456, Header=20, Width=7, Capacity=64;
constexpr uint32_t First=3000, EarlyEnd=3063, After=8;
struct Event {
    uint32_t event,tick,at,begin,command,source,batch; // tick zero denotes a write
};
static_assert(sizeof(Event)==4*Width);
struct Trace {
    Event rows[Capacity]{};
    uint32_t total=0,end=0,last=0,prior=0,priorEvent=0,anchor=0,trigger=0,target=0;
    uint32_t invalid=0,foreign=0,sid=0,reconnects=0,pending=0,errors=0;
    std::atomic<uint32_t> sealed{0};

    void push(uint32_t tick,uint32_t at,uint32_t begin,uint32_t cmd,uint32_t src,uint32_t batch){
        if(total==UINT32_MAX){errors|=1;return;}
        rows[total%Capacity]={total+1,tick,at,begin,cmd,src,batch};
        ++total;
    }

    void reject(bool stale){
        if(last && !sealed.load())++(stale?foreign:invalid);
    }

    void write(uint32_t cmd,uint32_t src,uint32_t entry,uint32_t rx,uint32_t session,uint32_t links){
        if(!last || sealed.load())return;
        if(sid!=session || links!=reconnects)errors|=2;
        ++pending;
        push(0,rx,entry,cmd,src,0);
    }

    void pick(uint32_t tick,uint32_t start,uint32_t at,uint32_t batch,bool got,
              uint32_t cmd,uint32_t src,uint32_t session,uint32_t links,bool frozen){
        if(sealed.load() || tick<First-1)return;
        if(tick==First-1 && !last){
            last=tick;sid=session;reconnects=links;
            return;
        }
        if(tick!=last+1 || sid!=session || links!=reconnects)errors|=4;
        if(frozen){
            sealed.store(1);
            return;
        }
        if(batch!=pending || got!=(batch!=0))errors|=8;
        pending=0;
        last=tick;
        push(tick,at,start,cmd,src,batch);
        end=total;
        if(got){
            if(!trigger && tick>EarlyEnd && priorEvent && cmd-prior!=1u){
                trigger=tick;target=end;anchor=priorEvent;
            }
            prior=cmd;priorEvent=end;
        }
        if(trigger && tick-trigger==After)sealed.store(1);
    }

    uint32_t read(uint32_t i,const uint8_t *boot,uint32_t finalTick) const {
        if(!sealed.load() || !end || last>finalTick ||
           (last<finalTick && (!trigger || last-trigger!=After)))return 0;
        const uint32_t start=total>Capacity?total-Capacity:0;
        const uint32_t count=start<end?end-start:0;
        if(i<16){
            const uint32_t flags=errors | ((trigger && anchor<=start)?16u:0u) |
                                 (!count?32u:0u);
            const uint32_t h[]={Magic,Capacity,Width,count,end,trigger,target,anchor,
                                last,finalTick,invalid,foreign,sid,reconnects,flags,After};
            return h[i];
        }
        uint32_t word;
        if(i<Header)__builtin_memcpy(&word,boot+4*(i-16),4);
        else {
            i-=Header;
            if(i>=count*Width)return 0;
            auto p=reinterpret_cast<const uint8_t*>(rows+(start+i/Width)%Capacity);
            __builtin_memcpy(&word,p+4*(i%Width),4);
        }
        return word;
    }
};
}
