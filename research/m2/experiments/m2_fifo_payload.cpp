// Scripted interleavings on the offline goal encoder. No live serial port.
#include "m2_fifo_goal.h"
#include "m2_timed_inbox.h"
#include "m2_thread_trial.h"
using m2alarm::Word;
struct Spin{};
struct Denied{};
struct Late{};
static bool partialFailure,changeOwner,withdraw,rejected,started,partial,zeroFill,between,pauseInside;
static constexpr bool joined=true;
static unsigned attempts,mode,position;
static int readyState=1;
static uint64_t first,deadline;
static TimedInbox* inbox;
static Submission submitted;
static Word* edge;
static m2tx::Goal* goal;
static void reject(){rejected=true;edge->stop();inbox->revoke();}
static void inject(unsigned);
static bool room(uint64_t now){
  return edge->room<1>(now-submitted.sample,1130) &&
         inbox->firstFillWindow(submitted,now,1130);
}
#include "generated.inc"

static void inject(unsigned stage){
  if(stage!=0)return;
  auto& q=Serial1.tx.ringbuf;
  assert(q.size()==113);
  if(mode==1)q.at(position)^=1;
  // Permutations preserve the original checksum.
  if(mode==2)std::swap(q.at(7),q.at(14));
  if(mode==3)std::swap(q.at(8),q.at(15));
  if(mode==4)std::swap(q.at(8),q.at(10));
  if(mode==5)std::swap(q.at(8),q.at(12));
}
static void afterFill(){
  // Before ring_buf_get, the just-written byte is still at index zero.
  if(mode==6 && fifo.size()==position)
    Serial1.tx.ringbuf.at(1)^=1;
}

static void run(uint64_t base,unsigned test,unsigned index){
  mode=test;position=index;
  Trial<TimedInbox> trial(base,base,true);
  auto& g=trial.g;
  inbox=&g;
  auto p=trial.packet(1,2999,uint32_t(base));
  assert(g.receive(at(base+1),p.data(),64));
  Pulse pulse{};
  nowUs=base+10000;
  assert(g.take(at(nowUs),3000,nowUs,pulse));
  auto fresh=[] {return at(nowUs);};
  assert(g.launch(fresh,submitted));
  deadline=submitted.confirmBefore;
  Word snapshot;
  edge=&snapshot;
  assert(snapshot.publish(0,deadline-nowUs));
  first=base+16000;
  generation=updated=status=1;
  attempts=calls=yields=0;
  rejected=started=inIrq=false;
  partial=mode==6 || mode==8;
  allowIrq=true;
  fifo.clear();Serial1.tx.ringbuf.clear();
  m2tx::Witness w(1,113,nowUs,deadline);
  observation=&w;
  uint16_t target[15];
  for(unsigned j=0;j<15;++j)target[j]=2001+5*j;
  if(mode==9){target[0]=0;target[14]=4095;}
  if(mode==10)target[0]=4096;
  m2tx::Goal frozen(submitted,target);
  goal=&frozen;
  if(mode==7)target[index]+=1; // Still a well-formed goal with a new checksum.
  uint32_t writes=0;
  try{output(target,writes);}
  catch(const Denied&){assert(rejected);}
  if(rejected){
    assert(g.stopped() && !writes);
    const auto prefix=fifo;
    dispatch();
    assert(fifo==prefix && fifo.size()+Serial1.tx.ringbuf.size()==113);
    uint64_t due=0;
    assert(!g.complete(fresh,submitted,true,due) && !due);
  }
  std::cout<<base<<" "<<mode<<" "<<position<<" "<<fifo.size()<<" "
           <<writes<<" "<<g.stopped()<<" ";
  for(auto b:fifo)printf("%02x",unsigned(b));
  std::cout<<"\n";
}
int main(){
  for(int i=0;i<15;++i)motors[i].id=MOTOR_IDS[i];
  for(uint64_t base:{0ULL,(1ULL<<32)-15000,(2ULL<<32)+1}){
    for(unsigned test:{0,2,3,4,5,8,9,10})run(base,test,0);
    for(unsigned i=0;i<113;++i)run(base,1,i);
    for(unsigned i=1;i<113;++i)run(base,6,i);
    for(unsigned i=0;i<15;++i)run(base,7,i);
  }
}
