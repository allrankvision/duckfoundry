#pragma once
#include <stdint.h>

// The report task publishes only the first FINAL primary refusal. The
// supervisor owns the ring. Readers wait for linkFrozen and detailFrozen.
// Neither writer touches a UART, allocates memory or waits for another task.
namespace m2incident {
constexpr uint32_t Magic = 0x4D324931u, Offset = 3253, Header = 8;
constexpr uint32_t Capacity = 40, Width = 18, After = 12, Start = 3000;
enum Reason : uint32_t { Rejected=1, Replaced=2, Old=4, Incoming=8, Gap=16, SourceOrder=32 };
struct Tick {
    uint32_t seq, start, take, offBegin, offEnd, sample, check;
    uint32_t batch, command, source, rx;
    uint32_t prior, priorSource, priorCheck, flags; // prior seen, got, link continuous
    uint32_t session, reconnects, rejected;
};
static_assert(sizeof(Tick) == 4 * Width, "M2I1 row");

struct Log {
    atomic_t refused = ATOMIC_INIT(0);
    Tick ticks[Capacity]{};
    uint32_t count=0, next=0, trigger=0, cause=0, last=0;
    bool done=false;

    void reject(uint32_t seq) {
        if (seq >= Start && !atomic_get(&refused)) atomic_set(&refused, seq);
    }
    void push(Tick row, bool final) {
        if (done) return;
        row.rejected=uint32_t(atomic_get(&refused));
        if (!trigger) {
            const bool seen = row.flags & 1u, got = row.flags & 2u;
            if (row.rejected) cause |= Rejected;
            if (row.batch > 1) cause |= Replaced;
            if (seen && (row.check-row.priorSource >= 75000u ||
                         row.check-row.priorCheck >= 75000u)) cause |= Old;
            if (got && row.check-row.source >= 75000u) cause |= Incoming;
            if (seen && got && row.command-row.prior != 1u) cause |= Gap;
            if (seen && got && int32_t(row.source-row.priorSource)<=0) cause |= SourceOrder;
            if (cause) trigger=row.seq;
        }
        ticks[next]=row;
        next=(next+1)%Capacity;
        if (count<Capacity) ++count;
        last=row.seq;
        if (final || (trigger && last-trigger>=After)) done=true;
    }

    // The header also carries the final probe tick so truncated tails can be
    // distinguished from an incomplete copy. Row order is chronological.
    uint32_t read(uint32_t i, uint32_t finalTick) const {
        if (!done || !count || finalTick<last) return 0;
        if (i<Header) {
            const uint32_t h[]={Magic,Capacity,Width,count,trigger,cause,last,finalTick};
            return h[i];
        }
        i-=Header;
        if (i>=count*Width) return 0;
        const uint32_t row=(Capacity+next-count+i/Width)%Capacity;
        uint32_t value;
        __builtin_memcpy(&value, reinterpret_cast<const uint8_t*>(ticks+row)+4*(i%Width), 4);
        return value;
    }
};
} // namespace m2incident
