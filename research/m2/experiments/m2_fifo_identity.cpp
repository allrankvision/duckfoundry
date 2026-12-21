// Offline, synthetic submissions using the archived IRQ and goal encoder.
#include "m2_timed_inbox.h"
#include "m2_fifo_goal.h"
static m2tx::Goal* goal;
#include "m2_thread_trial.h"
using m2alarm::Word;
struct Spin{};
struct Denied{};
struct Late{};
static bool partialFailure,changeOwner,withdraw,rejected,started,partial,zeroFill,between,pauseInside;
static constexpr bool joined=true;
static unsigned attempts,mode;
static int readyState=1;
static uint64_t first,deadline;
static TimedInbox* inbox;
static Submission submitted;
static Word* edge;
static void reject(){rejected=true;edge->stop();inbox->revoke();}
static void inject(unsigned stage){
  if(mode==stage+4)inbox->revoke();
}
static bool room(uint64_t now){
  return edge->room<1>(now-submitted.sample,1130) &&
         inbox->firstFillWindow(submitted,now,1130);
}
#include "generated.inc"

static void run(uint64_t base,unsigned test){
  mode=test;
  Trial<TimedInbox> trial(base,base,true);
  auto& g=trial.g;
  inbox=&g;
  m2alarm::Evidence timer;
  auto fresh=[] {return at(nowUs);};
  auto p=trial.packet(1,2999,uint32_t(base));
  assert(g.receive(at(base+1),p.data(),64));
  Pulse pulse{};
  uint64_t due=0;
  // The last two launches share the same remote deadline, despite
  // different local samples. Complete the first before reusing its receipt.
  Submission prev{};
  for(unsigned i=1;i<=8;i++){
    nowUs=base+i*8000;
    assert(g.take(fresh(),2999+i,nowUs,pulse));
    assert(g.launch(fresh,prev));
    assert(g.complete(fresh,prev,true,due));
    g.witnessAlarm(timer,[&]{return (nowUs-base+100)*160;});
  }
  assert(prev.confirmBefore==base+75000 && due==prev.confirmBefore);
  submitted=prev;
  bool taken=false,launched=false;
  if(mode!=8){
    auto next=trial.packet(2,3007,uint32_t(nowUs));
    nowUs+=4000;
    assert(g.receive(fresh(),next.data(),64));
    if(mode==1)g.revoke();
    nowUs+=4000;
    taken=g.take(fresh(),3008,nowUs,pulse);
    if(mode==2)g.revoke();
    launched=g.launch(fresh,submitted);
    if(mode==3)g.revoke();
    if(launched){
      assert(submitted.confirmBefore==prev.confirmBefore && submitted.command==2);
      if(mode==7)submitted=prev;
      if(mode==9)submitted.incarnation.bytes[0]^=1;
      if(mode==10)submitted.request.bytes[0]^=1;
      if(mode==11)submitted.frame--;
      if(mode==12)submitted.command--;
      if(mode==13)submitted.sample--;
    }
  }
  uint32_t writes=0;
  fifo.clear();Serial1.tx.ringbuf.clear();
  if(launched || mode==8){
    Word snapshot;
    edge=&snapshot;
    deadline=submitted.confirmBefore;
    assert(snapshot.publish(0,deadline-submitted.sample));
    first=base+73000;
    generation=updated=status=1;
    attempts=calls=yields=0;
    rejected=started=inIrq=false;
    partial=mode==6;
    allowIrq=true;
    m2tx::Witness w(1,113,nowUs,deadline);
    observation=&w;
    uint16_t target[15];
    std::fill_n(target,15,2047);
    m2tx::Goal frozen(submitted,target);
    goal=&frozen;
    try{output(target,writes);}
    catch(const Denied&){assert(rejected);}
    catch(const Late&){assert(!writes);}
    if(rejected){
      assert(!attempts && fifo.empty() && !writes);
      dispatch();
      assert(fifo.empty() && Serial1.tx.ringbuf.size()==113);
    }
  }
  assert(fifo.empty() || fifo.size()==113);
  if(g.stopped()){
    assert(!g.complete(fresh,submitted,true,due) && !due);
    assert(!g.launch(fresh,submitted));
  }
  std::cout<<base<<" "<<mode<<" "<<taken<<" "<<launched<<" "<<fifo.size()
           <<" "<<writes<<" "<<g.stopped()<<"\n";
}
int main(){
  for(int i=0;i<15;++i)motors[i].id=MOTOR_IDS[i];
  for(uint64_t base:{0ULL,(1ULL<<32)-70500,(2ULL<<32)+1})
    for(unsigned test=0;test<14;++test)run(base,test);
}
