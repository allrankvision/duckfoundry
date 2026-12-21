// Timestamp evidence only. No payload, actuator or motion interface.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Host replay with assertions required
#endif
#include "m2_exit_session.h"
#include <cassert>
#include <cstdio>

using namespace m2exit;
namespace l=m2local;
enum Mode { Poll, Timer, Replace, Commit, Stop, Rising, Disconnect, Local };
struct Row { unsigned tick, sample, check, seq, source; };

void replay(const Row (&rows)[64], unsigned target, Mode mode) {
    Gate g; // No approved return bounds or independent stop.
    l::Session session{};
    unsigned trip=0, later=0, lastSeq=0, blocked=0, atCommit=0;
    for (const auto& r: rows) {
        if (!lastSeq && !r.seq) continue;
        const bool inject=r.tick==target && target;
        const bool race=inject && (mode==Commit || mode==Stop);
        const auto phase=!lastSeq ? l::Idle : mode==Rising ? l::Rising : l::Holding;
        Inputs x{r.check,r.sample,r.sample,stageOf(phase)};
        x.on=lastSeq!=0;
        x.link=!(inject && mode==Disconnect);
        x.localOk=!(inject && mode==Local);
        Intent intent{1,r.seq,r.source};
        if (trip) {
            if (r.seq) ++later;
            x.stage=stageOf(session.phase);
            assert(g.begin(session,x,r.seq?&intent:nullptr)==Decision::Trip);
            assert(!session.hasOutput && !session.completed && session.error);
            continue;
        }
        session.phase=phase;
        session.hasOutput=x.on; // Sentinel only, never a reference.
        if (inject && mode==Timer) {
            const auto previous=rows[r.tick-3001].check;
            const auto deadline=previous+g.policy.remaining(previous);
            assert(previous<deadline && deadline<=r.check);
            assert(g.policy.alarm(deadline,x.stage,false)==Alarm::Trip);
        }
        if (inject && mode==Replace) intent={1,lastSeq+1,r.sample};
        if (race) {
            // Move the sampled event to 1 us before expiry. Commit at expiry.
            const auto previous=rows[r.tick-3001].check;
            const auto left=g.policy.remaining(previous);
            assert(left>1 && previous+left<=r.check && !r.seq);
            x.sample=x.imu=x.now=previous+left-1;
        }
        const auto begin=g.begin(session,x,intent.seq?&intent:nullptr);
        if (race) {
            assert(begin==Decision::External && session.hasOutput);
            ++x.now;
            x.disarm=mode==Stop;
        }
        const auto end=g.finish(session,x);
        if (end==Decision::Trip) {
            trip=r.tick;
            assert(trip==target && !session.hasOutput && !session.completed && session.error);
            const auto& e=g.policy.evidence();
            const auto cause=mode==Stop ? Cause::Disarm : mode==Disconnect ? Cause::Link :
                             mode==Local ? Cause::Local : Cause::Expired;
            assert(e.revoked==cause && e.lastSeq==lastSeq);
            assert(e.hard==(mode==Rising ? Cause::Unsupported :
                            mode==Commit ? Cause::Expired :
                            (cause==Cause::Expired || cause==Cause::Link) ? Cause::Uncommissioned : cause));
            blocked=intent.seq && begin==Decision::Trip;
            atCommit=begin==Decision::External;
        } else {
            assert(begin==Decision::External && end==Decision::External && !session.error);
            if (r.seq) lastSeq=r.seq;
        }
    }
    const auto& e=g.policy.evidence();
    assert(trip==target && lastSeq && !session.completed);
    printf("%u %u %u %u %u %u %u %u %u %u %u\n",unsigned(mode),trip,e.at,
           e.sourceAge,e.receiptAge,e.lastSeq,unsigned(e.revoked),unsigned(e.hard),
           later,blocked,atCommit);
}

int main() {
    Row rows[64];
    unsigned target;
    while (scanf("%u",&target)==1) {
        for (unsigned i=0;i<64;++i) {
            auto& r=rows[i];
            assert(scanf("%u%u%u%u%u",&r.tick,&r.sample,&r.check,&r.seq,&r.source)==5);
            assert(r.tick==3000+i && r.sample<=r.check && (!i || rows[i-1].check<r.sample));
        }
        for (unsigned m=0;m<=(target ? Local : Timer);++m) replay(rows,target,Mode(m));
    }
    assert(feof(stdin));
}
