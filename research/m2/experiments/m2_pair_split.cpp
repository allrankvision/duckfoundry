// Offline, single writer only. Real archived Link, synthetic payloads.
// No changes to the runtime sender or the service registration.
#ifdef NDEBUG
#error Assertions are required for this standalone offline test
#endif
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include <MsgPack.h>
#include "link.h"

using Bytes = std::vector<uint8_t>;
using Wire = std::vector<Bytes>;
using seriallink::Link;

static Bytes message(const std::string& method, unsigned length, int seed) {
    MsgPack::bin_t<uint8_t> body(length);
    for (size_t i = 0; i < length; ++i) body[i] = uint8_t(seed + i);
    MsgPack::Packer p;
    p.serialize(MsgPack::arr_size_t(3), 2, method);
    p.serialize(MsgPack::arr_size_t(1), body);
    return Bytes(p.data(), p.data() + p.size());
}

struct Peer {
    Wire up, down;
    static void send(void* ctx, const uint8_t* data, size_t n) {
        static_cast<Wire*>(ctx)->emplace_back(data, data+n);
    }
    Link a{send, &up}, b{send, &down};
    Bytes received;
    unsigned t = 0;
    static void transfer(Wire& wire, Link& peer, unsigned time) {
        for (const auto& bytes : wire) peer.onRx(bytes.data(), bytes.size(), time);
        wire.clear();
    }
    void read(size_t cap) {
        uint8_t buf[1024];
        size_t n = b.read(buf, std::min(sizeof(buf),cap));
        received.insert(received.end(), buf, buf+n);
    }
    void advance(unsigned steps) {
        for (unsigned i = 0; i < steps; ++i, ++t) {
            a.poll(t);
            transfer(up,b,t);
            read(1024);
            b.poll(t);
            transfer(down,a,t);
        }
    }
    Peer() {
        a.begin(101,0);
        b.begin(404,0);
        advance(25);
        assert(a.maxPayload()==256 && a.sendWindow()==4 && a.writable()==1024);
    }
    void write(const Bytes& bytes) {
        assert(a.writable()>=bytes.size());
        assert(a.write(bytes.data(),bytes.size())==bytes.size());
    }
};

// Preflight both writes. A failure must leave all slots for the primary.
static bool enqueue(Peer& p, const Bytes& bytes, unsigned cut) {
    if (bytes.size()!=525 || (cut!=262 && cut!=269 && cut!=512) ||
        p.a.maxPayload()!=256 || p.a.sendWindow()!=4) return false;
    const unsigned slots=(cut+255)/256+(bytes.size()-cut+255)/256;
    if (p.a.writable()<slots*256) return false;
    Bytes first(bytes.begin(),bytes.begin()+cut), tail(bytes.begin()+cut,bytes.end());
    p.write(first);
    p.write(tail);
    return true;
}

static void pressure(unsigned used) {
    Peer p;
    const auto state=message("duck_state",246,11);
    const auto pair=message("duck_pair",248,29);
    Bytes both(state), expected(used*256,77);
    both.insert(both.end(),pair.begin(),pair.end());
    if (used) p.write(expected);
    size_t before=p.a.writable();
    assert(!enqueue(p,both,268) && p.a.writable()==before);
    bool accepted=enqueue(p,both,269);
    assert(accepted==(used<=1));
    if (accepted) expected.insert(expected.end(),both.begin(),both.end());
    else {
        assert(p.a.writable()==before);
        if (before>=state.size()) {
            p.write(state);
            expected.insert(expected.end(),state.begin(),state.end());
        }
    }
    p.advance(50);
    assert(p.received==expected && p.a.writable()==1024);
}

// At an empty four-slot window enqueue two whole messages as one byte
// stream. Cut only on a precomputed boundary, never wait between writes.
// With a live producer the whole operation would need one session/lock.
static void trial(unsigned cut, unsigned ack, unsigned drain, bool retry) {
    Peer p;
    const auto state=message("duck_state",246,11);
    const auto pair=message("duck_pair",248,29);
    const auto next=message("duck_state",246,53);
    assert(state.size()==262 && pair.size()==263 && next.size()==262);
    Bytes bytes(state);
    bytes.insert(bytes.end(),pair.begin(),pair.end());
    assert(enqueue(p,bytes,cut));
    p.a.poll(p.t);
    size_t segments=p.up.size();
    assert(segments==(cut==262 ? 4u : 3u));
    assert(ack<=segments);
    size_t main_wire=p.up[0].size()+p.up[1].size();
    if (retry) {
        // Lose the entire return path. Receiver already has all the
        // bytes. Repeated DATA must not duplicate any part of a message.
        Wire first=p.up;
        Peer::transfer(p.up,p.b,p.t);
        p.b.poll(p.t);
        p.down.clear();
        p.t+=251;
        p.a.poll(p.t);
        assert(p.up==first && p.a.stats().retransmits>0);
        p.advance(50);
        assert(p.received==bytes && p.a.writable()==1024);
        return;
    }
    if (ack) {
        for (unsigned i=0; i<ack; ++i) p.b.onRx(p.up[i].data(),p.up[i].size(),p.t);
        p.up.erase(p.up.begin(),p.up.begin()+ack);
        p.read(drain);
        // One peer frame returns the actual cumulative ACK and receive credit.
        const uint8_t marker=42;
        assert(p.b.write(&marker,1)==1);
        p.b.poll(p.t);
        Peer::transfer(p.down,p.a,p.t);
        uint8_t one=0;
        assert(p.a.read(&one,1)==1 && one==marker);
    }
    const size_t room=p.a.writable();
    const bool accepted=room>=next.size();
    if (accepted) {
        p.write(next);
        bytes.insert(bytes.end(),next.begin(),next.end());
    }
    p.advance(50);
    assert(p.received==bytes && p.a.writable()==1024);
    assert(!p.a.stats().rxErrors && !p.b.stats().rxErrors);
    std::printf("%u,%zu,%zu,%u,%u,%zu,%u\n",cut,segments,main_wire,ack,drain,room,unsigned(accepted));
}

int main() {
    for (unsigned used=0;used<=4;++used) pressure(used);
    std::puts("cut,segments,wire_through_state,ack,drain,room,next");
    for (unsigned cut : {262u,269u,512u}) {
        for (unsigned ack=0;ack<=(cut==262 ? 4u : 3u);++ack)
            for (unsigned drain : {0u,1u,255u,256u,262u,525u})
                trial(cut,ack,drain,false);
        trial(cut,0,0,true);
    }
}
