// Host process only. Synthetic local samples and gain confirmations, never I/O.
#include "m2_restart_guard.h"
#include "m2_local_runtime.h"
#include "m2_exit_policy.h"
#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <type_traits>
#ifdef NDEBUG
#error Assertions required
#endif

using namespace m2restart;
using Packet = std::array<uint8_t,64>;
using m2local::Action;
static_assert(!std::is_copy_constructible<Guard>::value);
static Id id(unsigned i) { Id x{}; x.bytes[0]=uint8_t(i); return x; }
static void word(Packet& b, unsigned j, uint32_t v) {
  for (unsigned i=0;i<4;i++) b[j+i]=uint8_t(v>>(8*i));
}
static Packet command(Ticket k, uint32_t n, uint32_t f, uint32_t sample) {
  Packet p{};
  memcpy(p.data(),"M2R1",4);
  memcpy(p.data()+4,k.incarnation.bytes,16);
  memcpy(p.data()+20,k.request.bytes,16);
  word(p,36,k.link.session); word(p,40,k.link.reconnects);
  word(p,44,n); word(p,48,f); word(p,52,sample);
  word(p,56,1); word(p,60,75000);
  return p;
}
constexpr Link linkA{7,1,true};
constexpr uint64_t base=100000;
struct Test {
  Guard g;
  Context x{base,linkA,true,true};
  Ticket k{id(1),linkA,id(2)};
  Packet p=command(k,1,0,base);
  Pulse out{};
  bool offer(bool drained=true, bool success=true) {
    Id published{};
    bool ok=g.offer(x,drained,0,x.now,[&](Id& v){v=k.incarnation;return success;},published);
    assert(ok ? published==k.incarnation : !published.valid());
    return ok;
  }
  void grant() { assert(offer() && g.approve(x,k)); }
  bool rx(const Packet& msg) { return g.receive(x,msg.data(),unsigned(msg.size())); }
  void take(unsigned i) {
    x.now=base+10000*i;
    assert(g.take(x,i,x.now,out));
  }
  void start() { grant(); assert(rx(p)); take(1); assert(out.number==1); }
  void retired(Reason why) {
    assert(g.retired() && !g.pending() && g.reason()==why);
    x={base+10000,linkA,true,true};
    assert(!rx(p) && !g.approve(x,k) && !offer() && !g.finish(x));
    assert(!g.take(x,1,x.now,out) && !out.number && g.reason()==why);
  }
};

static void mintEdges() {
  constexpr Reason failures[]={
    Reason::Revoked, Reason::NotReady, Reason::Session, Reason::Session,
    Reason::Session, Reason::LocalState, Reason::LocalState, Reason::LocalClock,
    Reason::LocalClock, Reason::Revoked, Reason::NotReady, Reason::LocalClock
  };
  for (unsigned i=0;i<sizeof(failures)/sizeof(*failures);++i) {
    Test t;
    Id published=id(9);
    unsigned calls=0;
    auto mint=[&](Id& candidate) {
      ++calls;
      candidate=t.k.incarnation;
      switch(i) {
        case 0: t.g.revoke(); break;
        case 1:
          assert(!t.g.offer(t.x,true,0,base,[&](Id&){++calls;return true;},published));
          break;
        case 2: ++t.x.link.session; break;
        case 3: ++t.x.link.reconnects; break;
        case 4: t.x.link.ready=false; break;
        case 5: t.x.healthy=false; break;
        case 6: t.x.confirmedOff=false; break;
        case 7: --t.x.now; break;
        case 8: t.x.now+=localUs+1; break;
        case 9: t.g.revoke(); return false;
        case 10: assert(!t.g.approve(t.x,t.k)); break;
        case 11: ++t.x.now; break;
      }
      return true;
    };
    assert(!t.g.offer(t.x,true,0,base+(i==11),mint,published));
    assert(calls==1 && !published.valid());
    t.k.link=t.x.link;
    t.k.link.ready=true;
    t.x={base+10000,t.k.link,true,true};
    assert(!t.g.approve(t.x,t.k) && !t.rx(command(t.k,1,0,base)));
    t.retired(failures[i]);
  }
  Test t;
  Id published{};
  assert(t.g.offer(t.x,true,0,base,[&](Id& v){
    v=t.k.incarnation; t.x.now+=localUs; return true;
  },published));
  assert(published==t.k.incarnation && t.g.approve(t.x,t.k) && t.rx(t.p));
  assert(t.g.take(t.x,1,t.x.now,t.out) && t.g.finish(t.x));
}

static void edges() {
  mintEdges();
  for (int n=0;n<64;n++) {
    Test t; t.grant(); t.p[n]^=0x80;
    assert(!t.rx(t.p)); t.retired(t.g.reason());
  }
  for (unsigned n=0;n<64;n++) {
    Test t; t.grant(); assert(!t.g.receive(t.x,t.p.data(),n)); t.retired(Reason::Packet);
  }
  { Test t; t.grant(); assert(!t.g.receive(t.x,nullptr,64)); t.retired(Reason::Packet); }
  { Test t; assert(!t.offer(false)); t.retired(Reason::NotReady); }
  { Test t; assert(!t.offer(true,false)); t.retired(Reason::NotReady); }
  { Test t; t.k.incarnation={}; assert(!t.offer()); t.retired(Reason::NotReady); }
  { Test t; t.x.confirmedOff=false; assert(!t.offer()); t.retired(Reason::NotReady); }
  { Test t; assert(t.offer()); assert(!t.rx(t.p)); t.retired(Reason::Denied); }
  { Test t; assert(t.offer()); t.k.incarnation=id(3); assert(!t.g.approve(t.x,t.k)); t.retired(Reason::Denied); }
  { Test t; t.grant(); assert(!t.g.approve(t.x,t.k)); t.retired(Reason::Denied); }
  { Test t; t.grant(); assert(t.rx(t.p)); assert(!t.rx(t.p)); t.retired(Reason::Overwrite); }
  { Test t; t.grant(); assert(t.rx(t.p)); t.g.revoke(); t.retired(Reason::Revoked); }
  { Test t; t.grant(); assert(t.rx(t.p)); t.x.link.reconnects++;
    assert(!t.g.take(t.x,1,base,t.out)); t.retired(Reason::Session); }
  { Test t; t.start(); t.g.revoke(); assert(!t.g.finish(t.x)); t.retired(Reason::Revoked); }
  { Test t; t.start(); t.x.link.session++; assert(!t.g.finish(t.x)); t.retired(Reason::Session); }
  { Test t; t.start(); t.x.link.ready=false; assert(!t.g.finish(t.x)); t.retired(Reason::Session); }
  { Test t; t.start(); t.x.healthy=false; assert(!t.g.finish(t.x)); t.retired(Reason::LocalState); }
  { Test t; t.start(); t.x.now--; assert(!t.g.finish(t.x)); t.retired(Reason::LocalClock); }
  { Test t; t.start(); t.x.now+=0x100000000ULL; assert(!t.g.finish(t.x)); t.retired(Reason::Expired); }
  { Test t; t.start(); assert(t.g.finish(t.x)); assert(!t.rx(command(t.k,2,0,base))); t.retired(Reason::Source); }
  { Test t; t.start(); assert(!t.rx(command(t.k,3,1,base+10000))); t.retired(Reason::Order); }
  for (auto age : {20000u,20001u}) {
    Test t; t.start(); t.x.now=base+age;
    assert(t.g.finish(t.x)==(age==20000));
    if (age>20000) t.retired(Reason::LocalClock);
  }
  for (auto age : {74999u,75000u,75001u}) {
    Test t; t.start(); assert(t.g.finish(t.x));
    for(unsigned i=2;i<=6;++i) {t.take(i);assert(!t.out.number && t.g.finish(t.x));}
    t.x.now=base+age;
    assert(t.rx(command(t.k,2,6,base+60000))==(age<75000));
    if(age<75000) {
      t.x.now++;
      assert(!t.g.take(t.x,7,t.x.now,t.out)); // Old expires exactly at replacement.
    }
    t.retired(Reason::Expired);
    Test u; u.start(); assert(u.g.finish(u.x));
    for(unsigned i=2;i<=7;++i) {u.take(i);if(i!=7)assert(u.g.finish(u.x));}
    u.x.now=base+age;
    assert(u.g.finish(u.x)==(age<75000));
    if(age>=75000)u.retired(Reason::Expired);
  }
  // An unpowered owner keeps sampling through the approval delay.
  { Test t; assert(t.offer());
    for(unsigned i=1;i<=2;i++){
      t.x.now=base+i*10000;
      assert(!t.g.take(t.x,i,t.x.now,t.out) && !t.g.retired() && !t.out.number);
    }
    t.x.now++; assert(t.g.approve(t.x,t.k));
    t.x.now=base+30000; assert(!t.g.take(t.x,3,t.x.now,t.out) && !t.g.retired());
    t.x.now++; assert(t.rx(command(t.k,1,3,base+30000)));
    t.take(4); assert(t.out.number==1 && t.g.finish(t.x));
  }
  { Test t; t.start(); assert(t.g.finish(t.x)); t.x.now=base+50000;
    assert(!t.g.take(t.x,2,base+30000,t.out)); t.retired(Reason::LocalClock); }
  for(auto age : {74999u,75000u,76000u}){
    Test t; t.start(); assert(t.g.finish(t.x));
    for(unsigned i=2;i<=6;++i){t.take(i);assert(t.g.finish(t.x));}
    t.x.now=base+65000; assert(t.rx(command(t.k,2,6,base+60000)));
    t.take(7); assert(t.out.number==2);
    t.x.now=base+age; assert(t.g.finish(t.x)==(age<75000));
    if(age>=75000) t.retired(Reason::Expired);
  }
  // The old single-use policy alone cannot tell a reconstructed instance
  // from the first one. Keep the positive counterexample in the same binary.
  for(auto age : {20001u,74999u,75000u}) {
    m2exit::Policy prior;
    uint32_t now=uint32_t(base+age);
    m2exit::Inputs x{now,now,now-5000,m2exit::Stage::Off,false,true,true};
    assert(prior.open(x,{1,42,base})==(age<75000));
    Test t; t.x.now=now; t.k.incarnation=id(4); t.grant();
    assert(!t.rx(t.p)); t.retired(Reason::Session);
  }
}

enum class Trial { Legacy, Healthy, OldBoard, OldHost, OldLink, NoPermit,
                   Reconnect, Stop, Frozen, ReusedIdentity };
static void replay(m2local::Frame f, Trial mode, const char* label, uint64_t origin=base) {
  // The reused-identity control intentionally violates the external freshness
  // contract. Identical state, credentials and clock cannot be distinguished.
  const bool legacy=mode==Trial::Legacy;
  Guard gate;
  Ticket old{id(1),linkA,id(2)}, current=old;
  if(mode==Trial::OldBoard) current.incarnation=id(3);
  if(mode==Trial::OldHost) current.request=id(4);
  if(mode==Trial::OldLink) current.link.reconnects++;
  Context ctx{origin,current.link,true,true};
  Id challenge;
  if(!legacy) {
    assert(gate.offer(ctx,true,0,origin,[&](Id& v){v=current.incarnation;return true;},challenge));
    if(mode!=Trial::NoPermit) assert(gate.approve(ctx,current));
  }
  m2local::Runtime rt;
  unsigned capture=0, refs=0, restored=0, rejected=0, after=0;
  bool on=false;
  for(unsigned i=1;i<=155;i++){
    uint64_t now=origin+i*10000;
    uint32_t us=uint32_t(now);
    ctx.now=now-1000; ctx.confirmedOff=!on;
    Pulse msg{};
    bool newPulse=i%2==1;
    if(newPulse){
      auto raw=command(old,(i+1)/2,i-1,us-10000);
      if(legacy) msg={(i+1)/2,i-1,us-10000,false};
      else if(!gate.receive(ctx,raw.data(),raw.size())) ++rejected;
    }
    ctx.now=now;
    const bool ok=legacy || gate.take(ctx,i,now,msg);
    if(!ok && !gate.retired()) { assert(!on && !msg.number); continue; }
    if(!ok) rt.stop(91);
    f.seq=i; f.sample=us; f.imu=us-5000;
    m2local::Intent in{msg.number,msg.sourceUs,true,false};
    rt.sample(f,us,on,ok,msg.number?&in:nullptr);
    m2local::Transaction tx{}; uint16_t buf[15];
    memset(buf,0xa5,sizeof buf);
    auto a=rt.consume(us+500,on,tx,buf);
    ctx.now+=500;
    if(i==125) {
      if(mode==Trial::Reconnect) ++ctx.link.reconnects;
      if(mode==Trial::Stop) gate.revoke();
      if(mode==Trial::Frozen) ctx.now+=0x100000000ULL;
    }
    if (a==Action::Trip && !legacy) gate.revoke();
    if (!legacy && ok && !gate.finish(ctx)) {
      // Discard any computed targets. Restore only on a confirmed off tick.
      rt.stop(91); a=Action::Trip; tx={};
    }
    if (tx.op!=m2local::Op::None) {
      assert(!on);
      if (gate.retired()) assert(tx.op==m2local::Op::RestoreAndRead);
      if (tx.op==m2local::Op::RestoreAndRead) ++restored;
      rt.reply(us+1200,tx.op,tx.channel,true,true,tx.kp,tx.kd);
    }
    if (a==Action::CaptureHold || a==Action::Reference) {
      assert(!gate.retired());
      if (a==Action::CaptureHold) ++capture; else ++refs;
      if(i>=125)++after;
      on=true;  // idealized off/on confirmation in the fixture
    } else {
      if(a==Action::Trip) on=false;
      if(!ok)for(auto v:buf)assert(v==0xa5a5);
    }
  }
  bool deny=mode==Trial::OldBoard || mode==Trial::OldHost || mode==Trial::OldLink ||
            mode==Trial::NoPermit;
  bool abort=mode==Trial::Stop || mode==Trial::Reconnect || mode==Trial::Frozen;
  if(deny)assert(gate.retired() && rejected==78 && capture==0 && refs==0);
  else if(abort)assert(gate.retired() && capture==1 && refs && !after && restored==14 && rt.clean());
  else assert(!gate.retired() && capture==1 && refs && after==31 && !rt.fault());
  printf("%s,%u,%u,%u,%u,%u,%u\n",label,capture,refs,after,rejected,restored,unsigned(gate.reason()));
}

int main(){
  edges();
  m2local::Frame f{};
  f.healthy=true;
  for(auto& v:f.acc)assert(scanf("%hd",&v)==1);
  for(auto& v:f.gyro)assert(scanf("%hd",&v)==1);
  for(auto& v:f.q)assert(scanf("%f",&v)==1);
  puts("test,capture,reference,output_from_125,rejected_packets,restored,reason");
  replay(f,Trial::Legacy,"legacy");
  replay(f,Trial::Healthy,"fresh",base+12);
  replay(f,Trial::Healthy,"clock_wrap",0xffff0000ULL);
  replay(f,Trial::OldBoard,"old_incarnation");
  replay(f,Trial::OldHost,"old_host");
  replay(f,Trial::OldLink,"old_link");
  replay(f,Trial::NoPermit,"no_approval");
  replay(f,Trial::Reconnect,"reconnect_during_commit");
  replay(f,Trial::Stop,"stop_during_commit");
  replay(f,Trial::Frozen,"clock_full_turn_during_commit");
  replay(f,Trial::ReusedIdentity,"reused_all_negative_control");
}
