// Only the child calls the archived code. Parent has no serial or stop API.
#include "m2_tx_observer.h"
#include <chrono>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
using namespace txwatch;
static Page *page;
#define M2_OBSERVE_TRIP
#include "m2_tx_trip.cpp"

using Clock=std::chrono::steady_clock;
static Clock::time_point start;
static int64_t elapsed(){
  return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-start).count();
}
static int gate,truth;
static unsigned site;
static void pauseAt(unsigned where){
  if(site!=where)return;
  site=0;
  int64_t when=elapsed();
  if(write(truth,&when,sizeof when)!=sizeof when)_exit(10);
  char c;
  if(read(gate,&c,1)!=1 || c!='r')_exit(9);
}
static void worker(unsigned block,unsigned missing,unsigned joint,bool shortGoal){
  site=block;
  reset(0);
  for(unsigned i=0;i<15;++i){
    motors[i].id=MOTOR_IDS[i];survey.liveVoltage[i]=80;survey.liveTemp[i]=25;
  }
  if(missing&1)s.servoMask^=1u<<joint;
  if(missing&2)pairValid^=1u<<joint;
  if(shortGoal)Serial1.accept=112;
  check();
  if(!reason){
    uint16_t raw[15];std::fill_n(raw,15,2047);
    uint32_t writes=0;submit(raw,writes);
  }
  if(reason)trip(61); // A later stop must not replace the original context.
  page->mark(Returned);
  _exit(site?8:0);
}
static void trial(unsigned id,unsigned block,unsigned missing,unsigned joint,
                  bool shortGoal,unsigned delay){
  void *mem=mmap(nullptr,sizeof(Page),PROT_READ|PROT_WRITE,MAP_ANON|MAP_SHARED,-1,0);
  assert(mem!=MAP_FAILED);
  page=new(mem) Page(id,42);
  int f[2];assert(pipe(f)==0);
  int g[2];assert(pipe(g)==0);truth=g[1];
  gate=f[0];
  Deadline watch(id,42,75000);
  start=Clock::now();
  pid_t pid=fork();assert(pid>=0);
  if(!pid){close(f[1]);close(g[0]);worker(block,missing,joint,shortGoal);}
  close(f[0]);close(g[1]);
  Snapshot x{};
  assert(!page->read(id+1,42,x) && !page->read(id,41,x));
  if(delay>75000)usleep(delay);
  int64_t at=0,entered=-1;
  if(delay){
    // No injected site or communication from the child is used to expire.
    while(watch.pending(*page,at=elapsed()))usleep(100);
    x=watch.first();
  }else{
    // Untimed test cases only check that each marker is readable.
    do{
      assert(page->read(id,42,x));
      at=elapsed();
      assert(at<2000000);
      if(unsigned(x.stage)==(block?block:unsigned(Returned)))break;
      usleep(100);
    }while(true);
  }
  const unsigned why=missing?51:shortGoal?57:0;
  const unsigned mask=(missing&1?32:0)|(missing&2?512:0);
  assert(unsigned(x.stage)==(block?block:unsigned(Returned)) && x.reason==why && x.mask==mask);
  // Ground truth is consulted only after the observation, before resumption.
  if(block){
    assert(read(g[0],&entered,sizeof entered)==sizeof entered);
    if(delay)assert(entered>=0 && entered<75000);
    Snapshot held{};
    assert(page->read(id,42,held) && held.stage==x.stage &&
           held.reason==why && held.mask==mask);
    assert(write(f[1],"r",1)==1);
  }
  close(g[0]);
  close(f[1]);
  int status=0;assert(waitpid(pid,&status,0)==pid && status==0);
  Snapshot last{};
  assert(page->read(id,42,last) && last.stage==Returned &&
         last.reason==why && last.mask==mask);
  if(delay){
    assert(!watch.pending(*page,elapsed()) && watch.first().stage==x.stage);
  }
  std::printf("%u %u %u %u %u %u %lld %lld %u %u %u\n",id,block,missing,joint,
    unsigned(shortGoal),delay,(long long)at,(long long)entered,unsigned(x.stage),x.reason,x.mask);
  page->~Page();assert(munmap(mem,sizeof(Page))==0);
}
int main(){
  Page test(1,42);
  Deadline exact(1,42,75000), rollback(1,42,75000), wrong(2,42,75000);
  assert(!wrong.pending(test,1));
  assert(rollback.pending(test,2) && !rollback.pending(test,1));
  assert(exact.pending(test,74999) && !exact.pending(test,75000));
  test.fault(51,544);test.fault(61,0);
  Snapshot snap{};
  assert(test.read(1,42,snap) && snap.reason==51 && snap.mask==544);
  assert(!exact.pending(test,75001) && exact.first().stage==Initial);
  unsigned id=0;
  for(unsigned block:{1u,2u}){
    for(unsigned j=0;j<15;++j)for(unsigned m=1;m<=3;++m)trial(++id,block,m,j,false,0);
    trial(++id,block,0,0,true,0);
  }
  for(unsigned block:{3u,4u,5u})trial(++id,block,0,0,false,0);
  trial(++id,0,0,0,false,0);
  for(unsigned block=1;block<=5;++block)
    for(unsigned delay:{75000u,105000u})trial(++id,block,block<3?3:0,0,false,delay);
}
