// Standalone native regression. No serial port, board or firmware needed.
#include "m2_reply_slot.h"
#include <assert.h>
#include <string.h>

int main() {
    m2reply::Slot slot;
    uint8_t src[257]{};
    assert(!slot.offer(nullptr, 1, 0, 1));
    assert(!slot.offer(src, 0, 0, 1));
    assert(!slot.offer(src, sizeof(src), 0, 1));
    uint32_t start = UINT32_MAX - 40;
    src[255] = 42;
    assert(slot.offer(src, 256, 9, start));
    src[255] = 0;
    assert(!slot.offer(src, 1, 8, 0));
    unsigned calls = 0;
    uint8_t reason = 0;
    auto send = [&](const uint8_t* data, size_t n, uint32_t session) {
        ++calls;
        assert(session == 9 && n == 256 && data[255] == 42);
        return reason;
    };
    for (reason = 1; reason <= 3; ++reason) {
        slot.service(9, start + reason, send);
        assert(slot.size == 256);
    }
    reason = 0;
    slot.service(9, start + 74, send);
    slot.service(9, start + 75, send);
    assert(!slot.size && slot.sent == 1 && calls == 4 && slot.rejected == 4);
    assert(slot.offer(src, 1, 9, start));
    slot.service(9, start + 75, send);
    assert(!slot.size && slot.expired == 1);
    assert(slot.offer(src, 1, 9, 8));
    slot.service(10, 9, send);
    assert(!slot.size && slot.invalidated == 1 && calls == 4);
    src[255] = 42;
    for (reason = 4; reason <= 5; ++reason) {
        assert(slot.offer(src, 256, 9, 0));
        slot.service(9, 1, send);
        slot.service(9, 2, send);
        assert(!slot.size);
    }
    assert(calls == 6 && slot.invalidated == 2 && slot.failed == 1);
}
