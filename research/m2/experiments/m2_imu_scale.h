#pragma once
// Offline only. The harness builds two copies of the actual Entry with a
// version-specific factor. No translation back into legacy int16 counts.
#include "m2_local_entry.h"
#include <cstdint>

namespace imu_scale {
template<int Version> struct Range {
    static_assert(Version == 2 || Version == 3);
    static constexpr int counts = Version == 2 ? 16384 : 4096;
    static constexpr float factor = 9.8f / counts;
};
}

#include "entry_v2.h"
#include "entry_v3.h"

namespace imu_scale {
struct Input {
    int version, driver_counts;
    uint32_t seq, sample, imu;
    int32_t acc[3], gyro[3]; // Validate replay integers before narrowing.
    float q[15];
    bool healthy;
};

template<int Version> struct Native;
template<> struct Native<2> { using Frame = v2::Frame; using Entry = v2::Entry; };
template<> struct Native<3> { using Frame = v3::Frame; using Entry = v3::Entry; };

template<int Version> struct Session {
    typename Native<Version>::Entry entry;
    bool step(const Input& src, uint32_t now) {
        if (entry.error) return false;
        if (src.version != Version || src.driver_counts != Range<Version>::counts ||
            !(src.acc[0] || src.acc[1] || src.acc[2])) {
            entry.fail(8);
            return false;
        }
        typename Native<Version>::Frame frame{};
        frame.seq = src.seq;
        frame.sample = src.sample;
        frame.imu = src.imu;
        frame.healthy = src.healthy;
        memcpy(frame.q, src.q, sizeof frame.q);
        for (int i=0; i<3; ++i) {
            // Rails can also be ambiguous after a signed axis reversal.
            if (src.acc[i] <= INT16_MIN || src.acc[i] >= INT16_MAX ||
                src.gyro[i] <= INT16_MIN || src.gyro[i] >= INT16_MAX) {
                entry.fail(8);
                return false;
            }
            frame.acc[i] = static_cast<int16_t>(src.acc[i]);
            frame.gyro[i] = static_cast<int16_t>(src.gyro[i]);
        }
        entry.sample(frame);
        if (entry.error) return false;
        entry.finish(now);
        return !entry.error;
    }
};
}
