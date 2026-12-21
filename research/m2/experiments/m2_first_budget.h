#pragma once
#include "m2_cycle_budget.h"

// One control-task writer. Published by the J1 seal AFTER the final push.
// The report task may already have refused the next frame when this row arrives.
namespace m2first {
constexpr uint32_t Offset=m2budget::Offset+m2budget::Words, Words=20;
constexpr uint32_t Magic=0x4d324a32, Depth=8, First=m2budget::First;
struct Trace {
    m2budget::Row ring[Depth]{};
    uint32_t last=First-1, noticed=0;
    bool broken=false;

    void push(const m2budget::Row& row, uint32_t refusal) {
        if(broken)return;
        if((noticed && noticed!=refusal) ||
           (refusal && (refusal<First || refusal>row.seq+1))){
            broken=true;
            return;
        }
        noticed=refusal;
        // Check before replacing a slot, including the exact wrap boundary.
        if(refusal && refusal<=last)return;
        if(row.seq!=last+1){broken=true;return;}
        ring[row.seq%Depth]=row;
        last=row.seq;
    }

    uint32_t read(unsigned i, const uint8_t* boot, uint32_t refusal, uint32_t finalSeq,
                  const m2budget::Trace& budget) const {
        if(i>=Words || !budget.sealed.load() || budget.broken ||
           First+budget.count-1!=finalSeq || broken || last>finalSeq ||
           (noticed && noticed!=refusal) || (refusal && (refusal<First || refusal>last)) ||
           (last<finalSeq && !noticed))return 0;
        const bool retained=refusal && last-refusal<Depth;
        if(retained && ring[refusal%Depth].seq!=refusal)return 0;
        if(i<6){
            const uint32_t h[]={Magic,retained?refusal:0,refusal,last,finalSeq,Depth};
            return h[i];
        }
        uint32_t value=0;
        if(i<10)__builtin_memcpy(&value,boot+4*(i-6),4);
        else if(retained){
            const auto* data=reinterpret_cast<const uint8_t*>(&ring[refusal%Depth]);
            __builtin_memcpy(&value,data+4*(i-10),4);
        }
        return value;
    }
};
}
