#pragma once
#include <stdint.h>

// M2B1, diagnostic capture association only. This data cannot grant authority
// or identify a device. No dynamic allocation and no second link mutex.
namespace m2capture {
constexpr uint32_t Magic = 0x4d324231u, Offset = 3239, Width = 14;
struct Rates {
    uint32_t samples = 0, first = 0, last = 0, changes = 0, invalid = 0;
    void observe(uint32_t rate, bool same) {
        if (!samples) first = rate;
        else if (last != rate) ++changes;
        ++samples;
        last = rate;
        if (!same || !rate) ++invalid;
    }
};
// Single writer is the report task, inside the transport's existing mutex.
// Readers only after the task has published detailFrozen.
inline Rates& rates() {
    static Rates value{};
    return value;
}

struct Capture {
    uint32_t words[9]{};
    bool closed = false;
    // Bind once under commandMu. No change to latest command, host heartbeat,
    // pulse counters, bus power or control link registration.
    uint32_t bind(const uint8_t* tag, unsigned length, uint32_t session,
                  uint32_t reconnects, uint32_t us) {
        if (closed || words[0] || session == UINT32_MAX || length != 16 || !tag)
            return 0;
        uint32_t tmp[4];
        __builtin_memcpy(tmp, tag, sizeof(tmp));
        if (!(tmp[0] | tmp[1] | tmp[2] | tmp[3])) return 0;
        __builtin_memcpy(words+1, tmp, sizeof(tmp));
        words[5] = session;
        words[6] = reconnects;
        words[7] = us;
        return words[0] = Magic;
    }
    // Called even if the host never sent a tag. The reservation becomes
    // immutable at the last tick BEFORE the first traced callback.
    void close(uint32_t seq) {
        if (closed) return;
        closed = true;
        words[8] = seq;
    }
    uint32_t read(uint32_t i, uint32_t session, uint32_t reconnects, const Rates& r) const {
        if (!closed || !words[0] || words[5] != session || words[6] != reconnects)
            return 0;
        if (i < 9) return words[i];
        if (i == 9) return r.samples;
        if (i == 10) return r.first;
        if (i == 11) return r.last;
        if (i == 12) return r.changes;
        if (i == 13) return r.invalid;
        return 0;
    }
};
} // namespace m2capture
