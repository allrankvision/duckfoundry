#pragma once
#include <stdint.h>
#include <stddef.h>

// Single owner: the ordinary RPC update thread. Hold at most one complete
// diagnostic response, never a command or a prefix waiting for the next write.
namespace m2reply {
struct Slot {
    static constexpr uint32_t MaxAgeMs = 75;
    uint8_t data[256]{};
    size_t size = 0;
    uint32_t session = 0;
    uint32_t since = 0;
    uint32_t sent = 0, expired = 0, invalidated = 0, rejected = 0, failed = 0;

    bool offer(const uint8_t* src, size_t n, uint32_t sid, uint32_t now) {
        if (size || !src || !n || n > sizeof(data)) {
            ++rejected;
            return false;
        }
        __builtin_memcpy(data, src, n);
        session = sid;
        since = now;
        size = n;
        return true;
    }

    template<class Try> void service(uint32_t sid, uint32_t now, Try send) {
        if (!size) return;
        if (sid != session) ++invalidated;
        else if (uint32_t(now - since) >= MaxAgeMs) ++expired;
        else {
            const uint8_t reason = send(data, size, session);
            if (!reason) ++sent;
            else if (reason <= 3) return; // write lock, link lock or capacity
            else if (reason == 4) ++invalidated;
            else ++failed; // short/ambiguous write: never repeat
        }
        size = 0;
    }
};
}
