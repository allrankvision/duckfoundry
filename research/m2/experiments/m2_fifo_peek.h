#pragma once
#include "m2_fifo_goal.h"

namespace m2tx {
// One scratch area per exclusive queue, allocated outside the IRQ.
// Reader copies a prefix without consuming it, including across wrap.
struct Scratch {uint8_t prefix[113];};

template<class Peek>
bool inspect(Goal& goal,const m2restart::Submission& s,Scratch& scratch,
             size_t queued,uint8_t* slice,size_t count,Peek peek){
  if(!count || !slice || count>8 || count>queued || queued>113)return goal.quarantine();
  if(queued==113){
    if(peek(scratch.prefix,113)!=113)return goal.quarantine();
    memcpy(slice,scratch.prefix,count);
  }else if(size_t(peek(slice,count))!=count)return goal.quarantine();
  return goal.matches(s,scratch.prefix,queued,slice,count);
}
}
