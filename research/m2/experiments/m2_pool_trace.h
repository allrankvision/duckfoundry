// Offline DISARM diagnostic only. The report task is the sole writer.
// The frozen M2W4 format is never an M2W1 acceptance record.
#pragma once
#include "m2_window_trace.h"

namespace m2pool {
constexpr uint32_t Magic = 0x4d325734u;
using m2window::Capacity;
using m2window::Width;
using m2window::Header;
using m2window::Attempt;

struct Log {
    // Kept rows (primary, auxiliary), pending call, then pairs of lost
    // rows, lost groups, earliest lost sequence. Two contiguous prefixes:
    // primary grows from the left and auxiliary from the right.
    uint32_t words[Header + Capacity * Width]{Magic};

    unsigned primary() const { return words[1] & 255; }
    unsigned auxiliary() const { return (words[1] >> 8) & 255; }
    uint32_t* row(unsigned i) { return words + Header + Width * i; }
    void invalidate() { words[0] = 0; }
    void omit(unsigned lane, uint32_t seq, unsigned n, bool earlier = false) {
        if (words[2+lane] > UINT32_MAX - n || words[4+lane] == UINT32_MAX)
            return invalidate();
        if (!words[4+lane] || earlier) words[6+lane] = seq;
        words[2+lane] += n;
        ++words[4+lane];
    }
    void record(uint32_t seq, unsigned channel, unsigned index, uint8_t reason,
                uint32_t expected, uint32_t startUs, uint32_t returnedUs,
                const m2window::Snapshot& state) {
        const unsigned pending = words[1] >> 16;
        const unsigned previous = pending >> 7;
        const unsigned limit = (!channel || channel == 2 || channel == 6) ? 4 : 3;
        if (seq < 3000 || words[0] != (pending ? seq : Magic) || channel >= 13 ||
            !index || index > limit || reason == 4 || reason > 5 ||
            index != (pending & 7) + 1 ||
            (pending && (((pending >> 3) & 15) != channel ||
                         (previous != 3 && (channel || !previous || previous > 2)))))
            return invalidate();
        if (index == 1 && !reason) return;
        // While unpublished the magic word pins the sequence even if
        // neither lane has space left for a tentative row.
        words[0] = seq;
        const unsigned lane = channel != 0;
        words[1] = (words[1] & 65535) | ((index | channel << 3 | unsigned(reason) << 7) << 16);
        if (words[4+lane] || primary() + index + (lane ? auxiliary() : 0) > Capacity)
            return;
        // A single new primary attempt can displace at most one whole
        // auxiliary group. Its last index gives its length without a scan.
        if (!lane && primary() + auxiliary() + index > Capacity) {
            if (!auxiliary()) return invalidate();
            auto* last = row(Capacity - auxiliary());
            const unsigned n = (last[1] >> 8) & 255;
            if (!n || n > 4 || n > auxiliary() || !(last[1] & 255))
                return invalidate();
            omit(1, last[0], n, true);
            __builtin_memset(last, 0, sizeof(Attempt) * n);
            words[1] -= n << 8;
        }
        const unsigned pos = lane ? Capacity - auxiliary() - index : primary() + index - 1;
        if (index > 1 && row(lane ? pos + 1 : pos - 1)[0] != seq)
            return invalidate();
        const uint32_t tag = channel | (index << 8) | (uint32_t(reason) << 16);
        const Attempt value{seq, tag, expected, startUs, returnedUs, state};
        __builtin_memcpy(row(pos), &value, sizeof(value));
    }
    void finish(uint32_t seq, unsigned channel, unsigned n, uint8_t reason) {
        if (channel >= 13 || !n || n > 4 || seq < 3000) return invalidate();
        if (n == 1 && !reason && !(words[1] >> 16)) return;
        if (words[0] != seq || (words[1] >> 16) != (n | channel << 3 | unsigned(reason) << 7))
            return invalidate();
        words[0] = Magic;
        words[1] &= 65535;
        const unsigned lane = channel != 0;
        if (words[4+lane]) return omit(lane, seq, n);
        const unsigned gap = Capacity - primary() - auxiliary();
        if (n > gap) {
            // Roll back only the tentative rows. All later groups of this
            // lane are counted as omitted, even when a shorter one would fit.
            if (gap) __builtin_memset(row(primary()), 0, gap * sizeof(Attempt));
            return omit(lane, seq, n);
        }
        if (row(lane ? Capacity - auxiliary() - n : primary() + n - 1)[0] != seq)
            return invalidate();
        words[1] += n << (8 * lane);
    }
    uint32_t read(uint32_t i) const {
        return words[0] == Magic && !(words[1] >> 16) && i < Header + Capacity * Width
            ? words[i] : 0;
    }
};
static_assert(sizeof(Log) == sizeof(m2window::Log), "same frozen storage");
}  // namespace m2pool
