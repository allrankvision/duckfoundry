// Disposable host-only Link with private fields exposed by the test builder.
#include "link.h"
#include <cassert>
#include <cstring>
#include <vector>

using namespace seriallink;
static void discard(void*, const uint8_t*, size_t) {}

using Packets = std::vector<std::vector<uint8_t>>;
static void record(void* ctx, const uint8_t* data, size_t n) {
    static_cast<Packets*>(ctx)->emplace_back(data, data+n);
}

int main() {
    const uint8_t mainPacket[262] = "\x93\x02\xaa" "duck_state" "\x91\xc4\xf6";
    const uint8_t diag[130] = "\x93\x02\xb0" "duck_diagnostics" "\x91\xc4\x6c";
    for (unsigned base = 0; base < 4; ++base) {
        for (bool full : {false, true}) {
            Link link(discard, nullptr);
            link.st = State::Established;
            link.txBase = base;
            link.peerWnd = 4;
            link.allowFullTail = full;
            link.allowOpenTail = false;
            assert(link.write(mainPacket, 262) == 262);
            assert(!link.canAppendDiagnostic(diag, 130));
            assert(link.write(diag, 130) == 130);
            assert(link.txCount == 3 && !link.sharedTails);
            assert(link.slots[(base+1)%4].len == 6);
        }
        for (unsigned mode = 0; mode < 6; ++mode) {
            Packets packets;
            Link link(record, &packets);
            link.st = State::Established;
            link.peerWnd = 4;
            link.txBase = base;
            link.allowFullTail = mode != 1;
            link.allowOpenTail = base % 2 == 0;
            assert(link.write(mainPacket, 262) == 262);
            link.flush(100);
            assert(link.write(mainPacket, 262) == 262);
            assert(!link.writable() && link.txCount == 4 && link.txSent == 2);
            if (mode == 2) link.peerWnd = 3;
            if (mode == 3) link.st = State::Idle;
            if (mode == 4) link.flush(101);
            const auto length = mode == 5 ? 129u : 130u;
            assert(link.canAppendDiagnostic(diag, length) == (mode == 0));
            assert(link.write(diag, length) == (mode == 0 ? 130u : 0u));
            assert(link.nextSeq == 4 && link.txCount == 4 && !link.writable());
            auto& tail = link.slots[(base+3)%4];
            assert(tail.len == (mode == 0 ? 136 : 6));
            if (mode) continue;
            assert(!memcmp(tail.data+6, diag, 130));
            link.flush(102);
            assert(packets.size() == 4);
            const auto first = packets;
            packets.clear();
            link.retransmit();
            assert(!link.write(diag, 130));
            link.flush(103);
            assert(packets == first);
        }
        for (unsigned mode = 0; mode < 8; ++mode) {
            Link link(discard, nullptr);
            link.st = State::Established;
            link.peerWnd = 4;
            link.txBase = base;
            auto& tail = link.slots[(base+1)%4];
            if (mode == 1) {
                link.peerWnd = 1;
                assert(link.write(mainPacket, 262) == 256); // raw short write
                link.peerWnd = 4;
                assert(link.write(diag, 130) == 130 && !link.sharedTails);
                continue;
            }
            assert(link.write(mainPacket, 262) == 262);
            assert(tail.len == 6 && link.txCount == 2);
            if (mode == 2 || mode == 3) link.flush(100);
            if (mode == 3) {
                link.retransmit();
                assert(link.txSent == 0 && !tail.freshStateTail);
            }
            if (mode == 4) link.peerWnd = 2;
            if (mode == 5) link.st = State::Idle;
            uint8_t payload[130];
            memcpy(payload, diag, 130);
            if (mode == 6) payload[3] ^= 1;
            const size_t n = mode == 7 ? 129 : 130;
            const size_t wrote = link.write(payload, n);
            assert(!memcmp(tail.data, mainPacket+256, 6));
            if (!mode) {
                assert(wrote == n && link.txCount == 2 && link.sharedTails == 1);
                assert(tail.len == 136 && !memcmp(tail.data+6, diag, 130));
                assert(link.write(diag, 130) == 130 && link.txCount == 3);
                assert(link.sharedTails == 1 && tail.len == 136);
            } else {
                assert(wrote == ((mode == 4 || mode == 5) ? 0 : n));
                assert(!link.sharedTails && tail.len == 6);
            }
        }
    }
}
