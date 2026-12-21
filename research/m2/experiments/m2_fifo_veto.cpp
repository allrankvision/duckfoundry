// Host-only, exclusive empty queue, one goal, no other traffic. A rejected
// buffer stays quarantined. No retry, line reset, or claim of physical stop.
#include "m2_alarm_word.h"
#include <cassert>
#if defined(NDEBUG)
#error assertions required
#endif
using m2alarm::Word;
static Word* edge;
struct Spin{};
struct Denied{};
struct Late{};
static bool partialFailure,changeOwner,withdraw,rejected, started, partial, zeroFill, between, pauseInside;
static unsigned attempts;
static int readyState;
static uint64_t first;
constexpr uint32_t deadline=4000;
static void reject(){rejected=true;edge->stop();}
#include "generated.inc"

int main(){
  for(int i=0;i<15;++i) motors[i].id=MOTOR_IDS[i];
  uint16_t target[15];
  std::fill_n(target,15,2047);
  Ring reference;
  for(unsigned mode=0;mode<18;mode++){
    Word active;
    edge=&active;
    assert(active.publish(0,deadline));
    nowUs=100;
    assert(active.room<1>(nowUs,1130)); // common application-side check
    first=mode==1?2869:mode==2?2870:mode==3?2871:mode==4?4000:mode==5?9000:200;
    generation=1;
    readyState=mode==6?-ENOSYS:mode==13?0:1;
    updated=mode==7?-ENOTSUP:1;
    zeroFill=mode==8;
    errorFill=mode==9;
    partialFailure=mode==14;
    changeOwner=mode==15;
    withdraw=mode==16;
    partial=mode==10 || mode==11 || partialFailure;
    between=mode==11;
    pauseInside=mode==12;
    rejected=started=inIrq=false;
    allowIrq=mode!=17;
    status=1;
    attempts=calls=yields=0;
    fifo.clear();Serial1.tx.ringbuf.clear();
    m2tx::Witness w(1,113,nowUs,deadline);
    observation=&w;
    uint32_t writes=0;
    unsigned outcome=0;
    try{output(target,writes);}
    catch(const Denied&){outcome=1;}
    catch(const Late&){outcome=4;}
    catch(const Spin&){outcome=2;}
    catch(const Timeout&){outcome=3;}
    if(!mode) {
      reference=fifo;
      assert(reference.size()==113 && reference[4]==131 && reference[5]==42);
    }
    assert(fifo.empty() || reference==fifo ||
           (partialFailure && fifo.size()==1 && fifo[0]==reference[0]));
    if(rejected){
      // A later wake must not restart a quarantined goal.
      readyState=updated=1;zeroFill=false;errorFill=0;
      const auto before=fifo;
      partialFailure=false;
      dispatch();
      assert(before==fifo && Serial1.tx.ringbuf.size()+fifo.size()==113 && !writes);
    }
    printf("%u %u %u %zu %u %u %llu\n",mode,outcome,writes,fifo.size(),
           attempts,unsigned(rejected),(unsigned long long)nowUs);
  }
}
