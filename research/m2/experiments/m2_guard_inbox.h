#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline experiment only
#endif
#include <atomic>
#include "m2_restart_guard.h"

namespace m2restart {
// Exactly one non-reentrant producer. Only the control task calls Guard.
// Publication is not validation. DISARM/session loss must call revoke()
// directly, never enter this queue. No automatic reset or output I/O.
class GuardInbox {
  enum : unsigned { Empty, Full, Stop, Overflow=4 };
  static_assert(std::atomic<unsigned>::is_always_lock_free);
  std::atomic<unsigned> state_{Empty};
  Guard guard_;
  Context stamp_{};
  uint8_t packet_[64]{};

  bool fail() {
    revoke();
    guard_.revoke();
    return false;
  }
  bool drain() {
    const unsigned s=state_.load();
    if(s==Empty) return true;
    if(s!=Full || !guard_.receive(stamp_,packet_,sizeof packet_)) return fail();
    unsigned expected=Full;
    // The producer may reuse storage only after validation has finished.
    if(!state_.compare_exchange_strong(expected,Empty)) return fail();
    return true;
  }
  bool boundary(bool ok) {
    // A second unvalidated publication racing a launch/confirmation
    // cannot be ignored. Fail closed, no retry or unbounded drain.
    if(!ok || state_.load()!=Empty) return fail();
    return true;
  }
 public:
  // A snapshot for diagnostics only. Never use it to read packet bytes.
  bool occupied() const {return (state_.load() & Full)!=0;}
  // Control task only, after observing Full. Capture the timestamp before
  // drain releases the storage to the producer. This never adopts a pulse.
  bool validatePending(uint64_t& received) {
    received=0;
    if(state_.load()!=Full)return fail();
    received=stamp_.now;
    return boundary(drain());
  }
  bool stopped() const {return state_.load()>=Stop;}
  void revoke() {state_.fetch_or(Stop);}
  Reason joinedReason() const {
    if(guard_.retired() && guard_.reason()!=Reason::Revoked)return guard_.reason();
    if(state_.load() & Overflow)return Reason::Overwrite;
    return stopped()?Reason::Revoked:Reason::None;
  }
  template<class Fresh,class Mint>
  bool offer(Fresh fresh,bool drained,uint32_t frame,uint64_t sample,Mint mint,Id& id) {
    id={};
    Id tmp{};
    if(state_.load()!=Empty)return fail();
    if(!boundary(guard_.offerFresh(fresh,drained,frame,sample,mint,tmp)))return false;
    id=tmp;
    return true;
  }
  bool approve(Context x,const Ticket& ticket) {
    return boundary(guard_.approve(x,ticket));
  }
  template<class Fresh>
  bool receive(Fresh fresh,const uint8_t* bytes,unsigned n) {
    if(!bytes || n!=sizeof packet_) { revoke(); return false; }
    unsigned expected=state_.load();
    if(expected!=Empty) {
      if(expected==Full) state_.fetch_or(Stop|Overflow);
      return false;
    }
    stamp_=fresh();
    memcpy(packet_,bytes,sizeof packet_);
    return state_.compare_exchange_strong(expected,Full);
  }
  template<class Fresh>
  bool take(Fresh fresh,uint32_t frame,uint64_t sample,Pulse& out) {
    out={};
    if(!drain())return false;
    Pulse tmp{};
    const bool ok=guard_.take(fresh(),frame,sample,tmp);
    if(guard_.retired() || stopped())return fail();
    if(ok)out=tmp;
    return ok;
  }
  template<class Fresh>
  bool launch(Fresh fresh,Submission& out) {
    out={};
    Submission tmp{};
    if(!drain() || !boundary(guard_.launch(fresh(),tmp))) return false;
    out=tmp;
    return true;
  }
  template<class Fresh>
  bool complete(Fresh fresh,const Submission& receipt,bool confirmed,uint64_t& deadline) {
    deadline=0;
    uint64_t tmp=0;
    if(!drain() || !boundary(guard_.complete(fresh(),receipt,confirmed,&tmp))) return false;
    deadline=tmp;
    return true;
  }

};
}
