#pragma once
#include <stdint.h>

// Diagnostic only. A zero source is observable but not unique on the wire.
// commandMu protects receive, select and snapshot. Only the control thread
// writes adoptUs, once, before publishing it with a Zephyr atomic operation.
namespace m2terminal {
constexpr uint32_t Magic=0x4d325a31, Offset=4186, Words=12;
enum Flags : uint32_t { Seen=1, Selected=2, Adopted=4, Overwritten=8, Later=16, Duplicate=32 };
struct Trace {
    uint32_t flags=0, seq=0, session=0, reconnects=0, rxUs=0;
    uint32_t tick=0, pickUs=0, batch=0, adoptUs=0;
    atomic_t ready=ATOMIC_INIT(0);

    void receive(uint32_t id,uint32_t source,uint32_t link,uint32_t resets,uint32_t us) {
        if (flags) {
            flags |= Later;
            if (!(flags & Selected)) flags |= Overwritten;
            if (!source) flags |= Duplicate;
        } else if (!source) {
            seq=id; session=link; reconnects=resets; rxUs=us;
            flags=Seen;
        }
    }
    bool select(uint32_t id,uint32_t source,uint32_t rx,uint32_t frame,
                uint32_t us,uint32_t count) {
        if (flags!=Seen || source || id!=seq || rx!=rxUs || !count) return false;
        tick=frame; pickUs=us; batch=count; flags|=Selected;
        return true;
    }
    void adopted(uint32_t us) {
        adoptUs=us;
        atomic_set(&ready,1);
    }
    bool snapshot(uint32_t link,uint32_t resets,uint32_t *out) {
        if (!flags || link!=session || resets!=reconnects) return false;
        const bool done=atomic_get(&ready);
        out[0]=Magic; out[1]=flags|(done?uint32_t(Adopted):0u);
        out[2]=seq; out[3]=session; out[4]=reconnects; out[5]=rxUs;
        out[6]=tick; out[7]=pickUs; out[8]=batch; out[9]=done?adoptUs:0;
        out[10]=Words; out[11]=0;
        return true;
    }
};
}
