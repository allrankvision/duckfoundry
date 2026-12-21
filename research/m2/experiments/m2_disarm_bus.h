#pragma once
#include <stddef.h>
#include <stdint.h>
#include <zephyr/sys/atomic.h>

// One staged sketch translation unit. No reset on reconnect or capture freeze.
namespace m2bus {
static atomic_t fault = ATOMIC_INIT(0);
static inline void reject() { atomic_set(&fault, 1); }
static inline bool failed() { return atomic_get(&fault) != 0; }

inline bool allowed(const uint8_t *p, size_t n) {
    if (!p || (n != 8 && n != 9 && n != 23)) return false;
    const bool prefix = n == 9;
    if (prefix) {
        if (*p++ != 0xff) return false;
        --n;
    }
    if (p[0] != 0xff || p[1] != 0xff || p[3] != n - 4) return false;
    uint8_t sum = 0;
    for (size_t i = 2; i < n; ++i) sum += p[i];
    if (sum != 0xff) return false;

    constexpr uint8_t ids[] = {10,11,12,13,14,20,21,22,23,24,30,31,32,33,34};
    if (n == 23) {
        if (p[2] != 0xfe || p[4] != 0x82 ||
            !((p[5] == 50 && p[6] == 2) || (p[5] == 56 && p[6] == 10))) return false;
        for (size_t i = 0; i < sizeof(ids); ++i)
            if (p[7+i] != ids[i]) return false;
        return true;
    }
    if (p[4] == 3) return !prefix && p[2] == 0xfe && p[5] == 40 && p[6] == 0;
    if (p[4] != 2 || p[6] != 1) return false;
    bool known = false;
    for (auto id : ids) if (id == p[2]) known = true;
    if (!known) return false;
    constexpr uint8_t survey[] = {40,0,1,3,4,13,14,15,18,19,20,62,63,65};
    for (auto reg : survey) if (reg == p[5]) return true;
    if (prefix) return false;
    constexpr uint8_t settings[] = {16,17,28,29,33,38,21,22,44,45,46,47,48,49,50,51,69,70};
    for (auto reg : settings) if (reg == p[5]) return true;
    return false;
}

template<class Port>
static inline void send(Port &port, const uint8_t *p, size_t n) {
    // Never let a previous fault suppress a subsequent broadcast unload.
    if (!allowed(p,n) || port.write(p,n) != n) reject();
}
} // namespace m2bus
