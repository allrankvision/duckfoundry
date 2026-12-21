// Ordered two-thread replay and forced overlap tests. Only the test
// scheduler waits; no I/O or hardware access in the candidate.
#include "m2_thread_trial.h"

static void overlap(unsigned stage,bool cancel) {
  Trial t(100);
  auto& g=t.g;
  auto fresh=[] {return at(101);};
  const auto p=t.packet(1,2999,100);
  Pulse out{9,9,9,true};
  Submission sent{};
  uint64_t due=1;
  if(stage>=1) assert(g.receive(fresh,p.data(),64));
  if(stage>=2) assert(g.take(fresh,3000,101,out));
  if(stage>=3) assert(g.launch(fresh,sent));
  std::atomic<unsigned> gate{0};
  std::thread owner([&] {
    auto held=[&] {gate=1; waitFor(gate,2);return at(101);};
    if(stage==0) assert(!g.receive(held,p.data(),64));
    if(stage==1) assert(!g.take(held,3000,101,out) && !out.number && !out.frame && !out.sourceUs && !out.lower);
    if(stage==2) assert(!g.launch(held,sent) && !sent.command && !sent.confirmBefore);
    if(stage==3) assert(!g.complete(held,sent,true,due) && !due);
  });
  waitFor(gate,1);
  // Owner cannot progress until the competing call has returned.
  if(cancel) g.revoke();
  else if(!stage) assert(!g.take(fresh,3000,101,out) && !out.number);
  else assert(!g.receive(fresh,p.data(),64));
  assert(g.stopped() && g.collision()!=cancel);
  gate=2;
  owner.join();
  assert(!g.approve(at(102),t.ticket) && !g.receive(fresh,p.data(),64));
  assert(!g.take(fresh,3001,102,out) && !out.number);
  assert(!g.launch(fresh,sent) && !sent.command);
  assert(!g.complete(fresh,sent,true,due) && !due);
  assert(g.joinedReason()==Reason::Revoked);
}

template<class Gate> static int replay() {
  uint64_t first;
  std::array<Row,64> rows{};
  if(parse(first,rows))return 1;
  Trial<Gate> t(first);
  auto& g=t.g;
  std::atomic<unsigned> turn{0};
  unsigned stopped=0,blocked=0,checks=0;
  const char* phase="end";
  auto observe=[&](unsigned tick,const char* name) {
    if(!stopped && g.stopped()){stopped=tick;phase=name;}
    assert(g.stopped()==bool(stopped));
  };
  std::thread producer([&]{
    for(unsigned i=0;i<rows.size();i++) {
      waitFor(turn,2*i);
      for(auto m:rows[i].batch) {
        auto p=t.packet(m.cmd,m.frame,m.source);
        if(stopped) ++blocked;
        bool accepted=g.receive([&]{return at(m.rx);},p.data(),64);
        observe(3000+i,"receive");
        assert(accepted==!stopped);
      }
      turn=2*i+1;
    }
  });
  for(unsigned i=0;i<rows.size();i++) {
    waitFor(turn,2*i+1);
    auto& r=rows[i];
    unsigned tick=3000+i;
    Pulse out{};
    bool active=g.take([&]{return at(r.sample);},tick,r.sample,out);
    observe(tick,"sample");
    Message expected=stopped || r.batch.empty()?Message{}:r.batch.back();
    assert(out.number==expected.cmd && out.frame==expected.frame && out.sourceUs==expected.source);
    if(active || stopped) {
      Submission send{};
      uint64_t expiry=0;
      auto fresh=[&]{return at(r.check);};
      bool ok=g.launch(fresh,send) && g.complete(fresh,send,true,expiry);
      observe(tick,"finish");
      assert(ok==!stopped && ok==(expiry>r.check));
      if(ok) std::cout<<tick<<" "<<r.check<<" "<<expiry<<"\n";
      if(stopped && tick>stopped)++checks;
    }
    turn=2*i+2;
  }
  producer.join();
  if constexpr(std::is_same_v<Gate,ThreadGuard>) assert(!g.collision());
  std::cout<<phase<<" "<<(stopped?stopped:3063)<<" "<<unsigned(g.joinedReason())<<" "<<blocked<<" "<<checks<<"\n";
  return 0;
}

// Test scheduler only. No gate inside the raced operations. Both orders
// use the same clock value and are valid without a collision.
template<class Gate> static void race() {
  constexpr unsigned N=10000;
  std::atomic<unsigned> ready{0},go{0},done{0};
  Trial<Gate>* live=nullptr;
  bool received=false;
  auto fresh=[] {return at(101);};
  std::thread producer([&]{
    for(unsigned i=1;i<=N;i++){
      ready=i;
      waitFor(go,i);
      auto& t=*live;
      auto p=t.packet(1,2999,100);
      received=t.g.receive(fresh,p.data(),64);
      done=i;
    }
  });
  unsigned first=0,late=0,conflict=0;
  for(unsigned i=1;i<=N;i++) {
    Trial<Gate> t(100);
    auto& g=t.g;
    Pulse out{};
    waitFor(ready,i);
    live=&t;
    go=i;
    if(i%3==0) std::this_thread::yield();
    bool active=g.take(fresh,3000,101,out);
    waitFor(done,i);
    if(g.stopped()){
      if constexpr(std::is_same_v<Gate,ThreadGuard>) assert(g.collision() && !received && !active && !out.number);
      else assert(false);
      ++conflict;
      continue;
    }
    assert(received);
    if(active) ++first;
    else {
      assert(!out.number && g.take([]{return at(102);},3001,102,out));
      ++late;
    }
    assert(out.number==1 && out.frame==2999 && out.sourceUs==100 && !out.lower);
    Submission send{};
    auto later=[] {return at(103);};
    uint64_t deadline=0;
    assert(g.launch(later,send) && g.complete(later,send,true,deadline));
    assert(deadline==(active?20102u:20103u));
    g.revoke();
    assert(g.stopped() && !g.receive(later,nullptr,0) && !g.launch(later,send));
  }
  producer.join();
  assert(first+late+conflict==N);
  std::cout<<first<<" "<<late<<" "<<conflict<<"\n";
}

static void inboxBoundary(unsigned stage, bool cancel) {
  Trial<GuardInbox> t(100);
  auto& g=t.g;
  auto fresh=[] {return at(101);};
  auto p=t.packet(1,2999,100);
  Pulse out{9,9,9,true};
  Submission sent{};
  uint64_t due=1;
  if(stage>=1) assert(g.receive(fresh,p.data(),64));
  if(stage>=2) assert(g.take(fresh,3000,101,out));
  if(stage>=3) assert(g.launch(fresh,sent));
  std::atomic<unsigned> gate{0};
  std::thread owner([&] {
    auto held=[&] {gate=1;waitFor(gate,2);return at(101);};
    if(stage==0)assert(!g.receive(held,p.data(),64));
    if(stage==1)assert(!g.take(held,3000,101,out) && !out.number);
    if(stage==2)assert(!g.launch(held,sent) && !sent.command);
    if(stage==3)assert(!g.complete(held,sent,true,due) && !due);
  });
  waitFor(gate,1);
  if(cancel)g.revoke();
  else {
    assert(stage>=2);
    auto next=t.packet(2,3000,101);
    assert(g.receive(fresh,next.data(),64));
  }
  gate=2;
  owner.join();
  assert(g.stopped() && !g.receive(fresh,p.data(),64) && !g.approve(at(102),t.ticket));
  assert(!g.take(fresh,3001,102,out) && !out.number && !g.launch(fresh,sent));
}

static void invalid() {
  for(unsigned i=0;i<4;i++){
    Trial<GuardInbox> t(100);
    auto& g=t.g;
    auto p=t.packet(1,2999,100);
    if(i==0)p[0]=0;
    if(i==1)p[4]=2;
    auto fresh=[] {return at(101);};
    assert(g.receive(fresh,p.data(),64));
    if(i==2)assert(!g.receive(fresh,p.data(),64));
    Pulse out{};
    assert(!g.take([&]{return at(i==3?100:101);},3000,101,out));
    const Reason reasons[]={Reason::Packet,Reason::Session,Reason::Overwrite,Reason::LocalClock};
    assert(g.stopped() && !out.number && g.joinedReason()==reasons[i]);
  }
}

int main(int argc,char** argv) {
  if(argc==2 && !strcmp(argv[1],"--inbox-test")) {
    for(unsigned i=0;i<4;i++)inboxBoundary(i,true);
    for(unsigned i=2;i<4;i++)inboxBoundary(i,false);
    invalid();
    std::cout<<"10 inbox boundaries passed\n";
    return 0;
  }
  if(argc==2 && !strcmp(argv[1],"--race")) {race<ThreadGuard>();return 0;}
  if(argc==2 && !strcmp(argv[1],"--inbox-race")) {race<GuardInbox>();return 0;}
  if(argc==2 && !strcmp(argv[1],"--inbox"))return replay<GuardInbox>();
  if(argc==2 && !strcmp(argv[1],"--overlap")) {
    for(unsigned i=0;i<4;i++)for(bool stop:{true,false})overlap(i,stop);
    std::cout<<"8 forced interleavings passed\n";
    return 0;
  }
  return argc==2 && !strcmp(argv[1],"--deadlines")?replay<ThreadGuard>():1;
}
