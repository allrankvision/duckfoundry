#pragma once
#include <stdint.h>
#include <string.h>

// Offline commissioning candidate. Single serialized owner. No I/O, motion,
// automatic grant on connection, or implied authentication of the caller.
// The caller must independently verify the interlock and the physical off
// state. A missing trusted local source of fresh IDs means no offer.
namespace m2restart {
constexpr uint64_t remoteUs = 75000, localUs = 20000;
struct Id {
  uint8_t bytes[16]{};
  bool operator==(const Id& other) const {
    return memcmp(bytes, other.bytes, sizeof(bytes)) == 0;
  }
  bool valid() const {
    for (auto b : bytes) if (b != bytes[0]) return true;
    return false;
  }
};
struct Link {
  uint32_t session, reconnects;
  bool ready;
  bool valid() const { return ready && session < 0x80000000u && reconnects < 0x80000000u; }
  bool matches(const Link& b) const {
    return valid() && b.valid() && session == b.session && reconnects == b.reconnects;
  }
};
struct Context {
  uint64_t now;  // continuous local MCU microseconds including high word
  Link link;
  bool healthy, confirmedOff;
};
struct Ticket {
  Id incarnation;   // fresh local value for EVERY owner construction, even warm reset
  Link link;
  Id request;       // new, independent host approval bound to this incarnation
};
struct Pulse {
  uint32_t number, frame, sourceUs;
  bool lower;
};
enum class Reason : uint8_t {
  None, NotReady, Session, Revoked, LocalClock, LocalState, Expired,
  Source, Order, Overwrite, Packet, Sequence, Denied
};

// Correlation only. The trusted completion source must independently
// confirm the entire operation. A serial write return is not such evidence.
struct Submission {
  Id incarnation, request;
  uint64_t sample, confirmBefore;
  uint32_t frame, command;
};

class Guard {
  enum class State : uint8_t { New, Minting, Offered, Granted, Retired };
  struct Sample { uint32_t number; uint64_t time; };
  State state_ = State::New;
  Reason reason_ = Reason::None;
  Ticket binding_{};
  Sample samples_[8]{};
  unsigned valid_=0, next_=0;
  uint64_t lastNow_=0, issued_=0, local_=0, currentSource_=0, queuedSource_=0;
  uint64_t priorSource_=0, lastTick_=0, lastFinish_=0;
  uint32_t frame_=0, accepted_=0;
  Pulse queued_{};
  uint64_t committedUntil_=0;
  bool occupied_=false, computing_=false, submitting_=false;

  static uint32_t le32(const uint8_t* p) {
    return uint32_t(p[0]) | (uint32_t(p[1])<<8) |
           (uint32_t(p[2])<<16) | (uint32_t(p[3])<<24);
  }
  bool fail(Reason r) {
    if (reason_==Reason::None) reason_=r;
    state_=State::Retired;
    occupied_=computing_=submitting_=false;
    queued_={};
    return false;
  }
  bool check(const Context& x) {
    if (state_!=State::Offered && state_!=State::Granted) return fail(Reason::NotReady);
    if (!binding_.link.matches(x.link)) return fail(Reason::Session);
    if (!x.healthy || (!accepted_ && !x.confirmedOff)) return fail(Reason::LocalState);
    if (x.now<lastNow_) return fail(Reason::LocalClock);
    lastNow_=x.now;
    // Check the old basis before accepting any replacement. The full-width
    // clock also catches a pause of one complete micros() revolution.
    if (x.now-(accepted_ ? currentSource_ : issued_)>=remoteUs ||
        (computing_ && x.now-priorSource_>=remoteUs))
      return fail(Reason::Expired);
    // A previous output is still responsible until confirmed replacement.
    // Its local deadline runs from sampling, even if completion was delayed.
    if (committedUntil_ && x.now>=committedUntil_) return fail(Reason::LocalClock);
    return true;
  }
  bool remember(uint32_t frame, uint64_t t) {
    if (t>lastNow_ || lastNow_-t>localUs ||
        (valid_ && (frame-frame_!=1 || t<=local_ || t-local_>localUs)))
      return fail(Reason::LocalClock);
    local_=t;
    frame_=frame;
    samples_[next_]={frame,t};
    next_=(next_+1)%8;
    if (valid_<8) ++valid_;
    return true;
  }
 public:
  Guard()=default;
  Guard(const Guard&)=delete;
  Guard& operator=(const Guard&)=delete;
  Reason reason() const { return reason_; }
  bool pending() const { return occupied_; }
  bool retired() const { return state_==State::Retired; }
  void revoke() { fail(Reason::Revoked); }

  // Only after producers have stopped and old queues have been drained.
  // Never use a build tag, host-provided echo, link counter or clock as mint.
  template<class Mint>
  bool offer(const Context& x, bool drained, uint32_t frame, uint64_t sample,
             Mint mint, Id& published) {
    published={};
    if (state_!=State::New || !drained || !x.link.valid() ||
        !x.healthy || !x.confirmedOff) return fail(Reason::NotReady);
    // A synchronous mint may reenter or refresh the caller's context.
    // Never revive a retired owner or move an offer to a new connection.
    const Context entry=x;
    state_=State::Minting;
    Id candidate{};
    const bool minted=mint(candidate);
    published={};
    if (state_!=State::Minting || !minted || !candidate.valid())
      return fail(Reason::NotReady);
    if (!entry.link.matches(x.link)) return fail(Reason::Session);
    if (!x.healthy || !x.confirmedOff) return fail(Reason::LocalState);
    if (sample>entry.now || x.now<entry.now) return fail(Reason::LocalClock);
    binding_.link=entry.link;
    binding_.incarnation=candidate;
    issued_=lastTick_=lastFinish_=entry.now;
    lastNow_=x.now;
    if (!remember(frame,sample)) return false;
    state_=State::Offered;
    published=binding_.incarnation;
    return true;
  }
  // Concurrent adapters must sample twice, not reuse a setup snapshot.
  // Transient faults between samples still require a latched revoke.
  template<class Fresh,class Mint>
  bool offerFresh(Fresh& fresh,bool drained,uint32_t frame,uint64_t sample,
                  Mint& mint,Id& published) {
    Context x=fresh();
    return offer(x,drained,frame,sample,[&](Id& candidate){
      if (!mint(candidate)) return false;
      x=fresh();
      return true;
    },published);
  }
  // Explicit trusted decision, separate from data packets. An unanswered
  // offer cannot be promoted by the first motion packet, however recent.
  bool approve(const Context& x, const Ticket& permit) {
    if (!check(x) || state_!=State::Offered || !binding_.link.matches(permit.link) ||
        !(permit.incarnation==binding_.incarnation) || !permit.request.valid() ||
        permit.request==permit.incarnation) return fail(Reason::Denied);
    binding_.request=permit.request;
    state_=State::Granted;
    return true;
  }

  // Test envelope, deliberately distinct from legacy DQC1. Never relabel a
  // queued packet with the current owner. DISARM routes directly to revoke.
  bool receive(const Context& x, const uint8_t* p, unsigned n) {
    if (!check(x) || state_!=State::Granted) return fail(Reason::Denied);
    if (!p || n!=64 || memcmp(p,"M2R1",4) || le32(p+60)!=remoteUs ||
        (le32(p+56)!=1 && le32(p+56)!=2)) return fail(Reason::Packet);
    if (memcmp(p+4,binding_.incarnation.bytes,16) || memcmp(p+20,binding_.request.bytes,16) ||
        le32(p+36)!=binding_.link.session || le32(p+40)!=binding_.link.reconnects)
      return fail(Reason::Session);
    if (occupied_) return fail(Reason::Overwrite);
    Pulse msg{le32(p+44),le32(p+48),le32(p+52),le32(p+56)==2};
    if (!msg.number || msg.number!=accepted_+1 || (!accepted_ && msg.lower))
      return fail(Reason::Order);
    for (unsigned j=0;j<valid_;++j) {
      const auto& s=samples_[j];
      if (s.number!=msg.frame || uint32_t(s.time)!=msg.sourceUs) continue;
      if ((accepted_ && s.time<=currentSource_) || x.now-s.time>=remoteUs)
        return fail(Reason::Source);
      queuedSource_=s.time;
      queued_=msg;
      occupied_=true;
      return true;
    }
    return fail(Reason::Source);
  }

  // A pending command is not effective until this tick. Empty ticks may
  // continue on a still-live previous basis, but never create one. Keep
  // observing while waiting for an approval / first pulse: false without
  // retirement means stay OFF and sample again, never publish or finish.
  bool take(const Context& x, uint32_t frame, uint64_t sample, Pulse& out) {
    out={};
    if (!check(x) || computing_) return fail(Reason::Sequence);
    if (x.now-lastTick_>localUs) return fail(Reason::LocalClock);
    if (!remember(frame,sample)) return false;
    lastTick_=x.now;
    if (!occupied_ && !accepted_) {
      lastFinish_=x.now;
      return false;
    }
    priorSource_=accepted_ ? currentSource_ : issued_;
    if (occupied_) {
      if (x.now-queuedSource_>=remoteUs) return fail(Reason::Expired);
      out=queued_;
      accepted_=out.number;
      currentSource_=queuedSource_;
      occupied_=false;
    }
    if (state_!=State::Granted || !accepted_) return fail(Reason::NotReady);
    computing_=true;
    return true;
  }
  // One serialized owner. Recheck at launch AND at confirmed completion.
  // Revocation must not wait for either phase. Never use this API as a
  // substitute for an independent inhibit while a write is in flight.
 private:
  uint64_t nextExpiry() const {
    const uint64_t localEnd=local_+localUs+1;
    const uint64_t remoteEnd=currentSource_+remoteUs;
    return localEnd<remoteEnd ? localEnd : remoteEnd;
  }
  uint64_t handoffExpiry() const {
    uint64_t limit=nextExpiry();
    if (committedUntil_ && committedUntil_<limit) limit=committedUntil_;
    if (lastFinish_+localUs+1<limit) limit=lastFinish_+localUs+1;
    if (priorSource_+remoteUs<limit) limit=priorSource_+remoteUs;
    return limit;
  }
  bool boundary(const Context& x) {
    if (!check(x) || !computing_) return fail(Reason::Sequence);
    if (x.now-local_>localUs || x.now-lastFinish_>localUs ||
        local_>UINT64_MAX-(localUs+1) || currentSource_>UINT64_MAX-remoteUs ||
        lastFinish_>UINT64_MAX-(localUs+1) || priorSource_>UINT64_MAX-remoteUs)
      return fail(Reason::LocalClock);
    return true;
  }
 public:
  bool launch(const Context& x, Submission& out) {
    out={};
    if (!boundary(x) || submitting_) return fail(Reason::Sequence);
    submitting_=true;
    out={binding_.incarnation,binding_.request,local_,handoffExpiry(),frame_,accepted_};
    return true;
  }
  bool complete(const Context& x, const Submission& receipt, bool confirmed,
                uint64_t* firstInvalidUs=nullptr) {
    if (firstInvalidUs) *firstInvalidUs=0;
    if (!boundary(x) || !submitting_) return fail(Reason::Sequence);
    if (!confirmed || !(receipt.incarnation==binding_.incarnation) ||
        !(receipt.request==binding_.request) || receipt.sample!=local_ ||
        receipt.confirmBefore!=handoffExpiry() || receipt.frame!=frame_ || receipt.command!=accepted_)
      return fail(Reason::Denied);
    committedUntil_=nextExpiry();
    if (firstInvalidUs) *firstInvalidUs=committedUntil_;
    lastFinish_=x.now;
    submitting_=computing_=false;
    return true;
  }
  // Historical no-I/O replays model instantaneous completion only.
  bool finish(const Context& x, uint64_t* firstInvalidUs=nullptr) {
    if (firstInvalidUs) *firstInvalidUs=0;
    Submission s{};
    return launch(x,s) && complete(x,s,true,firstInvalidUs);
  }
};
}  // namespace m2restart
