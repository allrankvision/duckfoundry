#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(__ZEPHYR__)
#error Host-only diagnostic
#endif
#include <atomic>
#include <cstdint>

namespace txwatch {
// One writer, one fresh mapping per attempt. The run and frame never change.
// An observation identifies the last published boundary, not motion or torque.
enum Stage : uint32_t {
  Initial, OffWrite, OffFlush, GoalLock, GoalWrite, GoalFlush, Fault, Returned
};
struct Snapshot {
  Stage stage;
  uint32_t reason, mask;
};
class Page {
  const uint32_t run_,frame_;
  std::atomic<uint32_t> word_{0};
  static_assert(std::atomic<uint32_t>::is_always_lock_free);
 public:
  Page(uint32_t run,uint32_t frame):run_(run),frame_(frame){}
  bool read(uint32_t run,uint32_t frame,Snapshot& out) const {
    out={};
    if (!run || run!=run_ || frame!=frame_) return false;
    uint32_t w=word_.load(std::memory_order_acquire);
    out={Stage(w&7), (w>>3)&255, w>>11};
    return true;
  }
  void mark(Stage stage) {
    auto w=word_.load(std::memory_order_relaxed);
    word_.store((w&~7u)|stage,std::memory_order_release);
  }
  void fault(uint32_t reason,uint32_t mask) {
    if (word_.load(std::memory_order_relaxed)>>3) return;
    if (!reason || reason>255 || mask>0x1fffff) {reason=255;mask=0;}
    word_.store((mask<<11)|(reason<<3)|Fault,std::memory_order_release);
  }
};

// Observer-owned deadline in a single monotonic domain. Diagnostic updates
// never acknowledge a submission. Preserve the first overdue observation.
class Deadline {
  uint32_t run_, frame_;
  uint64_t due_, last_=0;
  bool stopped_=false;
  Snapshot first_{};
 public:
  Deadline(uint32_t run,uint32_t frame,uint64_t due):run_(run),frame_(frame),due_(due){}
  bool pending(const Page& page,uint64_t now){
    if(stopped_)return false;
    Snapshot value{};
    if(!page.read(run_,frame_,value) || now<last_ || now>=due_){
      stopped_=true;
      first_=value;
      return false;
    }
    last_=now;
    return true;
  }
  Snapshot first() const {return first_;}
};
}
