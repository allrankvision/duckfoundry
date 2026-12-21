#pragma once
#include "m2_voltage_window.h"

namespace m2voltage {
// One owner, one predetermined finite capture. No output or transport.
// A gap invalidates the capture; later samples cannot repair it. The owner
// must bind a nonzero run ID and retire the object before any session change.
class Span {
  uint32_t run_,start_,length_,count_=0;
  bool broken_=false;
public:
  struct Axis {
    uint32_t valid=0, lowAt=0, highAt=0;
    uint8_t low=0, high=0;
  };
  struct Incident {
    uint32_t count=0,first=0;
    Window evidence{};
    void record(uint32_t seq,const Window& w) {
      if(!count++) {first=seq; evidence=w;}
    }
  };
  struct Report {
    Axis axes[15]{};
    Incident quality, excursion;
    uint16_t missing=0, ambiguous=0, alarm=0, invalid=0, outside=0;
  };
private:
  Report report_{};
public:
  Span(uint32_t run,uint32_t first,uint32_t length)
      :run_(run),start_(first),length_(length) {}
  bool observe(uint32_t run,uint32_t seq,const Window& w) {
    if(broken_ || !run || run!=run_ || count_>=length_ || seq!=start_+count_) {
      broken_=true;
      return false;
    }
    ++count_;
    auto& r=report_;
    r.missing|=0x7fff & ~w.observed;
    r.ambiguous|=w.ambiguous;
    r.alarm|=w.alarm;
    r.invalid|=w.invalid;
    if(!w.complete()) r.quality.record(seq,w);
    // Keep an unambiguous out-of-range measurement even when the servo
    // reports an alarm. Never use an ambiguous value as a valid extremum.
    uint16_t usable=w.observed & ~(w.ambiguous | w.invalid);
    if(w.outside & usable) {
      r.outside|=w.outside & usable;
      r.excursion.record(seq,w);
    }
    for(unsigned i=0;i<15;i++) {
      if(!(usable & (1u<<i))) continue;
      auto& a=r.axes[i];
      uint8_t v=w.deciV[i];
      if(!a.valid || v<a.low){a.low=v; a.lowAt=seq;}
      if(!a.valid || v>a.high){a.high=v; a.highAt=seq;}
      ++a.valid;
    }
    return true;
  }
  // Completion only means that every window was seen. Consumers must
  // separately inspect quality, per-axis coverage, alarms and excursions.
  const Report* read(uint32_t run,uint32_t first,uint32_t length) const {
    return !broken_ && run_ && run==run_ && first==start_ && length &&
           length==length_ && count_==length_ ? &report_ : nullptr;
  }
};
}
