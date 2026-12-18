// Offline Session driver. No device, bus, gain or host code is linked.
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cmath>
#include <cstring>
#ifdef ORIGINAL_RETURN01
#include "archived_session.h"
#else
#include "m2_local_session.h"
#endif

int main(int argc, char** argv) {
  using namespace m2local;
  if (argc != 3) return 2;
  const unsigned beginDelay = std::strtoul(argv[1], nullptr, 10);
  const unsigned finishDelay = std::strtoul(argv[2], nullptr, 10);
  Session s;
  Frame f{};
  unsigned on, request, lower;
  while (std::scanf("%u%u%u%u%u%u", &f.seq, &f.sample, &f.imu, &on, &request, &lower) == 6) {
    for (auto& x : f.acc) if (std::scanf("%hd", &x) != 1) return 3;
    for (auto& x : f.gyro) if (std::scanf("%hd", &x) != 1) return 4;
    for (auto& x : f.q) if (std::scanf("%f", &x) != 1) return 5;
    float g[6];
    for (auto& x : g) if (std::scanf("%f", &x) != 1) return 6;
#ifdef M2_ARCHIVE_FUSION
    memcpy(&f.gravity, g, 12);
    memcpy(&f.rate, g+3, 12);
#endif
    f.healthy=true;
    s.compute(f, f.sample + beginDelay, on, request, lower);
    uint16_t output[15]{};
    bool has=s.finish(f.sample + finishDelay, output);
    const auto v=s.entry.filter.g;
    const float angle=atan2f(hypotf(v.x,v.y),-v.z)/rad;
    unsigned skip=0;
#ifndef ORIGINAL_RETURN01
    skip=s.cycle.lowerSkip;
#endif
    std::printf("%u %d %u %.8f %.8f %u %u %u", f.seq, int(s.phase), s.error, angle,
                s.cycle.tiltLimit, s.cycle.checks, skip, s.cycle.origin);
    if (has) for (auto value : output) std::printf(" %d", 2047-int(value));
    std::puts("");
    if (s.error || s.phase==Descending) break;
  }
}
