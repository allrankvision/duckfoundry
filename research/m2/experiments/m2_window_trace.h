// Frozen, sparse diagnostics for the archived DISARM report task only.
// The link task owns Progress under the transport mutex. Only reportTask
// appends to Log, after both locks have been released. No payload is retained.
#pragma once
#include <stdint.h>

namespace m2window {
struct Progress {
    uint32_t polls, pollMs, acknowledged, ackMs, credits, creditMs;
};
struct Snapshot {
    uint32_t session, lockedUs, bytes, geometry, queue;
    Progress progress;
    uint32_t retransmits, sentFrames;
};
struct Attempt {
    uint32_t seq, tag, expected, startUs, returnedUs;
    Snapshot state;
};
constexpr uint32_t Magic = 0x4d325731u;  // M2W1
constexpr unsigned Capacity = 96, Width = 18, Header = 8;
static_assert(sizeof(Attempt) == Width * sizeof(uint32_t), "M2W1 layout");
struct Log {
    // Header + rows are read by index only after the existing detailFrozen barrier.
    uint32_t words[Header + Capacity * Width]{Magic, Capacity, Width};
    void record(uint32_t seq, unsigned channel, unsigned index, uint8_t reason,
                uint32_t expected, uint32_t startUs, uint32_t returnedUs,
                const Snapshot& state) {
        ++words[3];  // all calls, including ordinary first-try successes
        if (index == 1 && !reason) return;
        if (reason) ++words[4];
        if (words[5] >= Capacity) {
            if (!words[6]) words[7] = seq;
            ++words[6];  // explicitly incomplete, never overwrite the first evidence
            return;
        }
        const unsigned offset = Header + Width * words[5]++;
        const uint32_t tag = channel | (index << 8) | (uint32_t(reason) << 16);
        const Attempt row{seq, tag, expected, startUs, returnedUs, state};
        __builtin_memcpy(words + offset, &row, sizeof(row));
    }
    uint32_t read(uint32_t i) const {
        return i < Header + Width * words[5] ? words[i] : 0;
    }
};
}  // namespace m2window
