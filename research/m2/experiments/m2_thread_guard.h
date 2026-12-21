#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline experiment only
#endif
#include <atomic>
#include "m2_restart_guard.h"

namespace m2restart {
// One receiver, one control task. Either may revoke. Construct a fresh
// instance only after both have stopped and all old traffic is drained.
// No spin, no driver calls under ownership. Context suppliers must be
// local, bounded and nonthrowing. The final CAS orders each result with
// revoke. A later revoke cannot retract an already returned submission.
class ThreadGuard {
  static constexpr unsigned Control=1, Rx=2, Both=3, Revoked=4, Rejected=8, Collision=16;
  static_assert(std::atomic<unsigned>::is_always_lock_free);
  std::atomic<unsigned> state_{0};
  Guard guard_;

  template<class F>
  bool run(F apply,unsigned lane=Control) {
    // A competing lane sets Both in the same operation that detects
    // contention. The original owner can no longer release successfully.
    if(stopped()) return false;
    const unsigned prior=state_.fetch_or(lane);
    if(prior) {
      if(prior==Control || prior==Rx) state_.fetch_or(Collision);
      return false;
    }
    const bool ok=apply();
    if(guard_.retired()) state_.fetch_or(Rejected);
    unsigned expected=lane;
    if(!state_.compare_exchange_strong(expected,0u)) {
      // Terminal state is never reused. Only this owner touches Guard.
      guard_.revoke();
      return false;
    }
    return ok;
  }
 public:
  void revoke() { state_.fetch_or(Revoked); }
  bool stopped() const { return state_.load()>=Both; }
  bool collision() const { return (state_.load() & Collision)!=0; }
  // Only for postmortem once both producers have joined.
  Reason joinedReason() const {
    return guard_.retired()?guard_.reason():(stopped()?Reason::Revoked:Reason::None);
  }
  // Setup is single-threaded. Callers supply separate local mint and approval.
  template<class Fresh,class Mint>
  bool offer(Fresh fresh,bool drained,uint32_t frame,uint64_t sample,Mint mint,Id& id) {
    Id value{};
    bool ok=run([&]{return guard_.offerFresh(fresh,drained,frame,sample,mint,value);});
    id=ok?value:Id{};
    return ok;
  }
  bool approve(Context x,const Ticket& ticket) {
    return run([&]{return guard_.approve(x,ticket);});
  }
  template<class Fresh>
  bool receive(Fresh fresh,const uint8_t* bytes,unsigned n) {
    return run([&]{return guard_.receive(fresh(),bytes,n);},Rx);
  }
  template<class Fresh>
  bool take(Fresh fresh,uint32_t frame,uint64_t sample,Pulse& out) {
    Pulse value{};
    bool ok=run([&]{return guard_.take(fresh(),frame,sample,value);});
    out=ok?value:Pulse{};
    return ok;
  }
  template<class Fresh>
  bool launch(Fresh fresh,Submission& out) {
    Submission value{};
    bool ok=run([&]{return guard_.launch(fresh(),value);});
    out=ok?value:Submission{};
    return ok;
  }
  template<class Fresh>
  bool complete(Fresh fresh,const Submission& receipt,bool confirmed,uint64_t& deadline) {
    uint64_t value=0;
    bool ok=run([&]{return guard_.complete(fresh(),receipt,confirmed,&value);});
    deadline=ok?value:0;
    return ok;
  }
};
}
