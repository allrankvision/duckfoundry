#pragma once
#include "m2_voltage_span.h"

// Read only through the existing frozen, tag-bound diagnostic pages.
// Constant local scope, not an identifier. M2B1 binds the outer trial.
namespace m2voltage {
constexpr uint32_t Offset=3981, Magic=0x4d325631, First=3000, Length=2004;
constexpr unsigned Header=7, AxisWords=4, EventWords=9;
constexpr unsigned Words=Header+15*AxisWords+2*EventWords;
struct Trace {
  Span span{Magic, First, Length};
  void record(uint32_t seq,const Window& w) {
    if(seq>=First && seq-First<Length) span.observe(Magic,seq,w);
  }
  uint32_t read(unsigned i) const {
    auto r=span.read(Magic,First,Length);
    if(!r || i>=Words)return 0;
    if(i<Header){
      const uint32_t h[]={Magic,Words,First,Length,
          r->missing|(uint32_t(r->ambiguous)<<16),
          r->alarm|(uint32_t(r->invalid)<<16),r->outside};
      return h[i];
    }
    i-=Header;
    if(i<15*AxisWords){
      const auto& a=r->axes[i/AxisWords];
      const uint32_t h[]={a.valid,a.lowAt,a.highAt,a.low|(uint32_t(a.high)<<8)};
      return h[i%AxisWords];
    }
    i-=15*AxisWords;
    const auto& event=i<EventWords?r->quality:r->excursion;
    const auto& w=event.evidence;
    i%=EventWords;
    if(i<5){
      uint32_t h[]={event.count,event.first,w.observed|(uint32_t(w.ambiguous)<<16),
                    w.alarm|(uint32_t(w.invalid)<<16),w.outside};
      return h[i];
    }
    uint32_t word=0;
    for(unsigned j=0;j<4;j++){
      unsigned axis=4*(i-5)+j;
      if(axis<15)word|=uint32_t(w.deciV[axis])<<(8*j);
    }
    return word;
  }
};
}
