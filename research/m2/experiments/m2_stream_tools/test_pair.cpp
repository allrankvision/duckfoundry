// Offline session, lock and ordering checks on the temporary rt02 transport.
#include "../window_trace/platform.h"
#include "seriallink_transport.h"
extern "C" uint32_t m2AckClock() { return micros(); }

static void check(unsigned base, unsigned mode) {
    HardwareSerial uart;
    SerialLinkTransport transport(uart);
    auto& l = transport.link;
    l.st = seriallink::State::Established;
    l.txBase = base;
    l.nextSeq = 254;
    l.peerWnd = 4;
    l.splitPair = mode != 1;
    uint8_t state[262] = "\x93\x02\xaa" "duck_state" "\x91\xc4\xf6" "DQS2";
    uint8_t pair[263] = "\x93\x02\xa9" "duck_pair" "\x91\xc4\xf8";
    state[24] = pair[15] = 75;
    for (unsigned i=19; i<263; ++i) pair[i]=uint8_t(i);
    uint8_t reason=99;
    uint32_t packet[3]{};
    assert(transport.tryWritePacket(state,262,0,&reason,packet) && reason==0);
    assert(l.nextSeq==0 && l.allocated==2 && l.txCount==2);
    auto& tail=l.slots[(base+1)%4];
    if (mode==2) pair[15]++;
    if (mode==3) pair[9]++;
    if (mode==4) l.peerWnd=3;
    if (mode==5 || mode==6) l.flush(1);
    if (mode==6) l.retransmit();
    if (mode==7 || mode==8) atomic_inc(&transport.resets);
    if (mode==8) transport.ackReset(1);
    if (mode==9) l.st=seriallink::State::Idle;
    if (mode==10) {
        // A real second thread fails to enter the transport while it is held.
        std::lock_guard<std::timed_mutex> guard(transport.mutex.real);
        std::thread writer([&]{
            assert(!transport.tryWritePacket(pair,263,0,&reason,packet) && reason==2);
        });
        writer.join();
        assert(l.txCount==2 && tail.len==6 && !l.sharedPairs && l.allocated==2);
    }
    if (mode==11) {
        const uint8_t other=42;
        assert(transport.tryWritePacket(&other,1,0,&reason,packet));
    }
    const unsigned prior=l.txCount;
    const bool ok=transport.tryWritePacket(pair,263,0,&reason,packet);
    const bool merge=mode==0 || mode==10;
    const bool rejected=mode==4 || mode==7 || mode==8 || mode==9 || mode==11;
    assert(ok==!rejected && reason==(rejected ? (mode==4 || mode==11 ? 3 : 4) : 0));
    assert(l.sharedPairs==unsigned(merge) && tail.len==(merge?13:6));
    assert(!memcmp(tail.data,state+256,6));
    assert(l.txCount==prior+(ok?(merge?1:2):0));
    assert(l.allocated==l.txCount && l.nextSeq==l.txCount-2);
    if (ok) {
        Bytes assembled;
        for (unsigned i=0;i<l.txCount;++i) {
            const auto& s=l.slots[(base+i)%4];
            assembled.insert(assembled.end(),s.data,s.data+s.len);
        }
        assert(assembled.size()==525 && !memcmp(assembled.data(),state,262));
        assert(!memcmp(assembled.data()+262,pair,263));
    }
}

int main() {
    for (unsigned base=0; base<4; ++base)
        for (unsigned mode=0;mode<12;++mode) check(base,mode);
    std::puts("48 transport cases passed");
}
