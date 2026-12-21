#pragma once
#include <array>
#include <stdint.h>

// M2P1 is a read-only diagnostic on the staged DISARM build. Include after
// readCapture. Neither binding nor page requests refresh the command path.
namespace m2page {
constexpr uint32_t Header = 32, Limit = 40;
constexpr uint32_t Q = 135, W = 277, C = 2013, B = m2capture::Offset;
using Reply = std::array<uint8_t, Header + 4 * Limit>;
static_assert(Q + m2rt::Words == W && W + windowWords == C, "M2P1 layout");
static_assert(sizeof(Reply) == 192, "M2P1 reply");

inline uint32_t get(const uint8_t *p) {
    return uint32_t(p[0]) | (uint32_t(p[1]) << 8) |
           (uint32_t(p[2]) << 16) | (uint32_t(p[3]) << 24);
}

inline bool bound(const uint8_t *tag) {
    if (readCapture(B) != m2capture::Magic || readCapture(B + 8) != 2999) return false;
    for (unsigned i = 0; i < 4; ++i)
        if (readCapture(B + 1 + i) != get(tag + 4 * i)) return false;
    return true;
}

// Validate lengths against published counts, never against zero-filled
// storage. A page may not straddle two independently validated blocks.
inline bool validSpan(uint32_t start, uint32_t count) {
    if (!count || count > Limit || start < Q) return false;
    uint32_t end;
    if (start < W) {
        if (readCapture(Q) != 0x4d325131u) return false;
        end = W;
    } else if (start < C) {
        if (readCapture(W) != m2window::Magic) return false;
        const auto rows = readCapture(W + 5);
        if (rows > m2window::Capacity || readCapture(W + 6) || readCapture(W + 7))
            return false;
        end = W + m2window::Header + m2window::Width * rows;
    } else if (start < B) {
        if (readCapture(C) != 0x4d324331u) return false;
        const auto writes = readCapture(C + 5);
        if (writes > m2consume::Capacity || readCapture(C + 6) != m2consume::Capacity ||
            readCapture(C + 7) || readCapture(C + 8)) return false;
        end = C + m2consume::Header + m2consume::W * writes +
              m2consume::T * m2consume::Capacity;
    } else {
        end = B + m2capture::Width;
    }
    return start < end && count <= end - start;
}

inline Reply read(MsgPack::bin_t<uint8_t> request) {
    if (request.size() != Header) return {};
    const auto *p = request.data();
    if (__builtin_memcmp(p, "M2P1", 4) || !get(p + 20)) return {};
    const auto start = get(p + 24), count = get(p + 28);
    if (!bound(p + 4) || !validSpan(start, count)) return {};
    Reply reply{};
    for (uint32_t i = 0; i < count; ++i) {
        const auto word = readCapture(start + i);
        for (unsigned j = 0; j < 4; ++j)
            reply[Header + i * 4 + j] = uint8_t(word >> (8 * j));
    }
    if (!bound(p + 4)) return {};
    __builtin_memcpy(reply.data(), p, Header);
    return reply;
}
} // namespace m2page
