// Private host-only fake port and virtual IRQs. No Arduino transport.
#include "m2_tx_witness.h"
#include <algorithm>
#include <cassert>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <vector>
using std::min;
using Ring=std::vector<uint8_t>;
struct Timeout {};
static int status, updated, yields, calls, errorFill;
static bool inIrq, allowIrq;
static Ring fifo;
static m2tx::Witness *observation;
static uint64_t nowUs;
static unsigned generation;
constexpr int K_FOREVER=0,K_NO_WAIT=1;
static void k_sem_take(int*,int) {}
static void k_sem_give(int*) {}
static void k_mutex_lock(int*,int) {}
static void k_mutex_unlock(int*) {}
static int motorsMu;
constexpr float tick=360.0f/4095;
static int uart_irq_update(int) { return updated; }
static int uart_irq_rx_ready(int) { return 0; }
static int uart_fifo_read(int,uint8_t*,int) { return 0; }
static void uart_irq_tx_enable(int) {}
static void uart_irq_tx_disable(int) {}
static int uart_irq_tx_ready(int) { return 1; }
static int uart_irq_tx_complete(int) { if(!inIrq)++calls; return status; }
static int uart_fifo_fill(int,const uint8_t* p,int n) {
  if (errorFill) { observation->filled(nowUs,-1); return -1; }
  fifo.insert(fifo.end(),p,p+n);
  observation->filled(nowUs,n);
  return n;
}
static size_t ring_buf_put(Ring* r,const uint8_t* p,size_t n) {
  r->insert(r->end(),p,p+n);return n;
}
static size_t ring_buf_size_get(Ring* r){ return r->size(); }
static void ring_buf_peek(Ring* r,uint8_t* p,int n){ memcpy(p,r->data(),n); }
static void ring_buf_get(Ring* r,uint8_t*,int n){ r->erase(r->begin(),r->begin()+n); }
namespace arduino {
struct ZephyrSerial {
  struct Queue {int sem=0;Ring ringbuf;} tx,rx;
  int uart=0;
  size_t write(const uint8_t*,size_t);
  void flush();
  void IrqHandler();
};
}
static arduino::ZephyrSerial Serial1;
static void dispatch() {
  inIrq=true;
  Serial1.IrqHandler();
  inIrq=false;
}
static void k_yield(){
  if (++yields>4) throw Timeout{};
  if(allowIrq) dispatch();
}
static void yield(){ k_yield(); }
struct Motor {uint8_t id;uint16_t desPos;float desAngleDeg;};
static Motor motors[15];
#include "pinned_tx.inc"

static void delayedFill(){
  for(uint64_t start:{uint64_t(100),UINT64_MAX-4000}){
    for(unsigned mode=0;mode<7;++mode){
      m2tx::Witness w(1,113,start,start+3000);
      if(mode!=4)w.irq(1,start,1,113,1);
      w.filled(start,100);
      w.irq(1,start+2000,1,13,1);
      w.filled(start+2000,13);
      uint64_t at=start+(mode==1 ? 2129 : 2130);
      w.irq(1,at,1,0,1);
      if(mode==5)w.revoke();
      bool ok=w.localIdle(mode==2 ? 2:1,mode==3 ? start+3000:mode==6 ? at-1:at);
      assert(ok==(mode==0));
      if(!ok)assert(!w.localIdle(1,at));
    }
    m2tx::Witness late(1,113,start,start+3000);
    late.irq(1,start+2500,1,113,1);
    late.filled(start+2500,113);
    late.irq(1,start+2999,1,0,1);
    assert(!late.localIdle(1,start+2999));
  }
}
int main(){
  delayedFill();
  for(int i=0;i<15;++i)motors[i].id=MOTOR_IDS[i];
  uint16_t target[15]{};
  std::fill_n(target,15,2047);
  for(int mode=0;mode<12;++mode){
    Serial1.tx.ringbuf.clear();fifo.clear();
    generation=1; nowUs=100; calls=yields=0;
    updated=mode==6 ? -1:1;
    status=mode==1 ? -ENOSYS:mode==2 ? -ENOTSUP:mode==3 ? 0:1;
    allowIrq=mode!=4;errorFill=mode==5;
    m2tx::Witness witness(1,113,100,3899);
    observation=&witness;
    uint32_t writes=0;
    try {output(target,writes);} catch(const Timeout&){}
    // No second IRQ yet. The cached pre-fill idle bit is insufficient.
    assert(!witness.localIdle(generation,nowUs));
    if(mode==7)witness.revoke();
    if(mode==8)generation++;
    nowUs=mode==9 ? 3899:(mode==11 ? 1229:1230);
    if(mode!=10 && allowIrq)dispatch();
    assert(witness.localIdle(generation,nowUs)==(mode==0));
    assert(writes==unsigned(mode!=3 && mode!=4 && mode!=5));
    if(writes) {
      assert(fifo.size()==113 && fifo[2]==254 && fifo[4]==131 && fifo[5]==42);
      unsigned sum=0;
      for(size_t i=2;i<fifo.size();++i)sum+=fifo[i];
      assert((sum&255)==255);
    }
    std::printf("%d,%u,%zu,%d,%d\n",mode,writes,fifo.size(),calls,witness.localIdle(generation,nowUs));
  }
  Serial1.tx.ringbuf.clear();
  readAllState();
  auto& request=Serial1.tx.ringbuf;
  assert(request.size()==23 && request[4]==130 && request[5]==56 && request[6]==10);
  std::printf("read,%zu,%u,%u\n",request.size(),request[5],request[6]);
}
