// Relocatable inspection only. No entry point, actuator, GPIO or UART.
#if !defined(M2_EDK_INSPECT) || !defined(CONFIG_BOARD_ARDUINO_UNO_Q_STM32U585XX)
#error UNO Q EDK inspection only
#endif
#include <zephyr/kernel.h>
#include "m2_alarm_word.h"
#include "m2_irq_gaps.h"
static_assert(CONFIG_SYS_CLOCK_TICKS_PER_SEC==10000);
static_assert(CONFIG_TIMER_HAS_64BIT_CYCLE_COUNTER);
static_assert(CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC==160000000);
namespace {
constexpr unsigned Scale=CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC/1000000;
struct Probe {
  k_timer timer;
  uint64_t origin;
  m2alarm::Word edge;
  m2alarm::Evidence evidence;
  m2alarm::Window window;
};
void wake(k_timer* timer) {
  auto& p=*static_cast<Probe*>(k_timer_user_data_get(timer));
  uint64_t sampled;
  p.evidence.witness<Scale>(p.edge,[&]{
    sampled=k_cycle_get_64()-p.origin;
    return sampled;
  });
  p.window.record(sampled);
}
}
// Only for inspecting the target object. Construct one fresh probe
// before use and keep it alive until the timer and callbacks quiesce.
extern "C" void inspect_periodic(Probe* p) {
  k_timer_init(&p->timer,wake,nullptr);
  k_timer_user_data_set(&p->timer,p);
  p->origin=k_cycle_get_64();
  k_timer_start(&p->timer,K_TICKS(1),K_TICKS(1));
}
extern "C" bool inspect_deadline(Probe* p,uint32_t prior,uint32_t next) {
  return p->edge.stage(prior,next);
}
// Call only after validating a provisional extension, never from the IRQ.
extern "C" bool inspect_finish(Probe* p,uint32_t prior,uint32_t next) {
  const auto clock=[p]{return k_cycle_get_64()-p->origin;};
  return p->edge.finish<Scale>(prior,next,clock(),clock,true);
}
extern "C" bool inspect_veto(Probe* p) {
  return !p->edge.room<Scale>(k_cycle_get_64()-p->origin,1130);
}
extern "C" bool inspect_evidence(Probe* p,m2alarm::Word::Reading* r,uint64_t* cycles) {
  return p->evidence.read(*r,*cycles);
}

// Caller supplies the end of the observation in origin-relative cycles.
// Only after timer shutdown and callback quiescence, never a live poll.
extern "C" void inspect_gaps_closed(Probe* p,uint64_t end,m2alarm::Gaps* out) {
  p->window.gaps.close(end);
  *out=p->window.gaps;
}

// Borrow only while the closed probe remains alive. Never copy in the IRQ.
extern "C" const uint64_t* inspect_samples_closed(const Probe* p) {
  return p->window.complete() ? p->window.ticks : nullptr;
}
