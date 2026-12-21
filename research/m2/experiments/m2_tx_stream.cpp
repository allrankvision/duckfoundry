// Host-only integration with the pinned yaw01 guard and fake port.
#include "m2_tx_stream.h"
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <cassert>
#include <cstdio>
#include <new>
using namespace txstream;
struct Bound {
  StreamPage *stream;
  Key key;
  void mark(Stage stage){assert(stream->mark(key,stage));}
  void fault(uint32_t reason,uint32_t mask){assert(stream->fault(key,reason,mask));}
};
static Bound *page;
#define M2_OBSERVE_TRIP
#include "m2_tx_trip.cpp"

static int go, ack;
static void sendByte(int fd,unsigned v){
  unsigned char c=v;assert(write(fd,&c,1)==1);
}
static void expectByte(int fd,unsigned v){
  unsigned char c=0;assert(read(fd,&c,1)==1 && c==v);
}
static void freeze(unsigned site){
  sendByte(ack,site);
  expectByte(go,site);
}
static void pauseAt(unsigned site){
  if(site==1 || site==2)freeze(10+site);
}
static void complete(StreamPage& p,Key k){
  assert(p.mark(k,GoalLock) && p.mark(k,GoalWrite) &&
         p.mark(k,GoalFlush) && p.mark(k,Returned));
}
static void boundaries(){
  // Negative control: publishing a frame then clearing the old status.
  struct { unsigned frame,reason; } naive{41,51};
  naive.frame=42;
  assert(naive.frame==42 && naive.reason==51);
  naive.reason=0;
  assert(!StreamPage::follows(UINT32_MAX,0));
  assert(StreamPage::follows(UINT32_MAX-1,UINT32_MAX));
  for(unsigned where:{3u,4u}){
    StreamPage p(9);
    Key a{9,1,0xfffffffeu},b{9,2,0xffffffffu},c{9,3,0};
    assert(p.begin(a) && !p.begin(b) && !p.mark(a,Returned));
    complete(p,a);
    for(uint32_t f:{a.frame,a.frame-1,a.frame+0x80000000u})
      assert(!p.begin({9,2,f}));
    View out{};
    assert(!p.read(a,out,[&](unsigned point){
      if(point!=where)return;
      assert(p.begin(b));complete(p,b);
      assert(p.begin(c) && p.fault(c,51,544));
    }));
    assert(!out.mask && !out.reason && out.stage==Initial);
    assert(!p.mark(a,GoalLock) && !p.fault(a,57,0) && !p.fault(c,61,0));
    assert(!p.read({8,3,0},out) && !p.read({9,1,0},out));
    assert(p.read(c,out) && out.mask==544 && out.reason==51);
    assert(!p.begin({9,4,1}));
  }
  StreamPage wrap(17);
  Key old{17,1,0};
  assert(wrap.begin(old));complete(wrap,old);
  for(unsigned i=2;i<=5;++i){
    Key k{17,i,(i-1)*0x40000000u};
    assert(wrap.begin(k));complete(wrap,k);
  }
  View v{};
  assert(!wrap.read(old,v) && !wrap.fault(old,51,32));
  assert(wrap.read({17,5,0},v) && !v.reason);
  StreamPage late(8);
  Key before{8,1,10},now{8,2,11};
  assert(late.begin(before));complete(late,before);
  assert(late.begin(now) && late.mark(now,GoalLock));
  assert(!late.mark(before,GoalWrite) && !late.fault(before,51,32));
  assert(late.mark(now,GoalWrite) && late.mark(now,GoalFlush));
  assert(!late.mark(before,Returned) && !late.begin({8,3,12}));
  assert(late.read(now,v) && v.stage==GoalFlush && !v.reason);
  assert(late.mark(now,Returned) && late.begin({8,3,12}));
}
static Key key(unsigned id,unsigned n){
  return {id,n,0xfffffff0u+n*3u};
}
constexpr unsigned frames=64;
static void worker(StreamPage* p,unsigned id,unsigned missing,unsigned joint){
  reset(0);
  for(unsigned i=0;i<15;++i){
    motors[i].id=MOTOR_IDS[i];survey.liveVoltage[i]=80;survey.liveTemp[i]=25;
  }
  uint16_t raw[15];std::fill_n(raw,15,2047);
  uint32_t writes=0;
  for(unsigned i=1;i<=frames;++i){
    Bound current{p,key(id,i)};
    page=&current;
    s.seq=current.key.frame;
    assert(p->begin(current.key,freeze));
    if(i==frames){
      if(missing&1)s.servoMask^=1u<<joint;
      if(missing&2)pairValid^=1u<<joint;
      if(!missing)Serial1.accept=112;
    }
    check();
    if(!reason)submit(raw,writes);
    current.mark(Returned);
    assert(!p->fault(current.key,61,0));
    freeze(9);
  }
  assert(!p->begin(key(id,frames+1)));
  assert(reason==(missing?51u:57u));
  _exit(0);
}
static void observe(unsigned id,unsigned missing,unsigned joint){
  void* ptr=mmap(nullptr,sizeof(StreamPage),PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANON,-1,0);
  assert(ptr!=MAP_FAILED);
  auto p=new(ptr) StreamPage(id);
  int a[2],b[2];assert(pipe(a)==0 && pipe(b)==0);
  pid_t pid=fork();assert(pid>=0);
  if(!pid){
    close(a[1]);close(b[0]);go=a[0];ack=b[1];
    worker(p,id,missing,joint);
  }
  close(a[0]);close(b[1]);
  View v{};
  const unsigned why=missing?51:57;
  const unsigned mask=(missing&1?32:0)|(missing&2?512:0);
  for(unsigned i=1;i<=frames;++i){
    auto k=key(id,i);
    for(unsigned point:{1u,2u}){
      expectByte(b[0],point);
      assert(!p->read(k,v) && !v.reason && !v.mask);
      if(i>1)assert(p->read(key(id,i-1),v) && v.stage==Returned && !v.reason);
      if(i>2)assert(!p->read(key(id,i-2),v));
      sendByte(a[1],point);
    }
    if(i==frames)for(unsigned point:{11u,12u}){
      expectByte(b[0],point);
      assert(p->read(k,v) && unsigned(v.stage)==point-10 && v.reason==why && v.mask==mask);
      sendByte(a[1],point);
    }
    expectByte(b[0],9);
    assert(p->read(k,v) && v.stage==Returned &&
           v.reason==(i==frames?why:0) && v.mask==(i==frames?mask:0));
    assert(!p->read(key(id,i-1),v));
    sendByte(a[1],9);
  }
  close(a[1]);close(b[0]);
  int status;assert(waitpid(pid,&status,0)==pid && status==0);
  assert(p->read(key(id,frames),v) && v.reason==why && v.mask==mask);
  std::printf("%u %u %u %u %u %u %u\n",id,missing,joint,frames,frames*2,v.reason,v.mask);
  p->~StreamPage();assert(munmap(ptr,sizeof(StreamPage))==0);
}
int main(){
  boundaries();
  unsigned id=0;
  for(unsigned m=1;m<=3;++m)
    for(unsigned j=0;j<15;++j)observe(++id,m,j);
  observe(++id,0,0);
}
