#pragma once
#include <stdint.h>

// Single boot, one contiguous capture. commandMu serializes reservations.
// Each reserved row has one writer. Zephyr atomic operations publish the
// completed rows; a delayed callback leaves the entire result unreadable.
namespace m2consume {
constexpr uint32_t Start = 3000, Capacity = 64, Header = 10, W = 8, T = 11;
struct Write {
    uint32_t event, seq, sourceUs, entryUs, beforeLockUs, rxUs, session, reconnects;
};
struct Take {
    uint32_t event, tick, startUs, beforeLockUs, takeUs, batch, selectedEvent,
             acceptedSeq, adoptUs, flags, session;
};
static_assert(sizeof(Write) == W * 4 && sizeof(Take) == T * 4, "M2C1 layout");

struct Log {
    uint32_t h[Header]{0x4d324331u, Capacity, W, Capacity, T};
    Write writes[Capacity]{};
    Take takes[Capacity]{};
    atomic_t completed = ATOMIC_INIT(0), sealed = ATOMIC_INIT(0);
    bool active = false;
    uint32_t latest = 0;

    Write *reserveWrite() {
        if (!active) return nullptr;
        latest = ++h[9];
        if (h[5] == Capacity) {
            if (!h[7]) h[8] = latest;
            ++h[7];
            return nullptr;
        }
        Write *row = writes + h[5]++;
        row->event = latest;
        return row;
    }

    Take *reserveTake(uint32_t tick, bool got) {
        if (!active) {
            if (tick == Start - 1 && !h[6]) active = true;
            return nullptr;
        }
        Take *row = takes + h[6]++;
        row->event = ++h[9];
        row->selectedEvent = got ? latest : 0;
        if (h[6] == Capacity) active = false;
        return row;
    }

    uint32_t read(uint32_t i) {
        if (!atomic_get(&sealed) || uint32_t(atomic_get(&completed)) != h[5]) return 0;
        if (i < Header) return h[i];
        i -= Header;
        uint32_t word;
        if (i < W * h[5]) {
            __builtin_memcpy(&word, reinterpret_cast<const uint8_t*>(writes) + 4*i, 4);
        } else {
            i -= W * h[5];
            if (i >= T * h[6]) return 0;
            __builtin_memcpy(&word, reinterpret_cast<const uint8_t*>(takes) + 4*i, 4);
        }
        return word;
    }
};
}
