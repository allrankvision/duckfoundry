// Native v2 counts only. Test gravity gain at 1 g and 0.25 g with zero offsets.
#include "m2_local_entry.h"
#include <initializer_list>
#include <cstdio>
int main() {
    using namespace m2local;
    const int16_t down[] = {0, 0, -16384}, still[] = {0, 0, 0};
    for (int count : {16384, 4096}) {
        Fusion filter;
        const int16_t side[] = {static_cast<int16_t>(count), 0, 0};
        if (!filter.update(down, still, 10000)) return 1;
        for (int i=0; i<100; ++i)
            if (!filter.update(side, still, 10000)) return 2;
        std::printf("v2 x=%d gravity=(%.6f,%.6f,%.6f)\n",
                    count, filter.g.x, filter.g.y, filter.g.z);
        if (count == 16384 ? filter.g.x < .99f : filter.g.x != 0.f) return 3;
    }
}
