// Offline only. Each run starts with an empty private software queue.
// The captured FIFO stream is not an observation of an actual servo.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error host fixture only
#endif
static int allowance;
#include "serial.inc"

int main(){
  for(unsigned i=0;i<15;++i){
    motors[i].id=MOTOR_IDS[i];
    motors[i].desPos=2047;
  }
  status=updated=1;
  generation=1;
  for(unsigned cut=0;cut<=113;++cut)for(unsigned path=0;path<3;++path){
    fifo.clear();
    Serial1.tx.ringbuf.clear();
    m2tx::Witness observer(1,113,100,4000);
    observation=&observer;
    nowUs=100;
    yields=0;
    syncWriteGoalsFromDesPos();
    auto& queue=Serial1.tx.ringbuf;
    assert(queue.size()==113);
    allowance=cut;
    dispatch();
    assert(fifo.size()==cut && queue.size()==113-cut);
    // Counterfactuals at the interruption. Never use as recovery logic.
    // 0: resume FIFO, 1: remove queued tail, 2: retain isolation.
    if(path==1)queue.clear();
    allowance=path==2?0:121;
    allowIrq=true;
    bool returned=true;
    try{setTorqueEnable(false);}catch(const Timeout&){returned=false;}
    assert(returned==(path!=2));
    assert(queue.size()==(path==2?121-cut:0));
    printf("%u %u %zu %u ",cut,path,queue.size(),unsigned(returned));
    for(auto b:fifo)printf("%02x",b);
    printf("\n");
  }
}
