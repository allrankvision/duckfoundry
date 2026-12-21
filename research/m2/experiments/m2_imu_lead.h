#pragma once
// Experimental host-only filter for the two .08 * rate lead terms.
// Never substitute the estimate into freshness, fusion or protection checks.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline IMU replay only
#endif
#include <cmath>
#include <cstdint>

namespace m2band {
struct Lead {
    // Exact -3 dB power corner at 24.2 Hz for a 100 Hz stream.
    static constexpr double pole = 0.27597337256066856;
    float prior[3]{};
    uint32_t last = 0;
    bool initialized = false, invalid = false;

    bool update(uint32_t stamp, const float (&rate)[3], float (&estimate)[3]) {
        const uint32_t dt = stamp - last;
        if (invalid || (initialized && (dt == 0 || dt > 20000))) {
            invalid = true;
            return false;
        }
        for (float value : rate) {
            if (!std::isfinite(value)) {
                invalid = true;
                return false;
            }
        }
        const double a = initialized ? std::pow(pole, dt / 10000.) : 0.;
        for (int j=0; j<3; ++j)
            estimate[j] = prior[j] = float(rate[j]*(1.-a) + prior[j]*a);
        initialized = true;
        last = stamp;
        return true;
    }
};
}
