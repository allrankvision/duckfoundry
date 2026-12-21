#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Host-only polling experiment
#endif
#include <atomic>
#include <cstdint>

namespace m2restart {
// One serial poller, one control owner. No wait or reset. The owner samples
// after take, before launch. A poll already in progress cannot qualify.
// The counter saturates. Stop the experiment before reusing the object.
// Progress does not prove peer liveness or exclude later UART arrivals.
class PollFence {
    static_assert(std::atomic<uint32_t>::is_always_lock_free);
    std::atomic<uint32_t> started_{0},finished_{0};
    uint32_t prior_=0;
    bool armed_=false;
public:
    template<class Poll> void cycle(Poll poll) {
        auto n=started_.load();
        if(n!=UINT32_MAX)++n;
        started_.store(n);
        poll();
        finished_.store(n);
    }
    void arm() { prior_=started_.load(); armed_=true; }
    bool consume() {
        if(!armed_)return false;
        armed_=false;
        const auto done=finished_.load();
        return done!=UINT32_MAX && done>prior_;
    }
};
}
