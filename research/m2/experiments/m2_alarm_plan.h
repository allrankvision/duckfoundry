#pragma once
#include <stdint.h>

// Diagnostic wake-up only, never a watchdog or an output permit.
// For this EDK, uptime has 100 us ticks. Read the tick first, then sample
// remaining time on a continuous clock with the same rate. Recheck the
// tick before scheduling, and recheck the original deadline on wake-up.
// No bound on preemption, clock drift, IRQ latency or execution is assumed.
namespace m2alarm {
constexpr uint32_t tickUs=100;
constexpr int64_t plan(int64_t baseTick,uint64_t nowUs,uint64_t firstInvalidUs){
  if(baseTick<0 || nowUs>=firstInvalidUs)return -1;
  // Only model the existing local output horizon. Narrow after checking
  // the full-width difference to avoid a runtime 64-bit division helper.
  const auto left=firstInvalidUs-nowUs;
  if(left>20001)return -1;
  const auto delta=(uint32_t(left)-1)/tickUs;
  if(!delta || delta>=uint64_t(INT64_MAX-baseTick))return -1;
  return baseTick+int64_t(delta);
}
constexpr bool pending(int64_t baseTick,int64_t current,int64_t target){
  return baseTick>=0 && current>=baseTick && current<target && target<INT64_MAX;
}
}
