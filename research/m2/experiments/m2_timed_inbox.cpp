// Test scheduler only. Fake microsecond clock and completion. No device I/O.
#include <chrono>
#ifdef __APPLE__
#include <mach/mach_time.h>
#endif
#include "m2_thread_trial.h"
#include "m2_timed_inbox.h"
using Test=Trial<TimedInbox>;

// The observer runs on a different thread. Only the harness waits.
// Time advances by explicit events, not the scheduler of the host OS.
struct Observer {
  TimedInbox& g;
  std::atomic<unsigned> request{0};
  uint64_t now=0;
  bool result=false;
  std::thread worker;
  explicit Observer(TimedInbox& box):g(box),worker([this] {
    for(;;) {
      unsigned n=request.load();
      if(n==2) return;
      if(n==1) {result=g.check(now); request=0;}
      else std::this_thread::yield();
    }
  }){}
  bool check(uint64_t t) {
    now=t; request=1; waitFor(request,0); return result;
  }
  ~Observer(){request=2; worker.join();}
};

static int replay(bool wake,bool launchTimes=false,bool witnessed=false) {
  uint64_t first;
  std::array<Row,64> rows{};
  if(parse(first,rows))return 1;
  Test t(first,first,witnessed);
  m2alarm::Evidence timer;
  uint64_t notice=0;
  auto& g=t.g;
  Observer observer(g);
  uint64_t when=0;
  const char* phase="end";
  unsigned stopped=0;
  for(unsigned i=0;i<64;i++) {
    const auto& r=rows[i];
    auto tick=3000+i;
    auto mark=[&](const char* name,uint64_t stamp) {
      if(g.stopped() && !stopped){stopped=tick;phase=name;when=stamp;}
      assert(g.stopped()==bool(stopped));
    };
    auto advance=[&](uint64_t now) {
      if(!stopped && notice && notice<=now) {
        g.witnessAlarm(timer,[&]{return (notice-first)*160;});
        assert(!g.awaiting() && !g.stopped());
        notice=0;
      }
      const auto due=g.deadline();
      if(!stopped && wake && due && now>=due) {
        assert(observer.check(due-1));
        assert(!observer.check(due));
        mark("alarm",due);
      }
    };
    for(const auto& m:r.batch) {
      auto p=t.packet(m.cmd,m.frame,m.source);
      advance(m.rx);
      bool ok=g.receive(at(m.rx),p.data(),64);
      mark("receive",m.rx);
      assert(ok==!stopped);
      if(stopped)break;
    }
    advance(r.sample);
    Pulse output{};
    bool active=g.take(at(r.sample),tick,r.sample,output);
    mark("sample",r.sample);
    Message expected=stopped || r.batch.empty()?Message{}:r.batch.back();
    assert(output.number==expected.cmd && output.frame==expected.frame &&
           output.sourceUs==expected.source);
    if(active || stopped) {
      advance(r.check);
      Submission sent{};
      uint64_t expires=0;
      auto fresh=[&]{return at(r.check);};
      bool ok=g.launch(fresh,sent) && g.complete(fresh,sent,true,expires);
      mark("finish",r.check);
      assert(ok==!stopped);
      if(ok) {
        assert(g.deadline()==expires);
        if(g.awaiting()) {
          // Nominal last phase of a 100 us periodic observation. Advance
          // only when replay time reaches it, allowing earlier arrivals.
          assert(witnessed && !notice && r.check+100<expires);
          notice=r.check+100;
        }
        if(launchTimes) std::cout<<sent.confirmBefore<<" ";
        std::cout<<tick<<" "<<r.check<<" "<<expires<<"\n";
      }
    }
    if(stopped) {
      const auto packet=t.packet(1,2999,first);
      const auto facts=g.facts();
      assert(!g.receive(at(r.check),packet.data(),64));
      assert(!g.approve(at(r.check),t.ticket));
      std::cout<<phase<<" "<<tick<<" "<<when<<" "<<g.deadline()<<" "<<facts<<"\n";
      return 0;
    }
  }
  std::cout<<"end 3063 0 "<<g.deadline()<<" "<<g.facts()<<"\n";
  return 0;
}

static void test() {
  // Freeze the control lane before confirmation, after confirmation,
  // and with an already full inbox. Include low-word wrap.
  for(uint64_t base:{100ULL,(1ULL<<32)-5000}) {
    for(unsigned phase=0;phase<3;phase++)for(unsigned late:{0u,1u,3000u}){
      Test t(base,base);
      auto& g=t.g;
      Observer watch(g);
      const auto p=t.packet(1,2999,base);
      assert(g.receive(at(base+1),p.data(),64));
      Pulse out{};
      auto current=at(base+10000);
      assert(g.take(current,3000,current.now,out));
      Submission sent{};
      uint64_t deadline=0;
      auto fresh=[&]{return current;};
      assert(g.launch(fresh,sent));
      assert(g.deadline()==base+20001);
      if(phase) {
        assert(g.complete(fresh,sent,true,deadline));
        assert(deadline==base+30001 && watch.check(sent.confirmBefore));
      }
      if(phase==2){
        auto next=t.packet(2,3000,current.now);
        assert(g.receive(current,next.data(),64));
      }
      const auto due=g.deadline();
      assert(watch.check(due-1) && !watch.check(due+late));
      assert(g.stopped() && g.facts()==TimedInbox::Expired);
      current.now=due+late;
      assert(!g.receive(current,p.data(),64));
      assert(bool(g.facts()&TimedInbox::FullArrival)==(phase==2));
      assert(!g.complete(fresh,sent,true,deadline) && !deadline);
      assert(!g.take(current,3001,current.now,out) && !out.number);
      assert(!g.launch(fresh,sent) && !sent.command);
      g.revoke();
      assert((g.facts()&TimedInbox::Revoked) && (g.facts()&TimedInbox::Expired));
    }
  }
  // Competing expiry or explicit withdrawal while completion is suspended.
  for(unsigned pause:{1u,2u,3u})for(bool cancel:{false,true}) {
    Test t(0,0);
    auto& g=t.g;
    auto p=t.packet(1,2999,0);
    assert(g.receive(at(1),p.data(),64));
    Pulse out{};
    assert(g.take(at(10000),3000,10000,out));
    Submission s{};
    assert(g.launch([]{return at(10000);},s));
    std::atomic<unsigned> gate{0};
    std::thread owner([&]{
      uint64_t deadline=1;
      unsigned calls=0;
      auto held=[&]{
        if(++calls==pause){gate=1;waitFor(gate,2);}
        return at(10000);
      };
      assert(!g.complete(held,s,true,deadline) && !deadline);
    });
    waitFor(gate,1);
    if(cancel)g.revoke();else assert(!g.check(20001));
    assert(g.stopped());
    gate=2;
    owner.join();
    assert(g.deadline()==20001);
  }
  for(uint64_t now:{9ULL,10ULL+(1ULL<<31),10ULL+(1ULL<<32)}) {
    Test t(10,10);
    assert(!t.g.check(now) && t.g.facts()==TimedInbox::Clock);
  }
  // No independent wake while refreshing: the old limit is still binding.
  for(unsigned late:{2u,3u}){
    Test t(0,0);
    auto p=t.packet(1,2999,0);
    assert(t.g.receive(at(1),p.data(),64));
    Pulse out{};
    assert(t.g.take(at(10000),3000,10000,out));
    Submission s{};
    assert(t.g.launch([]{return at(10000);},s));
    unsigned calls=0;
    uint64_t due=1;
    auto context=[&]{return at(++calls>=late?20001:10000);};
    assert(!t.g.complete(context,s,true,due) && !due && t.g.stopped());
    assert(t.g.facts()&TimedInbox::Expired);
  }
  std::cout<<"18 paused controls, 6 withdrawals, 5 clock checks passed\n";
}

// Empirical scheduler delay only. A single absolute sleep on the host
// is deliberately not treated as an on-time independent timer.
static void wall(bool paired) {
  using namespace std::chrono;
  for(unsigned i=0;i<(paired?60u:30u);i++){
    const bool lead=paired && (i%4==1 || i%4==2);
    Test t(0,0);
    auto& g=t.g;
    auto origin=steady_clock::now();
    auto us=[&]{return uint64_t(duration_cast<microseconds>(steady_clock::now()-origin).count());};
    auto fresh=[&]{return at(us());};
    auto p=t.packet(1,2999,0);
    assert(g.receive(fresh(),p.data(),64));
    Pulse out{};
    const auto sample=us()+1;
    while(us()<sample)std::this_thread::yield();
    assert(g.take(fresh(),3000,sample,out));
    Submission s{};
    uint64_t edge=0;
    assert(g.launch(fresh,s) && g.complete(fresh,s,true,edge));
    assert(edge==sample+20001);
    uint64_t fired=0,latched=0;
    std::thread watcher([&] {
      const auto target=origin+microseconds(edge);
      if(lead) {
#ifdef __APPLE__
        mach_timebase_info_data_t scale{};
        assert(mach_timebase_info(&scale)==KERN_SUCCESS);
        const auto start=mach_absolute_time();
        const auto clock=us();
        if(clock+1000<edge) {
          const auto ticks=(edge-clock-1000)*1000*scale.denom/scale.numer;
          assert(mach_wait_until(start+ticks)==KERN_SUCCESS);
        }
        // Short active tail only in this local timing comparison.
        do {fired=us();}while(fired<edge);
#else
        std::abort();
#endif
      } else {
        do {std::this_thread::sleep_until(target); fired=us();}while(fired<edge);
      }
      assert(!g.check(fired));
      latched=us();
    });
    std::this_thread::sleep_until(origin+microseconds(edge+5000));
    watcher.join();
    assert(g.stopped() && g.facts()==TimedInbox::Expired);
    assert(!g.launch(fresh,s) && !s.command);
    if(paired)std::cout<<(lead?"lead ":"sleep ");
    std::cout<<i<<" "<<edge<<" "<<fired<<" "<<latched<<" "<<us()<<"\n";
  }
}

// Hold the owner inside mint while another task changes the local state.
// The thread join orders all writes before the second snapshot.
template<class Gate,class... Args>
static void offers(uint64_t t,unsigned gap,Args... args) {
  for(unsigned mode=0;mode<12;++mode) {
    Gate g(args...);
    Context current=at(t);
    unsigned reads=0;
    auto fresh=[&]{++reads;return current;};
    auto mint=[&](Id& id){
      std::thread other([&]{
        switch(mode) {
          case 0: break;
          case 1: current.now+=gap; break;
          case 2: ++current.link.session; break;
          case 3: ++current.link.reconnects; break;
          case 4: current.link.ready=false; break;
          case 5: current.healthy=false; break;
          case 6: current.confirmedOff=false; break;
          case 7: --current.now; break;
          case 8: current.now+=localUs+1; break;
          case 9: g.revoke(); break;
          case 10: current.link.ready=false; g.revoke(); current.link.ready=true; break;
          case 11: current.link.ready=false; current.link.ready=true; break;
        }
      });
      other.join();
      id.bytes[0]=1;
      return true;
    };
    Id value{};
    value.bytes[0]=9;
    const bool ok=g.offer(fresh,true,2999,t,mint,value);
    Ticket permit{value,at(t).link,{}};
    permit.request.bytes[0]=2;
    const bool stopped=g.stopped();
    const bool approved=g.approve(at(t+gap),permit);
    std::cout<<mode<<" "<<reads<<" "<<ok<<" "<<value.valid()<<" "<<stopped<<" "<<approved<<"\n";
  }
}


// Hold the owner on the final clock read, after its provisional publication.
// Observe on a separate thread. The clock moves only at explicit handshakes.
static void renewal() {
  for (uint64_t base : {0ULL,(1ULL<<32)-15000,(2ULL<<32)+17}) {
    for(unsigned turn : {0u,1u})for(unsigned pause : {1u,2u,3u})
    for(int late : {-1,0,1,9000}) {
      Test t(base,base);
      auto& g=t.g;
      auto p=t.packet(1,2999,base);
      assert(g.receive(at(base+1),p.data(),64));
      Submission s{};
      for(unsigned j=0;j<=turn;++j) {
        auto x=at(base+10000*(j+1));
        Pulse value{};
        assert(g.take(x,3000+j,x.now,value));
        auto fresh=[&]{return x;};
        assert(g.launch(fresh,s));
        if(j<turn) {
          uint64_t edge=0;
          assert(g.complete(fresh,s,true,edge));
        }
      }
      const auto prior=s.confirmBefore;
      assert(prior==base+20001+turn*10000);
      std::atomic<unsigned> gate{0};
      uint64_t edge=1;
      bool ok=false;
      std::thread owner([&]{
        unsigned calls=0;
        auto held=[&]{
          if(++calls==pause){gate=1;waitFor(gate,2);}
          return at(calls>=pause?prior+late:prior-10001);
        };
        ok=g.complete(held,s,true,edge);
      });
      waitFor(gate,1);
      auto visible=g.deadline();
      bool allowed=g.check(prior+late);
      bool stopped=g.stopped();
      gate=2;
      owner.join();
      std::cout<<base<<" "<<turn<<" "<<pause<<" "<<late<<" "<<visible-base<<" "
               <<allowed<<" "<<stopped<<" "<<ok<<" "<<(edge?edge-base:0)<<" "
               <<g.stopped()<<" "<<g.facts()<<"\n";
    }
  }
}

static void interruptRenewal() {
  using W=m2alarm::Word;
  // A callback that started before the request is not its witness.
  for(unsigned scenario=0;scenario<4;++scenario) {
    W w;
    m2alarm::Evidence evidence;
    assert(w.stage(0,1000) && w.stage(1000,2000));
    evidence.witness<160>(w,[&]{
      assert(w.finish<160>(1000,2000,159980,[]{return 159981ULL;},true));
      return 159982ULL;
    });
    assert(w.awaiting() && w.deadline()==1000);
    evidence.witness<160>(w,[&]{
      if(scenario==3)w.stop();
      return 159999ULL+scenario;
    });
    assert((w.load()&W::Stop)==(scenario?W::Stop:0u));
    assert(w.deadline()==(scenario?1000u:2000u));
  }
  auto clock=[] {return 239999ULL;};
  for(unsigned scenario=0;scenario<10;++scenario) {
    W w;
    assert(w.stage(0,2000) && w.stage(2000,1500));
    assert(w.deadline()==1500 && w.stage(1500,3000));
    assert(w.deadline()==1500 && !w.publish(3000,4000));
    if(scenario==0) {
      assert(w.finish<160>(1500,3000,239999,clock));
      assert(w.deadline()==3000 && w.observe<160>(240000).result==W::Before);
      continue;
    }
    if(scenario==1)assert(!w.finish<160>(1500,3000,240000,clock));
    if(scenario==2)assert(!w.finish<160>(1501,3000,239999,clock));
    if(scenario==3)assert(!w.stage(3000,4000));
    if(scenario==4)assert(!w.room<160>(0,1130));
    if(scenario==5){
      auto r=w.observe<160>(240000,[&]{assert(w.finish<160>(1500,3000,239999,clock));});
      assert(r.result==W::Raced && r.edge==1500);
    }
    if(scenario==7)assert(!w.finish<160>(1500,3000,239999,[]{return 240000ULL;}));
    if(scenario==8)assert(!w.finish<160>(1500,3000,239999,[]{return 239998ULL;}));
    if(scenario==9) {
      auto interrupted=[&]{
        assert(w.deadline()==1500 && !w.room<160>(0,1000));
        return 239999ULL;
      };
      assert(!w.finish<160>(1500,3000,239999,interrupted));
    }
    if(scenario==6) {
      w.stop();
      assert(!w.finish<160>(1500,3000,239999,clock));
    }
    assert((w.load()&W::Stop) && !w.publish(3000,4000));
  }

  for (uint64_t base : {0ULL,(1ULL<<32)-15000,(2ULL<<32)+17}) {
    for(unsigned turn : {0u,1u})for(unsigned pause : {1u,2u,3u})
    for(int cycles : {-160,-1,0,1,160,1440000}) {
      Test t(base,base);
      auto& g=t.g;
      auto p=t.packet(1,2999,base);
      assert(g.receive(at(base+1),p.data(),64));
      Submission s{};
      for(unsigned j=0;j<=turn;++j) {
        auto x=at(base+10000*(j+1));
        Pulse value{};
        assert(g.take(x,3000+j,x.now,value));
        auto fresh=[&]{return x;};
        assert(g.launch(fresh,s));
        if(j<turn) {
          uint64_t edge=0;
          assert(g.complete(fresh,s,true,edge));
        }
      }
      const auto prior=s.confirmBefore;
      assert(prior==base+20001+turn*10000);
      std::atomic<unsigned> gate{0};
      uint64_t edge=1;
      bool ok=false;
      std::thread owner([&]{
        unsigned calls=0;
        auto held=[&]{
          if(++calls==pause){gate=1;waitFor(gate,2);}
          return at(calls>=pause?prior-1:prior-10001);
        };
        ok=g.complete(held,s,true,edge);
      });
      waitFor(gate,1);
      auto visible=g.deadline();
      m2alarm::Evidence evidence;
      const uint64_t elapsed=(prior-base)*160+cycles;
      g.sampleAlarm(evidence,elapsed);
      const bool stopped=g.stopped();
      gate=2;
      owner.join();
      m2alarm::Word::Reading view{};
      uint64_t stamp=0;
      bool recorded=evidence.read(view,stamp);
      if(recorded){
        assert(stamp==elapsed);
        // A later callback must not replace the first observation.
        g.sampleAlarm(evidence,elapsed+1600000);
        assert(evidence.read(view,stamp) && stamp==elapsed);
      }
      std::cout<<base<<" "<<turn<<" "<<pause<<" "<<cycles<<" "<<visible-base<<" "
               <<stopped<<" "<<ok<<" "<<(edge?edge-base:0)<<" "
               <<recorded<<" "<<view.edge<<" "<<view.result<<" "<<g.stopped()<<"\n";
    }
  }
}

// Pause the owner at each clock read. Receive publishes bytes only.
// A legal packet must remain pending until take(), never affect this output.
static void arrival() {
  for(uint64_t base:{0ULL,4294967296ULL-12000})
  for(bool confirming:{false,true})
  for(unsigned pause:{1u,2u,3u})
  for(unsigned kind=0;kind<6;++kind) {
    Test t(base,base);
    auto& g=t.g;
    auto first=t.packet(1,2999,uint32_t(base));
    assert(g.receive(at(base+1),first.data(),64));
    Pulse pulse{};
    const auto now=base+10000;
    assert(g.take(at(now),3000,now,pulse) && pulse.number==1);
    Submission s{};
    if(confirming)assert(g.launch([&]{return at(now);},s));
    auto next=t.packet(2,3000,uint32_t(now));
    if(kind==1)next[4]^=1;     // Different incarnation.
    if(kind==2)next[44]=1;    // Repeated command number.
    if(kind==3)next[52]^=1;   // Unknown source time.
    if(kind==4)next[36]^=1;   // Different connection.
    if(kind==5)next[0]=0;     // Invalid format.
    std::atomic<unsigned> gate{0};
    bool ok=false;
    unsigned reads=0;
    uint64_t edge=0;
    std::thread owner([&]{
      auto fresh=[&]{
        if(++reads==pause){gate=1;waitFor(gate,2);}
        return at(now+reads);
      };
      ok=confirming?g.complete(fresh,s,true,edge):g.launch(fresh,s);
    });
    waitFor(gate,1);
    assert(g.receive(at(now+pause),next.data(),64));
    gate=2;
    owner.join();
    const bool stopped=g.stopped();
    const auto visible=g.deadline();
    const auto published=confirming?edge:uint64_t(s.command);
    if(ok && !confirming)
      assert(g.complete([&]{return at(now+10);},s,true,edge) || kind!=0);
    Pulse taken{};
    const bool active=g.take(at(now+10000),3001,now+10000,taken);
    std::cout<<base<<" "<<confirming<<" "<<pause<<" "<<kind<<" "<<reads<<" "
             <<ok<<" "<<stopped<<" "<<published<<" "<<visible<<" "
             <<active<<" "<<taken.number<<"\n";
  }
}

// Extra read after validating a late arrival. It must not open an
// unbounded retry loop or release the previous edge during a renewal.
static void recheck() {
  for(uint64_t base:{0ULL,4294967296ULL-10002})
  for(bool confirming:{false,true})
  for(unsigned event=0;event<9;++event) {
    Test t(base,base);
    auto& g=t.g;
    const uint64_t now=base+10000, prior=base+20001;
    auto first=t.packet(1,2999,uint32_t(base));
    auto next=t.packet(2,3000,uint32_t(now));
    assert(g.receive(at(base+1),first.data(),64));
    Pulse pulse{};
    assert(g.take(at(now),3000,now,pulse) && pulse.number==1);
    Submission sent{};
    if(confirming)assert(g.launch([&]{return at(now);},sent));
    std::atomic<unsigned> gate{0};
    unsigned reads=0;
    bool ok=false;
    uint64_t output=0;
    std::thread owner([&]{
      auto fresh=[&]{
        Context x=at(now+(++reads));
        assert(reads<=(confirming?5u:4u));
        if(reads==5){assert(!event);x.now=prior-1;}
        if(reads==3){gate=1;waitFor(gate,2);}
        if(reads==4){
          gate=3;waitFor(gate,4);
          if(event==0)x.now=prior-1;
          if(event==1 || event==2)x.now=prior;
          if(event==3)x.now=now+2;
          if(event==4)x.healthy=false;
          if(event==5)x.link.reconnects++;
        }
        return x;
      };
      ok=confirming?g.complete(fresh,sent,true,output):g.launch(fresh,sent);
      if(!confirming)output=sent.command;
    });
    waitFor(gate,1);
    assert(g.receive(at(now+(event==8?5:3)),next.data(),64));
    gate=2;
    waitFor(gate,3);
    assert(g.deadline()==prior && g.check(now+3));
    if(event==2)assert(!g.check(prior));
    if(event==6)g.revoke();
    if(event==7)assert(g.receive(at(now+4),next.data(),64));
    gate=4;
    owner.join();
    std::cout<<base<<" "<<confirming<<" "<<event<<" "<<reads<<" "
             <<ok<<" "<<output<<" "<<g.stopped()<<" "<<g.deadline()<<" "<<g.facts()<<"\n";
  }
}

// A clock read can complete before a stall, then return its old value
// after the deadline. No other thread or timer runs during this interval.
static void resume(bool auditOnly=false,bool alarm=false,unsigned witness=0) {
  for(uint64_t base:{0ULL,(1ULL<<32)-15000,(2ULL<<32)+17})
  for(unsigned turn:{0u,1u})
  for(bool pending:{false,true})
  for(unsigned pause=auditOnly?(pending?5u:4u):1u;
      pause<=(pending?4u:3u)+unsigned(auditOnly);++pause)
  for(int late:{-1,0,1,9000,10000,20001}) {
    Test t(base,base,witness!=0);
    m2alarm::Evidence timer;
    auto& g=t.g;
    auto packet=t.packet(1,2999,uint32_t(base));
    assert(g.receive(at(base+1),packet.data(),64));
    Submission s{};
    Pulse pulse{};
    for(unsigned j=0;j<=turn;++j) {
      auto x=at(base+10000*(j+1));
      assert(g.take(x,3000+j,x.now,pulse));
      auto fresh=[&]{return x;};
      assert(g.launch(fresh,s));
      if(j<turn) {
        uint64_t expires=0;
        assert(g.complete(fresh,s,true,expires));
        if(witness)g.witnessAlarm(timer,[&]{return (x.now-base)*160+1;});
      }
    }
    uint64_t prior=s.confirmBefore, now=prior-1;
    unsigned calls=0;
    auto held=[&]{
      const auto sample=at(now);
      ++calls;
      if(pending && calls==3) {
        auto next=t.packet(2,3000+turn,uint32_t(s.sample));
        // Publish only when the control path is still live.
        if(!g.stopped())g.receive(sample,next.data(),64);
      }
      if(calls==pause) {
        now=prior+late;
        if(alarm) {
          m2alarm::Evidence evidence;
          g.sampleAlarm(evidence,(now-base)*160);
        }
      }
      return sample;
    };
    uint64_t expires=0;
    bool ok=g.complete(held,s,true,expires);
    bool stopped=g.stopped();
    if(witness==1)g.witnessAlarm(timer,[&]{return (now-base)*160;});
    const bool live=g.check(now);
    // The next tick cannot start before the previous sample + 10 ms.
    const auto sample=std::max(now,s.sample+10000);
    bool adopted=g.take(at(sample),3001+turn,sample,pulse);
    Submission next{};
    bool launch=adopted && g.launch([&]{return at(sample);},next);
    bool fill=launch && g.firstFillWindow(next,sample,1130);
    std::cout<<base<<" "<<turn<<" "<<pending<<" "<<pause<<" "<<late<<" "
             <<calls<<" "<<ok<<" "<<(expires?expires-base:0)<<" "<<stopped<<" "
             <<live<<" "<<adopted<<" "<<launch<<" "<<fill<<" "<<g.stopped()<<"\n";
  }
}

int main(int argc,char** argv) {
  if(argc!=2)return 1;
  if(!strcmp(argv[1],"--witness")){resume(true,false,1);return 0;}
  if(!strcmp(argv[1],"--silent")){resume(true,false,2);return 0;}
  if(!strcmp(argv[1],"--post")){resume(true);return 0;}
  if(!strcmp(argv[1],"--post-alarm")){resume(true,true);return 0;}
  if(!strcmp(argv[1],"--resume")){resume();return 0;}
  if(!strcmp(argv[1],"--recheck")){recheck();return 0;}
  if(!strcmp(argv[1],"--arrival")){arrival();return 0;}
  if(!strcmp(argv[1],"--irq-renewal")){interruptRenewal();return 0;}
  if(!strcmp(argv[1],"--renewal")){renewal();return 0;}
  if(!strcmp(argv[1],"--offers")) {
    uint64_t t;
    unsigned gap;
    while(std::cin>>t>>gap) {
      offers<ThreadGuard>(t,gap);
      offers<GuardInbox>(t,gap);
      offers<TimedInbox>(t,gap,t);
    }
    return 0;
  }
  if(!strcmp(argv[1],"--wall")) {wall(false);return 0;}
#ifdef __APPLE__
  if(!strcmp(argv[1],"--paired")) {wall(true);return 0;}
#endif
  if(!strcmp(argv[1],"--test")) {test();return 0;}
  if(!strcmp(argv[1],"--witness-replay"))return replay(true,true,true);
  if(!strcmp(argv[1],"--launch"))return replay(true,true);
  if(!strcmp(argv[1],"--alarm"))return replay(true);
  if(!strcmp(argv[1],"--arrivals"))return replay(false);
  return 1;
}
