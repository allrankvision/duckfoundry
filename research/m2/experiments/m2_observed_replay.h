#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline replay only
#endif
#include <cstdlib>
#include "m2_observed_handoff.h"

namespace observed {
struct Branch {
  Trial t;
  txstream::StreamPage page{17};
  ObservedHandoff watch{t.guard,page,17};
  Submission sent{};
  txstream::Key key{};
  bool launch(){
    return watch.launch(t.x,sent,key) && page.begin(key) &&
           page.mark(key,txstream::GoalLock) && page.mark(key,txstream::GoalWrite);
  }
  bool returned(){
    return page.mark(key,txstream::GoalFlush) && page.mark(key,txstream::Returned);
  }
  bool prefix(uint64_t first,const std::vector<Step>& steps,unsigned n){
    if(!t.begin(first))return false;
    for(unsigned j=0;j<n;++j){
      if(!steps[j].apply(t,3000+j)){
        if(t.guard.retired())return false;
        continue;
      }
      if(!launch() || !returned() ||
         !watch.complete(t.x,sent,true,[&]{return t.x;}))return false;
    }
    return true;
  }
};
using Stop=ObservedHandoff::Stop;
}
static int observedReplay(){
  using namespace observed;
  uint64_t first;
  std::vector<Step> steps;
  if(!loadSteps(first,steps))return 1;
  Branch normal;
  if(!normal.t.begin(first))return 1;
  for(unsigned i=0;i<steps.size();++i){
    const uint32_t tick=3000+i;
    if(!steps[i].apply(normal.t,tick)){
      if(normal.t.guard.retired())break;
      continue;
    }
    if(!normal.launch())break;
    const auto check=steps[i].check,edge=normal.watch.deadline();
    if(!normal.returned() || !normal.watch.complete(normal.t.x,normal.sent,true,
        [&]{return normal.t.x;}))return 2;
    const auto next=normal.watch.deadline();
    if(edge<=check || edge>next)return 3;
    unsigned pass=0,expired=0,missing=0;
    for(unsigned mode=0;mode<20;++mode){
      Branch b;
      if(!b.prefix(first,steps,i) || !steps[i].apply(b.t,tick) ||
         !b.launch() || b.watch.deadline()!=edge)return 4;
      Stop expected=Stop::None;
      if(mode==5){
        if(!b.page.fault(b.key,51,544) || !b.page.mark(b.key,txstream::OffWrite) ||
           !b.page.mark(b.key,txstream::OffFlush) || !b.page.mark(b.key,txstream::Returned))return 5;
        expected=Stop::Fault;
      }else if(mode==6)expected=Stop::Incomplete;
      else if(!b.returned())return 6;
      // A nonconforming producer has advanced independently. A frame
      // substitution must be refused even before the old deadline.
      if(mode==7 || mode==8){
        if(!b.page.begin({17,b.key.serial+1,tick+1}))return 7;
        expected=Stop::Missing;
      }
      auto x=b.t.x;
      auto receipt=b.sent;
      if(mode==0)x.now=edge-1;
      if(mode==1)x.now=edge;
      if(mode==2)x.now=edge+1;
      if(mode==3)x.now+=10000;
      if(mode==4)x.now+=20000;
      if(mode==8 || mode==9)x.now=i+1<steps.size()?steps[i+1].check:edge;
      if(mode==10){--receipt.frame;expected=Stop::GuardRejected;}
      if(mode==11)expected=Stop::GuardRejected;
      if(mode==12){b.t.guard.revoke();expected=Stop::GuardRejected;}
      if(mode>=17)expected=Stop::Missing;
      if(mode==13)expected=Stop::Clock;
      if(mode==14)expected=Stop::Expired;
      if(x.now>=edge)expected=Stop::Expired;
      bool ok=false;
      if(mode==15){
        // Nothing calls complete: an independently scheduled poll is needed.
        if(!b.watch.check(edge-1))return 11;
        ok=b.watch.check(edge);
        expected=Stop::Expired;
      }else if(mode==16){
        // Reentering the launch path cannot replace an unobserved submission.
        Submission extra{};
        txstream::Key another{};
        ok=b.watch.launch(x,extra,another);
        expected=Stop::Order;
      }else ok=b.watch.complete(x,receipt,mode!=11,[&]{
        // Simulate a writer bypassing the owner during clock/link refresh.
        // One publication, slot reuse, or a new frame already in fault.
        if(mode>=17){
          Branch& writer=b;
          ++writer.key.serial;
          ++writer.key.frame;
          if(!writer.page.begin(writer.key))std::abort();
          if(mode==18){
            if(!writer.page.mark(writer.key,txstream::GoalLock) ||
               !writer.page.mark(writer.key,txstream::GoalWrite) ||
               !writer.returned())std::abort();
            ++writer.key.serial;
            ++writer.key.frame;
            if(!writer.page.begin(writer.key))std::abort();
          }
          if(mode==19 && !writer.page.fault(writer.key,51,544))std::abort();
        }
        auto y=x;
        if(mode==13)--y.now;
        if(mode==14)y.now=edge;
        return y;
      });
      if(ok!=(expected==Stop::None) || b.watch.stop()!=expected ||
         b.watch.deadline()!=(ok?next:edge))return 8;
      if(b.watch.stop()==Stop::Missing)missing|=1u<<mode;
      if(ok){
        pass|=1u<<mode;
        if(!b.watch.check(next-1) || b.watch.check(next) ||
           b.watch.stop()!=Stop::Expired)return 9;
      }else if(expected==Stop::Expired)expired|=1u<<mode;
      if(!b.t.guard.retired() || b.watch.complete(x,b.sent,true,[&]{return x;}) ||
         b.watch.stop()!=(ok?Stop::Expired:expected))return 10;
    }
    std::cout<<tick<<" "<<check<<" "<<edge<<" "<<next<<" "<<pass<<" "<<expired<<" "<<missing<<"\n";
  }
  return 0;
}
