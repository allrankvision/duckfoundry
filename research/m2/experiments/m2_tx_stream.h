#pragma once
#include <atomic>
#include <cstdint>

// Diagnostic only. One serialized writer owns the mapping for one run.
// Readers must use the independent submission identity as well as the MCU
// frame. Never reset a live mapping or treat a marker as a drive receipt.
namespace txstream {
enum Stage : uint32_t {
  Initial, OffWrite, OffFlush, GoalLock, GoalWrite, GoalFlush, Fault, Returned
};
struct Key { uint32_t run, serial, frame; };
struct View { Stage stage; uint32_t reason, mask; };
struct NoPause { void operator()(unsigned) const {} };

class StreamPage {
  using Word=std::atomic<uint32_t>;
  static_assert(Word::is_always_lock_free);
  const uint32_t run_;
  Word published_{0};
  struct Slot { Word frame{0}, status{0}; } slots_[2];

  bool active(Key k) const {
    return run_ && k.run==run_ && k.serial && k.serial==published_.load() &&
           slots_[k.serial&1].frame.load()==k.frame;
  }
 public:
  explicit StreamPage(uint32_t run):run_(run){}
  // Require a fresh run before the submission serial would wrap. A frame
  // may wrap or skip, but not move backward or by an ambiguous half range.
  static bool follows(uint32_t prior,uint32_t next){
    return prior!=UINT32_MAX && next==prior+1;
  }
  template<class Hook=NoPause>
  bool begin(Key k,Hook pause={}){
    const uint32_t p=published_.load();
    if(!run_ || k.run!=run_ || !follows(p,k.serial))return false;
    if(p){
      auto& old=slots_[p&1];
      uint32_t delta=k.frame-old.frame.load();
      if(!delta || delta>=0x80000000u || old.status.load()!=Returned)return false;
    }
    auto& s=slots_[k.serial&1];
    s.frame.store(k.frame);
    pause(1);
    s.status.store(Initial);
    pause(2);
    published_.store(k.serial);
    return true;
  }
  bool mark(Key k,Stage stage){
    if(!active(k))return false;
    auto& word=slots_[k.serial&1].status;
    const uint32_t w=word.load();
    const Stage was=Stage(w&7);
    bool ok=false;
    switch(stage){
      case GoalLock: ok=was==Initial;break;
      case GoalWrite: ok=was==GoalLock;break;
      case GoalFlush: ok=was==GoalWrite;break;
      case OffWrite: ok=was==Fault || was==OffFlush;break;
      case OffFlush: ok=was==OffWrite;break;
      case Returned: ok=was==GoalFlush || was==OffFlush;break;
      default: break;
    }
    if(ok)word.store((w&~7u)|stage);
    return ok;
  }
  bool fault(Key k,uint32_t reason,uint32_t mask){
    if(!active(k))return false;
    auto& word=slots_[k.serial&1].status;
    const uint32_t w=word.load();
    if((w>>3) || (w&7)==Returned)return false;
    if(!reason || reason>255 || mask>0x1fffff){reason=255;mask=0;}
    word.store((mask<<11)|(reason<<3)|Fault);
    return true;
  }
  // Only after a successful read of a terminal status. Serials cannot
  // repeat on this mapping, so one publication load suffices.
  bool stillPublished(uint32_t serial) const {
    return serial && published_.load()==serial;
  }
  // All shared accesses are sequentially consistent. A reader suspended
  // across two publications cannot confuse a reused slot with its old frame.
  template<class Hook=NoPause>
  bool read(Key k,View& out,Hook pause={}) const {
    out={};
    if(!active(k))return false;
    pause(3);
    const uint32_t w=slots_[k.serial&1].status.load();
    pause(4);
    if(published_.load()!=k.serial)return false;
    out={Stage(w&7),(w>>3)&255,w>>11};
    return true;
  }
};
}
