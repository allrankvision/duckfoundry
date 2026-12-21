#pragma once
#include <stdint.h>

// Passive evidence only. Sample at each actual stabilizer invocation, not
// on skipped controller ticks. Reset with the stabilizer, before reuse.
namespace m2clock {
struct Reading {
    uint32_t control, imu, age;
    bool prior;
    enum : unsigned { ControlGap=1, ImuGap=2, Stale=4 };
    unsigned issues() const {
        return (prior && (!control || control>20000) ? ControlGap : 0u) |
               (prior && (!imu || imu>20000) ? ImuGap : 0u) |
               (age>20000 ? Stale : 0u);
    }
};
struct Observer {
    uint32_t lastControl=0, lastImu=0;
    bool prior=false;
    Reading observe(uint32_t control, uint32_t imu) {
        Reading r{prior ? control-lastControl : 0u,prior ? imu-lastImu : 0u,
                  control-imu,prior};
        lastControl=control;
        lastImu=imu;
        prior=true;
        return r;
    }
};
}
