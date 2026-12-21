#pragma once
#include "m2_guard_inbox.h"
#include "m2_alarm_word.h"

namespace m2restart {
// Host-only diagnostic. One control task owns Guard; a separate task can
// observe the deadline without reading Guard or waiting on its owner.
// The caller supplies continuous MCU microseconds (not raw micros()).
// Epoch is fixed before threads start. A run must fit in 2^31-1 us.
// This does not provide a timer interrupt, physical cutout or UART abort.
class TimedInbox {
  static_assert(std::atomic<uint32_t>::is_always_lock_free);
  static constexpr uint32_t Stop=m2alarm::Word::Stop;
  const uint64_t base_;
  const bool witness_;
  GuardInbox box_;
  m2alarm::Word limit_;
  std::atomic<uint32_t> facts_{0};

  // One immutable approval per lifetime. The sole control owner publishes
  // the sample offset last, and invalidates it before processing completion.
  // Samples strictly increase and this epoch fits in 31 bits, so an IRQ
  // cannot mistake an old publication for a later one with the same deadline.
  Id incarnation_{},request_{};
  std::atomic<uint32_t> fillSample_{0},fillCommand_{0},fillFrame_{0};

  // The callback has already latched Stop. Attribute only this transition.
  // A later observation of an existing stop is not proof of expiry.
  void noteAlarm(m2alarm::Word::Result result) {
    using W=m2alarm::Word;
    if(result==W::Due)facts_.fetch_or(Expired);
    else if(result==W::Range)facts_.fetch_or(Clock);
    else if(result==W::Raced)facts_.fetch_or(Rejected);
  }
  bool trip(uint32_t why) {
    limit_.stop();
    box_.revoke();
    facts_.fetch_or(why);
    return false;
  }
  bool valid(uint64_t now,uint32_t old) {
    if(old&Stop) return false;
    if(now<base_ || now-base_>=Stop) return trip(Clock);
    if(old && now-base_>=old) return trip(Expired);
    return !box_.stopped();
  }
  // Only the control task may publish an edge. Never replace the
  // previous edge on launch with a later one, or renew after a stop.
  template<class Fresh>
  bool arm(uint64_t due,bool renewal,Context before,Fresh fresh) {
    uint32_t old=limit_.load();
    if(!valid(before.now,old))return false;
    if(due<=before.now || due-base_>=Stop || due-before.now>localUs+1 ||
       (!renewal && old && due-base_>old) || (renewal && !old))return trip(Clock);
    const auto next=uint32_t(due-base_);
    // Keep the old deadline visible while the control task samples
    // its final context. Retain a concurrent stop bit at publication.
    Context final=fresh();
    if(final.now<before.now || !final.healthy || !before.link.matches(final.link))
      return trip(Clock);
    if(!valid(final.now,old) || !valid(final.now,next))return false;
    const bool extending=renewal && next>old;
    if(!limit_.stage(old,next))return trip(Rejected);
    // If preempted after sampling the clock, conservatively reject a
    // late publication even if the independent observer did not run.
    Context after=fresh();
    if(after.now<final.now || !after.healthy || !before.link.matches(after.link))
      return trip(Clock);
    if(!valid(after.now,old) || !check(after.now))return false;
    // A producer can publish after GuardInbox's boundary while we sample
    // the clock. Validate at most one such arrival before removing the cap.
    // A second publication cannot be consumed here. The final empty-slot
    // observation delimits this operation, not a subsequent UART write.
    auto checkedAt=after.now;
    if(box_.occupied()) {
      uint64_t received=0;
      if(!box_.validatePending(received))return trip(Rejected);
      const Context last=fresh();
      if(last.now<after.now || last.now<received || !last.healthy ||
         !before.link.matches(last.link))return trip(Clock);
      if(!valid(last.now,old) || !check(last.now))return false;
      checkedAt=last.now;
      if(box_.occupied())return trip(Rejected);
    }
    if(extending) {
      auto audit=[&]() -> uint64_t {
        const auto x=fresh();
        if(x.now<checkedAt || !x.healthy || !before.link.matches(x.link))trip(Clock);
        else if(x.now-base_>=Stop)trip(Clock);
        else if(x.now-base_>=old)trip(Expired);
        else if(box_.occupied())trip(Rejected);
        return x.now-base_;
      };
      if(!limit_.finish<1>(old,next,checkedAt-base_,audit,witness_)) {
        if(!facts_.load())return trip(Rejected);
        return false;
      }
    }
    return !stopped();
  }
 public:
  enum Fact : uint32_t {
    Expired=1, FullArrival=2, Revoked=4, Clock=8, Rejected=16
  };
  explicit TimedInbox(uint64_t base,bool witness=false):base_(base),witness_(witness){}
  bool awaiting() const {return limit_.awaiting();}
  template<class Clock>
  void witnessAlarm(m2alarm::Evidence& evidence,Clock clock) {
    noteAlarm(evidence.witness<160>(limit_,clock));
  }
  // Host surrogate for the UNO Q callback. Cycles are relative to base_.
  void sampleAlarm(m2alarm::Evidence& evidence,uint64_t cycles) {
    noteAlarm(evidence.sample<160>(limit_,cycles));
  }
  uint32_t facts() const {return facts_.load();}
  bool stopped() const {return (limit_.load()&Stop) || box_.stopped();}
  uint64_t deadline() const {
    auto u=limit_.deadline();
    return u?base_+u:0;
  }
  // Call for each wake, including stale alarms. Always re-read the
  // active deadline. No other thread needs to make progress.
  bool check(uint64_t now) {
    if(now<base_)return trip(Clock);
    using W=m2alarm::Word;
    const auto result=limit_.observe<1>(now-base_).result;
    if(result==W::Due)return trip(Expired);
    if(result==W::Range)return trip(Clock);
    if(result==W::Raced)return trip(Rejected);
    if(result==W::Stopped)return false;
    return !stopped();
  }
  // Negative filter only. The caller owns a single immutable submission
  // from launch until completion. No Guard reads or packet parsing here.
  // Pending arrivals (even valid ones) veto the first fill. The caller
  // must quarantine the queue on false. This cannot retract a later fill.
  bool firstFillWindow(const Submission& s,uint64_t now,uint32_t wireUs) {
    if(!check(now))return false;
    const auto token=fillSample_.load();
    if(!token || s.sample!=base_+token-1 || s.frame!=fillFrame_.load() ||
       s.command!=fillCommand_.load() || !(s.incarnation==incarnation_) ||
       !(s.request==request_) || awaiting() || !wireUs || now<s.sample ||
       s.confirmBefore!=deadline() ||
       now>=s.confirmBefore || s.confirmBefore-now<=wireUs || box_.occupied() ||
       fillSample_.load()!=token)
      return trip(Rejected);
    return !stopped();
  }
  void revoke() {trip(Revoked);}
  template<class Fresh,class Mint>
  bool offer(Fresh fresh,bool drained,uint32_t frame,uint64_t sample,Mint mint,Id& id) {
    id={};
    auto checked=[&]{
      Context x=fresh();
      if(!check(x.now))x.healthy=false;
      return x;
    };
    Id value{};
    if(!box_.offer(checked,drained,frame,sample,mint,value) || stopped())return false;
    id=value;
    return true;
  }
  bool approve(Context x,const Ticket& ticket) {
    if(!check(x.now) || !box_.approve(x,ticket))return false;
    incarnation_=ticket.incarnation;
    request_=ticket.request;
    return true;
  }
  bool receive(Context x,const uint8_t* bytes,unsigned n) {
    // Retain both facts when the first post-expiry arrival encounters
    // a full slot. This snapshot does not authorize another delivery.
    if(box_.occupied())facts_.fetch_or(FullArrival);
    if(!check(x.now))return false;
    if(!box_.receive([&]{return x;},bytes,n))return trip(Rejected);
    return !stopped();
  }
  bool take(Context x,uint32_t frame,uint64_t sample,Pulse& output) {
    output={};
    if(!check(x.now))return false;
    if(awaiting())return trip(Rejected);
    Pulse p{};
    bool active=box_.take([&]{return x;},frame,sample,p);
    if(stopped())return trip(Rejected);
    if(active)output=p;
    return active;
  }
  template<class Fresh>
  bool launch(Fresh fresh,Submission& output) {
    output={};
    auto x=fresh();
    if(!check(x.now))return false;
    if(awaiting())return trip(Rejected);
    Submission s{};
    if(!box_.launch([&]{return x;},s))return trip(Rejected);
    if(!arm(s.confirmBefore,false,x,fresh))return false;
    fillCommand_.store(s.command);
    fillFrame_.store(s.frame);
    fillSample_.store(uint32_t(s.sample-base_)+1);
    if(stopped())return false;
    output=s;
    return true;
  }
  template<class Fresh>
  bool complete(Fresh fresh,const Submission& s,bool confirmed,uint64_t& output) {
    output=0;
    fillSample_.store(0);
    auto x=fresh();
    if(!check(x.now))return false;
    uint64_t due=0;
    if(!box_.complete([&]{return x;},s,confirmed,due))return trip(Rejected);
    if(!arm(due,true,x,fresh))return false;
    // Completion confirms the receipt, not a timer grant. Until the
    // witness runs, report only the earlier deadline to the caller.
    output=deadline();
    return true;
  }
};
}
