// Relocatable comparison only. No hardware access or runnable entry point.
#if !defined(M2_EDK_INSPECT) || !defined(CONFIG_BOARD_ARDUINO_UNO_Q_STM32U585XX)
#error UNO Q EDK inspection only
#endif
#include <zephyr/kernel.h>
#include <zephyr/sys/ring_buffer.h>
#include "m2_fifo_peek.h"

static_assert(CONFIG_ARDUINO_API_SERIAL_BUFFER_SIZE>=113);
static_assert(CONFIG_UART_INTERRUPT_DRIVEN && CONFIG_RING_BUFFER);
static_assert(sizeof(m2tx::Scratch)==113);

extern "C" bool inspect_goal(m2tx::Goal& goal,const m2restart::Submission& s,
                             ring_buf* ring,uint8_t* slice,m2tx::Scratch& scratch){
  const uint32_t queued=ring_buf_size_get(ring);
  const uint32_t n=queued<8?queued:8;
#ifdef M2_STACK_COPY
  uint8_t snapshot[113];
  if(!n || ring_buf_peek(ring,slice,n)!=n)return false;
  if(queued==113 && ring_buf_peek(ring,snapshot,113)!=113)return false;
  return goal.matches(s,snapshot,queued,slice,n);
#else
  return m2tx::inspect(goal,s,scratch,queued,slice,n,[&](uint8_t* out,uint32_t size){
    return ring_buf_peek(ring,out,size);
  });
#endif
}
