// Offline only. Hold the next packet outside the inbox; no new packets after it.
#include "m2_thread_trial.h"
#include "m2_timed_inbox.h"

static void run(uint64_t first,const std::array<Row,64>& rows,unsigned cut,
                unsigned delay,unsigned phase,bool revoke) {
  Trial<TimedInbox> trial(first,first,true);
  auto& g=trial.g;
  m2alarm::Evidence evidence;
  uint64_t wake=first+phase,stop=0;
  auto observe=[&](uint64_t now){
    if(!stop && g.stopped())stop=now;
    assert(!stop || g.stopped());
  };
  auto advance=[&](uint64_t now){
    while(wake<=now && !stop){
      g.witnessAlarm(evidence,[&]{return (wake-first)*160;});
      observe(wake);
      wake+=100;
    }
  };
  const auto& msg=rows[cut].batch.at(0);
  const auto slot=cut+delay;
  const auto rx=delay?rows[slot-1].check+1:msg.rx;
  assert(rx<=rows[slot].sample);
  bool received=false,adopted=false;
  unsigned extra=0;
  uint64_t last=0;
  for(unsigned i=0;i<rows.size();++i){
    const auto& r=rows[i];
    if(i<cut){
      for(auto& m:r.batch){
        advance(m.rx);
        auto p=trial.packet(m.cmd,m.frame,m.source);
        assert(g.receive(at(m.rx),p.data(),64));
      }
    }
    if(i==cut && revoke){
      advance(msg.rx);
      g.revoke();
      observe(msg.rx);
    }
    if(i==slot){
      advance(rx);
      auto p=trial.packet(msg.cmd,msg.frame,msg.source);
      received=g.receive(at(rx),p.data(),64);
      observe(rx);
    }
    advance(r.sample);
    Pulse p{};
    bool active=g.take(at(r.sample),3000+i,r.sample,p);
    observe(r.sample);
    if(stop)assert(!active && !p.number);
    if(p.number==msg.cmd)adopted=true;
    advance(r.check);
    auto fresh=[&]{return at(r.check);};
    Submission s{};
    if(stop){
      assert(!g.launch(fresh,s) && !g.approve(fresh(),trial.ticket));
      if(i>=slot)break;
    }else if(active){
      uint64_t due=0;
      assert(g.launch(fresh,s) && g.complete(fresh,s,true,due));
      if(i>=cut){
        assert(s.command==msg.cmd-1+unsigned(adopted));
        ++extra;
        last=r.check;
      }
    }
  }
  assert(stop && g.stopped() && (revoke?g.facts()==TimedInbox::Revoked:
                                    g.facts()==TimedInbox::Expired));
  std::cout<<cut<<" "<<delay<<" "<<phase<<" "<<revoke<<" "<<received<<" "
           <<adopted<<" "<<extra<<" "<<last<<" "<<g.deadline()<<" "<<stop<<"\n";
}

int main(){
  uint64_t edge,first;
  std::array<Row,64> rows{};
  if(!(std::cin>>edge) || parse(first,rows) || edge<=first ||
     rows.back().check-first>2000000)return 1;
  bool active=false;
  for(unsigned i=0;i+8<rows.size() && rows[i].check<edge;++i){
    if(rows[i].batch.empty())continue;
    assert(rows[i].batch.size()==1);
    if(active)
      for(unsigned delay=0;delay<=8;++delay)
        for(unsigned phase=0;phase<100;++phase)
          for(bool revoke:{false,true})run(first,rows,i,delay,phase,revoke);
    active=true;
  }
}
