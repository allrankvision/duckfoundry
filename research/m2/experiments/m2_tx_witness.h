#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Serialized host simulation only
#endif
#include <stddef.h>
#include <stdint.h>

// A single simulated submission on an initially idle, exclusive port.
// Never convert a local UART idle observation into a drive receipt.
namespace m2tx {
class Witness {
  uint64_t generation_, deadline_, last_, earliest_;
  size_t remaining_;
  bool failed_=false, idle_=false, observed_=false;
  void reject() { failed_=true; idle_=false; }
 public:
  Witness(uint64_t generation, size_t size, uint64_t start, uint64_t deadline)
      : generation_(generation), deadline_(deadline), last_(start),
        earliest_(start), remaining_(size) {
    if (!generation || !size || deadline<=start) reject();
  }
  // Called after a successful IRQ status update, BEFORE any new FIFO fill.
  void irq(uint64_t generation, uint64_t now, int updated, size_t queued, int complete) {
    if (failed_) return;
    if (generation!=generation_ || updated!=1 || now<last_ || now>=deadline_ ||
        queued!=remaining_ || (complete!=0 && complete!=1)) return reject();
    last_=now;
    observed_=true;
    if (idle_ && complete!=1) return reject();
    if (!remaining_ && complete==1) {
      if (now<earliest_) return reject();
      idle_=true;
    }
  }
  // Each fill is timed separately. Gaps cannot be used to transmit later bytes.
  void filled(uint64_t now,int count) {
    if (!observed_ || failed_ || idle_ || count<=0 || size_t(count)>remaining_ ||
        now<last_ || now>=deadline_) return reject();
    last_=now;
    if (earliest_<now) earliest_=now;
    // 1 Mbps, 8N1. Deadline is exclusive. Check before addition for overflow.
    if (uint64_t(count)>(deadline_-1-earliest_)/10) return reject();
    earliest_+=uint64_t(count)*10;
    remaining_-=size_t(count);
  }
  void revoke() { reject(); }
  bool localIdle(uint64_t generation,uint64_t now) {
    if (generation!=generation_ || now<last_ || now>=deadline_) reject();
    last_=now;
    return idle_ && !failed_;
  }
};
}
