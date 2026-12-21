// Synthetic frozen page endpoint. No serial transport or external client.
#include <array>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "m2_pool_trace.h"

namespace m2rt { constexpr unsigned Words=142; }
namespace m2capture { constexpr unsigned Magic=0x4d324231, Offset=3239, Width=14; }
namespace m2consume { constexpr unsigned Capacity=64, W=10, T=9, Header=10; }
namespace MsgPack { template<class T> using bin_t=std::vector<T>; }
constexpr unsigned windowWords=1736;
m2pool::Log capture;
bool disconnect=false, bound=true;
uint32_t readCapture(uint32_t i) {
    if (i>=277 && i<2013) {
        if (disconnect) bound=false;
        return capture.read(i-277);
    }
    if (!bound) return 0;
    if (i==3239) return m2capture::Magic;
    if (i==3247) return 2999;
    if (i>3239 && i<=3243) return i-3239;
    return 0;
}
#include "pages.h"

int main() {
    uint32_t seq, ch, index, reason, final, t;
    while (std::scanf("%u%u%u%u%u%u",&seq,&ch,&index,&reason,&final,&t)==6) {
        m2window::Snapshot s{};
        if (reason!=1 && reason!=2) {
            s.session=17;
            s.lockedUs=t+10;
            s.bytes=128u<<16 | (reason==3 ? 0u : 256u);
            s.geometry=0x40100;
            s.queue=reason==3 ? 0x03040404 : 0x03040303;
            s.progress={t,t,t,t,t,t};
            s.retransmits=s.sentFrames=t;
        }
        capture.record(seq,ch,index,reason,17,t,t+20,s);
        if (index>1 || reason) assert(!capture.read(0));
        if (final) capture.finish(seq,ch,index,reason);
    }
    if (!capture.read(0)) return 2;
    assert(!capture.read(windowWords));
    assert(!m2page::validSpan(277,0) && !m2page::validSpan(277,41));
    assert(!m2page::validSpan(2012,2) && !m2page::validSpan(276,2));
    assert(m2page::validSpan(2012,1));
    using Request=MsgPack::bin_t<uint8_t>;
    Request req(32);
    std::memcpy(req.data(),"M2P1",4);
    auto set=[&](unsigned i,unsigned v) {
        for(unsigned k=0;k<4;k++) req[i+ k]=uint8_t(v>>(k*8));
    };
    for(unsigned k=1;k<=4;k++) set(4*k,k);
    const m2page::Reply reject{};
    for(unsigned pass=0;pass<2;pass++) {
        for(unsigned i=0;i<windowWords;i+=40) {
            set(20,1+pass*44+i/40);
            set(24,277+i);
            set(28,windowWords-i<40 ? windowWords-i : 40);
            const auto reply=m2page::read(req);
            assert(reply!=reject);
            assert(std::fwrite(reply.data(),reply.size(),1,stdout)==1);
        }
    }
    req[4]^=1;
    assert(m2page::read(req)==reject);
    req[4]^=1;
    disconnect=true;
    assert(m2page::read(req)==reject);
}
