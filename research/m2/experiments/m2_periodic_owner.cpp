// Offline deterministic event scheduler. No UART, IRQ or physical output.
#include "m2_thread_trial.h"
#include "m2_timed_inbox.h"

static void run(uint64_t first,const std::array<Row,64>& rows,uint64_t edge,
                uint64_t resume,unsigned phase) {
  Trial<TimedInbox> trial(first,first,true);
  auto& g=trial.g;
  m2alarm::Evidence evidence;
  uint64_t wake=first+phase,stopped=0;
  unsigned blocked=0,reason=0;
  bool irq=false;
  auto observe=[&](uint64_t now,bool callback) {
    if(!stopped && g.stopped()) {
      assert(g.deadline()==edge && now>=edge);
      stopped=now;
      irq=callback;
      reason=g.facts();
    }
    assert(g.stopped()==bool(stopped));
  };
  auto advance=[&](uint64_t now) {
    // Equal-time callback precedes the control task. Omitted callbacks
    // are never delivered retroactively after the service gap.
    while(wake<=now) {
      if(wake<edge || wake>=resume) {
        g.witnessAlarm(evidence,[&]{return (wake-first)*160;});
        observe(wake,true);
      }
      wake+=100;
    }
  };
  unsigned tick=2999;
  for(const auto& row:rows) {
    ++tick;
    for(const auto& m:row.batch) {
      advance(m.rx);
      auto p=trial.packet(m.cmd,m.frame,m.source);
      bool ok=g.receive(at(m.rx),p.data(),64);
      observe(m.rx,false);
      assert(ok==!stopped);
      blocked+=!ok;
    }
    advance(row.sample);
    Pulse p{};
    bool active=g.take(at(row.sample),tick,row.sample,p);
    observe(row.sample,false);
    if(stopped)assert(!active && !p.number && !p.frame && !p.sourceUs);
    advance(row.check);
    Submission s{};
    auto fresh=[&]{return at(row.check);};
    if(stopped) {
      assert(!g.launch(fresh,s) && !g.approve(fresh(),trial.ticket));
    } else if(active) {
      uint64_t due=0;
      assert(g.launch(fresh,s) && g.complete(fresh,s,true,due));
    }
  }
  m2alarm::Word::Reading view{};
  uint64_t cycles=0;
  assert(stopped && evidence.read(view,cycles) && view.edge==edge-first);
  assert(view.result==(irq?m2alarm::Word::Due:m2alarm::Word::Stopped));
  assert(cycles%160==0 && cycles/160+first>=stopped);
  std::cout<<resume-edge<<" "<<phase<<" "<<irq<<" "<<stopped-edge<<" "
           <<cycles/160+first-edge<<" "<<reason<<" "<<blocked<<"\n";
}

int main() {
  uint64_t edge,first;
  std::array<Row,64> rows{};
  if(!(std::cin>>edge) || parse(first,rows) || edge<=first ||
     rows.back().check-first>2000000 || edge+6100>=rows.back().check)return 1;
  for(auto gap:{0,4000,5000,6000})
    for(unsigned phase=0;phase<100;++phase)run(first,rows,edge,edge+gap,phase);
}
