// Host-only replay of timestamps, never an actuator path. No DISARM payload
// enters the gate. Stage, IMU, session ID and authority are synthetic.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Offline assertions required
#endif
#include <cassert>
#include <cstdio>
#include "m2_exit_session.h"

using namespace m2exit;
struct Row { unsigned tick, take, commit, seq, source; };

static void replay(const Row (&window)[64], unsigned mode) {
    Gate gate; // No commissioning bounds, no independent stop assumed.
    m2local::Session session{};
    bool opened=false;
    unsigned tripped=0, at=0, age=0, blocked=0, later=0;
    for (const Row& row: window) {
        if (!opened && !row.seq) continue;
        Inputs x{row.take,row.take,row.take,opened ? Stage::Stand : Stage::Off};
        x.on=opened;
        x.localOk=true;
        x.link=mode!=2 || row.tick!=3037; // One local link fault, then recovery.
        const bool receive=row.seq && (mode!=1 || row.tick<=3036);
        Intent msg{1,row.seq,row.source};
        if (tripped) {
            if (receive) ++later;
            assert(gate.begin(session,x,receive?&msg:nullptr)==Decision::Trip);
            assert(!session.hasOutput && session.error);
            continue;
        }
        if (opened) {
            session.phase=m2local::Holding;
            session.hasOutput=true; // Sentinel to check invalidation.
        }
        auto begin=gate.begin(session,x,receive?&msg:nullptr);
        x.now=row.commit;
        auto finish=gate.finish(session,x);
        if (finish==Decision::Trip) {
            assert(opened && !session.hasOutput && session.error);
            const auto& event=gate.policy.evidence();
            assert(event.revoked==(x.link ? Cause::Expired : Cause::Link));
            assert(event.hard==Cause::Uncommissioned || event.hard==Cause::Expired);
            tripped=row.tick;
            at=event.at;
            age=event.sourceAge;
            blocked=receive && begin==Decision::Trip;
        } else {
            assert(begin==Decision::External && finish==Decision::External);
        }
        opened=true;
    }
    assert(opened && (!mode || tripped));
    printf("%u %u %u %u %u %u\n",mode,tripped,at,age,blocked,later);
}

int main() {
    Row window[64];
    for (unsigned i=0;i<64;++i) {
        auto& r=window[i];
        assert(scanf("%u%u%u%u%u",&r.tick,&r.take,&r.commit,&r.seq,&r.source)==5);
        assert(r.tick==3000+i && r.take<=r.commit && (!i || window[i-1].commit<r.take));
    }
    assert(getchar()=='\n' && getchar()==EOF);
    for (unsigned mode=0;mode<3;++mode) replay(window,mode);
}
