#pragma once
#include <atomic>
#include <stdint.h>

// Diagnostic only. Single serial task writes. One bounded snapshot per
// supervisor tick, no retry. A race leaves a zero (unknown) row.
// Timestamps and cumulative byte count are modulo 2^32. Compare adjacent
// samples only. A cycle ends after session handling, before mutex release.
namespace m2rx {
constexpr uint32_t Offset=5356, Magic=0x4d325831, Words=40;
using Word=std::atomic<uint32_t>;
static_assert(Word::is_always_lock_free);
enum Phase : uint32_t { Waiting=1, Reading=2, Done=3 };
struct Row {
    uint32_t sample, cycle, phase, start, locked, end, bytes, lastData, session, changed;
};
static_assert(sizeof(Row)==40);
class Trace {
    Word version{0}, cycle{0}, phase{0}, start{0}, locked{0}, end{0};
    Word bytes{0}, lastData{0}, session{0}, changed{0};
public:
    void begin(uint32_t now) {
        ++version;
        ++cycle;
        start=now;
        locked=0;
        phase=Waiting;
        ++version;
    }
    void acquired(uint32_t now) {
        ++version;
        locked=now;
        phase=Reading;
        ++version;
    }
    void finish(uint32_t now,uint32_t n,uint32_t current) {
        ++version;
        if(n){bytes+=n;lastData=now;}
        if(current!=session.load()){session=current;changed=now;}
        end=now;
        phase=Done;
        ++version;
    }
    template<class Clock> Row snapshot(Clock clock) const {
        const uint32_t v=version.load();
        if(v&1u)return {};
        Row r{clock(),cycle.load(),phase.load(),start.load(),locked.load(),end.load(),
              bytes.load(),lastData.load(),session.load(),changed.load()};
        return r.phase && version.load()==v ? r : Row{};
    }
};
inline Trace& trace(){ static Trace value; return value; }

template<unsigned Depth> struct Frozen {
    Row ring[Depth]{};
    uint32_t read(unsigned i,uint32_t first,uint32_t meta) const {
        if(i>=Words)return 0;
        if(!i)return meta==0x4d325231u ? Magic : 0;
        if(i<10)return meta;
        if(!first)return 0;
        const auto& row=ring[(first+(i-10)/10)%Depth];
        uint32_t word;
        __builtin_memcpy(&word,reinterpret_cast<const uint8_t*>(&row)+4*((i-10)%10),4);
        return word;
    }
};
}
