// Replay timestamp and sequence evidence only. No hardware or commands.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Offline host assertions required
#endif
#include "m2_exit_session.h"
#include <cassert>
#include <cstdio>

int main() {
    using namespace m2exit;
    unsigned count;
    while (std::scanf("%u", &count)==1) {
        Gate gate;
        m2local::Session session{};
        unsigned opened=0, trip=0, later=0;
        assert(count && count<=10000);
        for (unsigned i=0; i<count; ++i) {
            unsigned tick, at, seq, source;
            assert(std::scanf("%u%u%u%u",&tick,&at,&seq,&source)==4);
            assert(tick && at && at>=source && (seq!=0)==(source!=0));
            if (!opened && !seq) continue;
            if (!trip) {
                session.phase=opened ? m2local::Holding : m2local::Idle;
                session.hasOutput=opened!=0;  // Sentinel only.
            }
            Inputs x{at, at, at, stageOf(session.phase)};
            x.localOk=x.link=true;
            x.on=opened!=0;
            Intent intent{1,seq,source};
            auto decision=gate.begin(session,x,seq?&intent:nullptr);
            if (trip) {
                if (seq) ++later;
                assert(decision==Decision::Trip && session.error && !session.hasOutput);
                continue;
            }
            if (!opened) opened=tick;
            if (gate.finish(session,x)==Decision::Trip) {
                assert(session.error && !session.hasOutput && !session.completed);
                trip=tick;
            } else {
                assert(decision==Decision::External && !session.error);
            }
        }
        assert(opened);
        const auto& e=gate.policy.evidence();
        std::printf("%u %u %u %u %u %u %u %u\n",opened,trip,unsigned(e.revoked),
            unsigned(e.hard),e.lastSeq,e.at,e.sourceAge,later);
    }
    assert(std::feof(stdin));
}
