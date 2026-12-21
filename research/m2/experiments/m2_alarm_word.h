#pragma once
#if (!defined(M2_EDK_INSPECT) && !defined(M2_OFFLINE_REPLAY)) || defined(ARDUINO)
#error Offline inspection only
#endif
#include <atomic>
#include <stdint.h>

namespace m2alarm {
// One epoch, one owner, no reset. Same time origin for all participants.
// A nonzero edge is a relative microsecond, exclusive. No implicit grant.
// A timer can witness a validated extension, never choose its deadline.
class Word {
 public:
  enum : uint32_t { Stop=1u<<31 };
  enum Result : uint32_t { Unarmed, Before, Stopped, Due, Range, Raced };
  struct Reading { Result result; uint32_t edge; };
  struct NoPause {void operator()() const {}};
 private:
  static_assert(std::atomic<uint32_t>::is_always_lock_free);
  std::atomic<uint32_t> word_{0};
  // One owner. Every observer loads the publication before the cap. Seeing
  // an extension implies the old cap is visible or validation has finished.
  // Only the optional timer witness clears a marked cap. A high bit in
  // cap_ means waiting for a witness, not a stop (which lives in word_).
  friend class Evidence;
  std::atomic<uint32_t> cap_{0};
  uint32_t effective(uint32_t raw) const {
    const uint32_t cap=cap_.load()&~Stop, edge=raw&~Stop;
    return cap && cap<edge ? cap : edge;
  }
 public:
  uint32_t load() const { return word_.load(); }
  uint32_t deadline() const {return effective(load());}
  void stop() { word_.fetch_or(Stop); }
  // Owner has already checked the preceding edge, operation and receipt.
  bool publish(uint32_t prior,uint32_t next) {
    return !cap_.load() && prior<Stop && next && next<Stop &&
           word_.compare_exchange_strong(prior,next);
  }
  // Use this two-phase path when validation is still outstanding.
  // Shortening and first publication take effect immediately.
  bool stage(uint32_t prior,uint32_t next) {
    if(cap_.load() || prior>=Stop || !next || next>=Stop) {
      stop();
      return false;
    }
    if(prior && next>prior)cap_.store(prior);
    if(word_.compare_exchange_strong(prior,next))return true;
    stop();
    return false;
  }
  // The owner samples again after validating its context. In witnessed
  // mode the old limit remains binding even if this clock call stalls.
  template<unsigned Scale,class Clock>
  bool finish(uint32_t prior,uint32_t next,uint64_t elapsed,Clock clock,
              bool witness=false) {
    static_assert(Scale>0);
    if(!prior || next<=prior || next>=Stop || load()!=next ||
       cap_.load()!=prior || elapsed>=uint64_t(prior)*Scale) {
      stop();
      return false;
    }
    const uint64_t after=clock();
    if(after<elapsed || after>=uint64_t(prior)*Scale || load()!=next) {
      stop();
      return false;
    }
    cap_.store(witness ? prior|Stop : 0);
    return load()==next;
  }
  bool awaiting() const {return (cap_.load()&Stop)!=0;}
  // Necessary wire time only, under an explicit nominal line rate.
  // False cannot be retried within this run. True is not a delivery claim.
  template<unsigned Scale>
  bool room(uint64_t elapsed,uint32_t minimumUs) {
    const auto r=observe<Scale>(elapsed);
    if(r.result!=Before)return false;
    if(!minimumUs || uint64_t(minimumUs)*Scale>=uint64_t(r.edge)*Scale-elapsed) {
      stop();
      return false;
    }
    if(load()==r.edge)return true;
    stop();
    return false;
  }
  template<unsigned Scale,class Hook=NoPause>
  Reading observe(uint64_t elapsed,Hook pause={}) {
    static_assert(Scale>0);
    const uint32_t raw=load();
    const uint32_t v=effective(raw);
    if(raw&Stop)return {Stopped,v};
    Result reason=Range;
    if(elapsed<uint64_t(Stop)*Scale) {
      if(!v)return {Unarmed,0};
      if(elapsed<uint64_t(v)*Scale)return {Before,v};
      reason=Due;
    }
    pause();
    // Expiry sampled before a racing commit still vetoes. Never claim
    // that the newer edge itself was the one observed to expire.
    const uint32_t prior=word_.fetch_or(Stop);
    return {prior==raw && effective(prior)==v?reason:Raced,v};
  }
};

// First alarm evidence, single non-reentrant callback. No heap, UART,
// mutex, workqueue, or read of the control task's non-atomic state.
class Evidence {
  std::atomic<uint32_t> ready_{0};
  uint32_t edge_=0;
  uint64_t cycles_=0;
 public:
  template<unsigned Scale>
  Word::Result sample(Word& word,uint64_t elapsed) {
    if(ready_.load())return Word::Stopped;
    const auto r=word.observe<Scale>(elapsed);
    if(r.result==Word::Before || r.result==Word::Unarmed)return r.result;
    cycles_=elapsed;
    edge_=r.edge;
    ready_.store(r.result);
    return r.result;
  }
  // Single non-reentrant observer. Snapshot the pending request BEFORE
  // reading time. An earlier callback cannot acknowledge a later request.
  template<unsigned Scale,class Clock>
  Word::Result witness(Word& word,Clock clock) {
    const auto pending=word.cap_.load();
    const uint64_t elapsed=clock();
    const auto result=sample<Scale>(word,elapsed);
    if(!(pending&Word::Stop) || ready_.load() || (word.load()&Word::Stop))return result;
    // Until this store, the sole owner cannot stage another extension.
    // A concurrent stop remains sticky in word_.
    if(elapsed<uint64_t(pending&~Word::Stop)*Scale)word.cap_.store(0);
    return result;
  }
  bool read(Word::Reading& r,uint64_t& cycles) const {
    uint32_t code=ready_.load();
    if(!code)return false;
    r={Word::Result(code),edge_};
    cycles=cycles_;
    return true;
  }
};
}
