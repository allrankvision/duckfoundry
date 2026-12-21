#pragma once
#if (!defined(M2_EDK_INSPECT) && !defined(M2_OFFLINE_REPLAY)) || defined(ARDUINO)
#error Offline inspection only
#endif
#include <stdint.h>

namespace m2alarm {
// One writer. Read only after callbacks quiesce. All values are cycles
// since origin on the same clock. No inference about wall time or cause.
struct Gaps {
  uint64_t first=0, last=0, longest=0, longestEnd=0, tail=0;
  uint32_t calls=0, repeated=0;
  bool invalid=false, closed=false;

  void record(uint64_t now) {
    if (closed || invalid || now<last || calls==UINT32_MAX) {
      invalid=true;
      return;
    }
    if (!calls) first=now;
    else if (now==last) ++repeated;
    else if (now-last>longest) {
      longest=now-last;
      longestEnd=now;
    }
    last=now;
    ++calls;
  }
  // If no callbacks arrived, tail covers the entire observation.
  void close(uint64_t end) {
    if (closed || end<last) invalid=true;
    if (!invalid) tail=end-last;
    closed=true;
  }
};

// Separate bounded inspection window. No allocation or clock read in record.
// On overflow keep the aggregate but never present a truncated window as full.
struct Window {
  static constexpr uint32_t Capacity=256;
  Gaps gaps;
  uint64_t ticks[Capacity]{};

  void record(uint64_t now) {
    const auto i=gaps.calls;
    gaps.record(now);
    if (!gaps.invalid && i<Capacity) ticks[i]=now;
  }
  bool complete() const {
    return gaps.closed && !gaps.invalid && gaps.calls<=Capacity;
  }
};
}
