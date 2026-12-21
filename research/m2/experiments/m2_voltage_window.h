#pragma once
#include <stdint.h>

// Diagnostic only. Evaluate after parsing one state window, before reset.
// Preserve raw voltage even on alarm. Never replace the alarm path with this.
namespace m2voltage {
struct Window {
  uint16_t observed=0, ambiguous=0, alarm=0, invalid=0, outside=0;
  uint8_t deciV[15]{};
  bool complete() const {
    return observed==0x7fff && !(ambiguous|alarm|invalid);
  }
};
template<class Replies>
Window inspect(const Replies& replies, uint16_t positions, uint16_t paired,
               const uint8_t (&voltage)[15], uint16_t checksum, uint16_t invalidPosition) {
  Window result;
  result.observed=replies.full & paired;
  result.ambiguous=replies.duplicate | replies.other | replies.shortReply | checksum;
  result.invalid=invalidPosition | (result.observed & ~positions);
  for(unsigned i=0;i<15;i++){
    const uint16_t bit=1u<<i;
    if(replies.headerOr[i] || replies.statusOr[i]) result.alarm|=bit;
    if(!(result.observed & bit)) continue;
    const auto v=voltage[i];
    result.deciV[i]=v;
    if(!v || v==255) result.invalid|=bit;
    else if(v<75 || v>86) result.outside|=bit;
  }
  return result;
}
}
