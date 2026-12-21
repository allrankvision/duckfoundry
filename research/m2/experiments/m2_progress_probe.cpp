// Memory-only process for the host diagnostic. No serial or device API.
#if defined(ARDUINO) || defined(__ZEPHYR__) || !defined(M2_OFFLINE_REPLAY)
#error Offline fixture only
#endif
#include "m2_disarm_bus.h"
#include <iostream>
#include <cstdlib>

struct Port {
    int block, partial, step = 0;
    void gate() {
        if (++step == block) {
            std::cout << "blocked " << step << std::endl;
            int resume;
            if (!(std::cin >> resume) || resume != 1) std::exit(2);
        }
    }
    size_t write(const uint8_t*, size_t n) { gate(); return n - (partial == step); }
    void flush() { gate(); }
};

int main() {
    const uint8_t off[] = {255,255,254,4,3,40,0,210};
    uint8_t read[] = {255,255,254,19,130,56,10,10,11,12,13,14,20,21,22,23,24,30,31,32,33,34,0};
    read[22] = 255;
    for (unsigned i=2; i<22; ++i) read[22] -= read[i];
    unsigned long long run, serial;
    int block, partial;
    auto cycle = [&](int site, int shortWrite) {
        Port port{site,shortWrite};
        m2bus::send(port,off,sizeof(off));
        port.flush();
        m2bus::send(port,read,sizeof(read));
        port.flush();
        return port.step==4 && !m2bus::failed();
    };
    while (std::cin >> run >> serial >> block >> partial) {
        if (block < -4 || block > 4) return 3;
        bool ok = cycle(block < 0 ? 0 : block, partial);
        std::cout << run << ' ' << serial << ' ' << ok << std::endl;
        // An unsolicited subsequent cycle may stall while that reply is queued.
        if (block < 0 && !cycle(-block, 0)) return 4;
    }
}
