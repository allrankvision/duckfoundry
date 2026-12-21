// Pure replay. A candidate may only follow a recorded trajectory up to its
// first differing target, phase or fault. Nothing here sends a command.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Historical inputs only
#endif
#include <algorithm>
#include <iostream>
#include <vector>
#include "session.h"
#include "m2_imu_lead.h"

using namespace m2local;

struct Output {
    uint16_t raw[15]{};
    bool active;
};

static Output step(Session& state, const Frame& f, bool on, bool start, int mode, V rate) {
    bandMode = mode;
    bandRate = rate;
    state.compute(f, f.sample, on, start || state.phase == Starting ||
                  state.phase == Capturing, state.phase == Holding);
    Output out{};
    out.active = state.finish(f.sample, out.raw);
    return out;
}

struct Branch {
    Session state;
    unsigned origin;
    int mode;
    bool reset;
};

int main() {
    Session state;
    Frame f{};
    f.healthy = true;
    std::vector<Branch> branches;
    bool on, start, inWindow, useFilter, delayed;
    bool warm = false;
    V previous{};
    m2band::Lead lead;
    while (std::cin >> f.seq >> f.sample >> f.imu) {
        for (auto& a : f.acc) std::cin >> a;
        for (auto& a : f.gyro) std::cin >> a;
        for (auto& a : f.q) std::cin >> a;
        V expected{}, rate{};
        if (!(std::cin >> on >> start >> inWindow >> useFilter >> delayed
                       >> expected.x >> expected.y >> expected.z)) return 2;
        if (!inWindow) {
            warm = false;
            lead = {};
        } else {
            const float raw[3] = {f.gyro[0]/32.f + gyroOffset.x,
                                  f.gyro[1]/32.f + gyroOffset.y,
                                  f.gyro[2]/32.f + gyroOffset.z};
            float low[3]{};
            if (!lead.update(f.imu, raw, low)) return 8;
            const float *value = useFilter ? low : raw;
            const V current{value[0],value[1],value[2]};
            rate = delayed && warm ? previous : current;
            warm = true;
            previous = current;
            if ((rate + expected*(-1.f)).norm() > 0.0001f) return 9;
        }
        const auto prior = state;
        auto base = step(state, f, on, start, 0, {});
        if (!on) {
            if (!branches.empty()) return 3;
            continue;
        }
        if (state.error || !state.entry.back(0).fresh) return 4;
        if ((state.phase == Holding || !branches.empty()) && !inWindow) return 10;
        if (state.phase == Holding) {
            std::cout << "base " << f.seq << " " << state.cycle.quiet << " " << base.active;
            for (auto v : base.raw) std::cout << " " << 2047-int(v);
            std::cout << "\n";
            // Independent single-step comparisons. Start each one from the
            // unmodified controller, never propagate a changed target.
            auto one = prior;
            auto selected = step(one, f, on, start, 2, rate);
            if (one.cycle.quiet != state.cycle.quiet || one.error ||
                one.phase != state.phase || selected.active != base.active) return 7;
            for (int j=0; j<15; ++j)
                if (selected.raw[j] != base.raw[j])
                    std::cout << "axis " << f.seq << " " << j << " "
                              << 2047-int(selected.raw[j]) << "\n";
            const bool reset = prior.phase == Holding && prior.cycle.quiet &&
                               !state.cycle.quiet && !prior.cycle.fading && !prior.cycle.rejected;
            if (reset || prior.phase != Holding)
                for (int mode : {1,2}) branches.push_back({prior,f.seq,mode,reset});
        }
        size_t live = 0;
        for (auto& b : branches) {
            auto trial = step(b.state, f, on, start, b.mode, rate);
            auto& c = b.state.cycle;
            auto& ref = state.cycle;
            int diff = 0;
            if (base.active && trial.active)
                for (int i=0; i<15; ++i)
                    diff = std::max(diff, std::abs(int(trial.raw[i])-int(base.raw[i])));
            const bool end = diff || base.active != trial.active || b.state.error ||
                             state.phase != b.state.phase || state.phase != Holding ||
                             c.fading != ref.fading || c.rejected != ref.rejected;
            if (b.mode == 2 && (ref.quiet != c.quiet || ref.quietAt != c.quietAt ||
                ref.quietImu != c.quietImu) && !b.state.error) return 5;
            if (end || b.origin == f.seq || c.quiet != ref.quiet)
                std::cout << "check " << b.origin << " " << b.mode << " " << b.reset << " "
                          << f.seq << " " << ref.quiet << " " << c.quiet << " "
                          << ref.fading << " " << c.fading << " " << diff << " "
                          << b.state.error << " " << end << " " << state.phase << " "
                          << b.state.phase << " " << ref.rejected << " " << c.rejected << " "
                          << base.active << " " << trial.active << "\n";
            if (!end) {
                if (&branches[live] != &b) branches[live] = b;
                ++live;
            }
        }
        branches.resize(live);
    }
    return branches.empty() && std::cin.eof() ? 0 : 6;
}
