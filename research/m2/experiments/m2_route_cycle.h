#pragma once
#include <stdint.h>

// Only the ordinary update thread advances registration after boot. No RPC
// wait loops. The staging tool fixes this to the nine local DISARM handlers.
namespace m2route {
constexpr uint32_t Routes = 9, RefreshMs = 1000, BudgetMs = 200, RetryMs = 250;
using Publish = void (*)(uint32_t, bool, uint32_t);

struct Cycle {
    enum State { Reset, AwaitReset, Size, Submit, Waiting, Ready, Backoff } state = Reset;
    uint32_t session = 0, since = 0, index = 0, id = 0;
    bool active = false, booted = false;

    void begin(uint32_t sid, uint32_t now) {
        session = sid;
        since = now;
        index = 0;
        state = booted ? Size : Reset;
        active = true;
    }

    // Called after the decoder has been reset, before any new dispatch.
    void reset(uint32_t sid, uint32_t now, Publish publish) {
        publish(sid, false, now);
        begin(sid, now);
    }

    void fail(uint32_t now, Publish publish) {
        publish(session, false, now);
        state = Backoff;
        since = now;
    }

    template<class IO>
    void step(IO& io, uint32_t sid, uint32_t now, Publish publish) {
        if (!active) begin(sid, now);
        if (sid != session) return; // let the session owner clear the decoder
        const uint32_t age = now - since;
        if (state == Ready) {
            if (age < RefreshMs) return;
            if (age >= RefreshMs + BudgetMs) return fail(now, publish);
            since += RefreshMs;  // include a late wakeup in this round's budget
            index = 0;
            state = Submit;
        } else if (state == Backoff) {
            if (age < RetryMs) return;
            begin(sid, now);
        }
        if (now - since >= BudgetMs) {
            if (state == Waiting || state == AwaitReset) io.cancelRoute(id);
            return fail(now, publish);
        }
        if (state == Waiting || state == AwaitReset) {
            const int result = io.routeResult(id);
            now = io.routeClock();
            if (now - since >= BudgetMs) {
                if (!result) io.cancelRoute(id);
                return fail(now, publish);
            }
            if (!result) return;
            if (result < 0) return fail(now, publish);
            if (state == AwaitReset) {
                booted = true;
                state = Size;
                since = now;
                return;
            }
            if (++index == Routes) {
                state = Ready;
                since = now;
                publish(session, true, now);
                return;
            }
            state = Submit;
        }
        const bool boot = state == Reset;
        // Index Routes is reserved for the parameterless startup reset.
        const auto reason = io.submitRoute(session, state == Size, boot ? Routes : index, id);
        if (!reason) state = boot ? AwaitReset : state == Size ? Submit : Waiting;
        else if (reason == 4 && boot) return; // Link is still negotiating
        else if (reason > 3) fail(now, publish);
    }
};
} // namespace m2route
