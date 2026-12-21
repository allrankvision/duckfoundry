// No device or actuator. Suppress all arrivals after a simulated output.
#include "m2_thread_trial.h"
#include "m2_timed_inbox.h"


static void run(uint64_t first,const std::array<Row,64>& rows,unsigned cut,
                unsigned phase,unsigned mode) {
  Trial<TimedInbox> trial(first,first,true);
  auto& g=trial.g;
  m2alarm::Evidence evidence;
  uint64_t wake=first+phase;
  auto advance=[&](uint64_t now){
    while(wake<=now){
      g.witnessAlarm(evidence,[&]{return (wake-first)*160;});
      wake+=100;
    }
  };
  unsigned tick=2999,extra=0;
  uint64_t source=0,start=0,end=0;
  Submission last{};
  for(const auto& r:rows){
    ++tick;
    if(tick<=cut){
      for(auto& m:r.batch){
        advance(m.rx);
        auto p=trial.packet(m.cmd,m.frame,m.source);
        assert(g.receive(at(m.rx),p.data(),64));
      }
    }
    advance(r.sample);
    if(g.stopped())break;
    Pulse p{};
    const bool active=g.take(at(r.sample),tick,r.sample,p);
    if(p.number)source=p.sourceUs;
    advance(r.check);
    if(g.stopped())break;
    if(!active){
      if(tick==cut){
        // No command has ever arrived. No submission or deadline exists.
        assert(!source && !g.deadline() && !g.stopped());
        advance(r.check+100000);
        assert(!g.deadline() && !g.stopped());
        return;
      }
      continue;
    }
    auto fresh=[&]{return at(r.check);};
    assert(g.launch(fresh,last));
    if(tick==cut){
      start=r.check;
      end=g.deadline();
      if(mode==1)break; // Submission still in flight.
    }
    uint64_t due=0;
    assert(g.complete(fresh,last,true,due));
    if(tick==cut && mode)break;
    if(tick>cut){
      assert(r.check<source+remoteUs);
      ++extra;
    }
  }
  assert(start && source && end>start);
  const auto resume=start+100000;
  if(mode==3){
    // No callback or control during the outage. Inspect without advancing.
    assert(!g.stopped() && !g.facts());
    assert(!g.check(resume));
    wake=resume;
  }
  advance(resume+100);
  m2alarm::Word::Reading view{};
  uint64_t cycles=0;
  assert(g.stopped() && g.facts()==TimedInbox::Expired);
  assert(evidence.read(view,cycles));
  const auto deadline=first+view.edge, observed=first+cycles/160;
  assert(deadline==g.deadline() && deadline<=source+remoteUs);
  if(mode==1 || mode==3)assert(deadline==end);
  if(mode==3)assert(observed==resume && view.result==m2alarm::Word::Stopped);
  else {
    assert(observed>=deadline && observed-deadline<100);
    if(mode)assert(view.result==m2alarm::Word::Due);
  }
  // A late confirmation, pulse or approval cannot reopen this lifetime.
  auto late=[&]{return at(resume+101);};
  auto packet=trial.packet(last.command+1,cut,uint32_t(rows[cut-3000].sample));
  uint64_t due=1;
  assert(!g.complete(late,last,true,due) && !due);
  assert(!g.receive(late(),packet.data(),64) && !g.approve(late(),trial.ticket));
  assert(!g.launch(late,last) && g.stopped());
  std::cout<<cut<<' '<<phase<<' '<<mode<<' '<<start<<' '<<source<<' '
           <<end<<' '<<deadline<<' '<<observed<<' '<<extra<<' '
           <<(view.result==m2alarm::Word::Due)<<'\n';
}

int main(){
  uint64_t oldEdge,first;
  std::array<Row,64> rows{};
  if(!(std::cin>>oldEdge) || parse(first,rows) || first>=oldEdge ||
     rows.back().check-first>2000000)return 1;
  for(unsigned i=0;i<rows.size() && rows[i].check<oldEdge;++i)
    for(unsigned phase=0;phase<100;++phase)
      for(unsigned mode=0;mode<4;++mode)run(first,rows,3000+i,phase,mode);
}
