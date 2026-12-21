// Host-only counterfactual. Compile against the candidate supervisor and
// generated calibration headers. No bus, gain, device, or actuation API.
// Each line contains seq sample_us imu_us, raw accel and gyro, 15 angles
// in degrees. Input must be a prechecked, continuous unloaded archive.
#include <iostream>
#include "m2_local_supervisor.h"

using namespace m2local;

static Action step(Supervisor& s, const Frame& f, bool on, bool request) {
  const Intent intent{f.seq, f.sample, true, false};
  // Idealized readiness and zero computation time isolate sampling effects.
  s.sample(f, f.sample, on, true, false, true, request ? &intent : nullptr);
  uint16_t unused[15]{};
  return s.consume(f.sample, unused);
}

int main() {
  Supervisor idle{};
  Frame a{}, b{};
  bool have = false;
  while (std::cin >> std::ws && !std::cin.eof()) {
    if (!(std::cin >> b.seq >> b.sample >> b.imu)) return 2;
    for (auto& v : b.acc) if (!(std::cin >> v)) return 2;
    for (auto& v : b.gyro) if (!(std::cin >> v)) return 2;
    for (auto& v : b.q) if (!(std::cin >> v)) return 2;
    b.healthy = true;
    if (have) {
      if (b.seq - a.seq != 1) return 3;
      Supervisor branch = idle;
      const auto first = step(branch, a, false, true);
      if (step(idle, a, false, false) != Action::Off) return 4;
      const bool capture = first == Action::CaptureHold;
      if (!capture && first != Action::Off) return 5;
      // Only the power flag is hypothetical. Reuse the next unloaded
      // observation to check freshness, never to predict physical response.
      const auto next = capture ? step(branch, b, true, false) : Action::Off;
      if (capture && next != Action::Reference && next != Action::Trip) return 6;
      std::cout << a.seq << ' ' << int(idle.session.entry.result) << ' '
                << capture << ' ' << branch.session.error << ' '
                << (b.imu == a.imu) << '\n';
    }
    a = b;
    have = true;
  }
  if (!have || !idle.session.entry.count || step(idle, a, false, false) != Action::Off)
    return 7;
  return std::cout ? 0 : 8;
}
