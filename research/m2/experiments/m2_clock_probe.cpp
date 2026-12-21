// Compile and inspect relocations only. No entry point or actuator code.
#if !defined(M2_EDK_INSPECT) || !defined(CONFIG_BOARD_ARDUINO_UNO_Q_STM32U585XX)
#error UNO Q EDK inspection only
#endif
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include "m2_alarm_plan.h"
static_assert(CONFIG_SYS_CLOCK_TICKS_PER_SEC*m2alarm::tickUs==1000000);
static_assert(CONFIG_TIMEOUT_64BIT);
#ifdef M2_NODE
extern "C" const device* inspect_node(){return DEVICE_DT_GET(DT_NODELABEL(M2_NODE));}
#else
// Use the EDK macros themselves for the archived time windows.
#define ROW(t) {K_USEC(t).ticks,m2alarm::plan(0,0,t)},
struct Conversion { int64_t relative,early; };
extern "C" const Conversion table[] __attribute__((section(".m2table"),used))={
#include "times.inc"
};
#undef ROW
extern "C" bool inspect_timer(k_timer* timer,k_timer_expiry_t callback,
                               int64_t base,uint64_t now,uint64_t edge){
  k_timer_init(timer,callback,nullptr);
  const auto target=m2alarm::plan(base,now,edge);
  if(!m2alarm::pending(base,k_uptime_ticks(),target))return false;
  k_timer_start(timer,K_TIMEOUT_ABS_TICKS(target),K_NO_WAIT);
  return true;
}
#endif
