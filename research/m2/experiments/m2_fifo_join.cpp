// Deterministic host interleavings. One immutable submission and one exclusive
// queue until flush returns. Never invoke Guard or consume packets from IRQ.
#include "m2_timed_inbox.h"
#include "m2_thread_trial.h"
using m2alarm::Word;
struct Spin{};
struct Denied{};
struct Late{};
static bool partialFailure,changeOwner,withdraw,rejected,started,partial,zeroFill,between,pauseInside;
static unsigned attempts;
static int readyState=1;
static uint64_t first,deadline;
static TimedInbox* inbox;
static Submission submitted;
static bool joined;
static Word* edge;
static void reject(){rejected=true;edge->stop();inbox->revoke();}
static void inject(unsigned);
static bool room(uint64_t now){
  if(!edge->room<1>(now-submitted.sample,1130))return false;
  return !joined || inbox->firstFillWindow(submitted,now,1130);
}
#include "generated.inc"

static unsigned event;
static Packet nextPacket;
static void inject(unsigned stage){
  if(event/5!=stage)return;
  switch(event%5){
    case 0: return;
    case 1: inbox->revoke();return;
    case 2: nextPacket[4]^=1;break;
    case 3: break;
    case 4: nowUs=deadline;return;
  }
  assert(inbox->receive(at(nowUs),nextPacket.data(),64));
}
int main(){
  for(int i=0;i<15;++i)motors[i].id=MOTOR_IDS[i];
  uint16_t target[15];
  std::fill_n(target,15,2047);
  Ring reference;
  for(unsigned wrap:{0,1})for(bool link:{false,true})for(event=0;event<18;++event){
    joined=link;
    const uint64_t base=wrap?uint64_t(UINT32_MAX)-15000:0;
    Trial<TimedInbox> trial(base,base);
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
    assert(deadline==base+20001 && submitted.sample==nowUs);
    nextPacket=trial.packet(2,3000,uint32_t(nowUs));
    Word snapshot;
    edge=&snapshot;
    assert(snapshot.publish(0,deadline-nowUs));
    first=event<15?base+16000:deadline-(1146-event);
    generation=updated=status=1;
    attempts=calls=yields=0;
    rejected=started=inIrq=false;
    partial=event>=10 && event<15;
    allowIrq=true;
    fifo.clear();Serial1.tx.ringbuf.clear();
    m2tx::Witness w(1,113,nowUs,deadline);
    observation=&w;
    uint32_t writes=0;
    try{output(target,writes);}
    catch(const Denied&){assert(rejected);}
    catch(const Late&){assert(!writes);}
    if(!event && !link && !wrap){reference=fifo;assert(reference.size()==113);}
    assert(fifo.empty() || fifo==reference);
    if(rejected){
      assert(fifo.empty() && !attempts && !writes && g.stopped());
      dispatch();
      assert(fifo.empty() && Serial1.tx.ringbuf.size()==113);
    }
    // No simulated line completion, so never acknowledge or renew.
    printf("%u %u %u %zu %u %u\n",wrap,unsigned(link),event,fifo.size(),writes,unsigned(g.stopped()));
  }
}
