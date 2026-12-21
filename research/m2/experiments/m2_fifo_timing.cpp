// EDK object inspection only. No entry point, serial, timers or interrupts.
#if !defined(M2_EDK_INSPECT) || !defined(CONFIG_BOARD_ARDUINO_UNO_Q_STM32U585XX)
#error UNO Q EDK inspection only
#endif
#include <zephyr/kernel.h>
#include <zephyr/sys/ring_buffer.h>
#include "m2_fifo_timing.h"

static_assert(CONFIG_TIMER_HAS_64BIT_CYCLE_COUNTER);
static_assert(CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC==160000000);
static_assert(CONFIG_ARDUINO_API_SERIAL_BUFFER_SIZE==1024);
namespace {
struct Queue {
  ring_buf ring;
  uint8_t storage[1024];
  void init(){ring_buf_init(&ring,sizeof storage,storage);}
  unsigned size(){return ring_buf_size_get(&ring);}
  unsigned put(const uint8_t* p,unsigned n){return ring_buf_put(&ring,p,n);}
  unsigned get(uint8_t* p,unsigned n){return ring_buf_get(&ring,p,n);}
  unsigned peek(uint8_t* p,unsigned n){return ring_buf_peek(&ring,p,n);}
};
uint64_t stamp(){
  asm volatile("" ::: "memory");
  const auto t=k_cycle_get_64();
  asm volatile("" ::: "memory");
  return t;
}
}
// Single thread, nonreentrant. Caller supplies independent known fixture bytes.
extern "C" uint32_t inspect_ram_timing(const uint8_t (&packet)[113],unsigned start,
                                       unsigned chunk,bool guarded,m2tx::Timing& r){
  static Queue q;
  static m2tx::Scratch scratch;
  return m2tx::measure(q,scratch,packet,start,chunk,guarded,stamp,r);
}
