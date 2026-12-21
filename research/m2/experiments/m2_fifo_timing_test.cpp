// Host model. Ticks are deliberately synthetic and are never performance data.
#include "m2_fifo_timing.h"
#include <cassert>
#include <cstdio>
#ifdef NDEBUG
#error assertions required
#endif
using namespace m2tx;
struct Queue {
  unsigned mode=0,head=0,n=0,peeks=0;
  uint8_t bytes[1024];
  void init(){head=n=peeks=0;}
  unsigned size(){return n;}
  unsigned put(const uint8_t* p,unsigned len){
    if(mode==1)return 0;
    assert(n+len<=1024);
    for(unsigned j=0;j<len;++j)bytes[(head+n+j)%1024]=p[j];
    n+=len;
    return len;
  }
  unsigned get(uint8_t* p,unsigned len){
    if(p && mode==2)return 0;
    assert(n>=len);
    if(p)for(unsigned j=0;j<len;++j)p[j]=bytes[(head+j)%1024];
    head=(head+len)%1024;n-=len;
    if(p && mode==3)p[0]^=1;
    return len;
  }
  unsigned peek(uint8_t* p,unsigned len){
    assert(n>=len);
    ++peeks;
    if(peeks==2 && mode==4)return 0;
    for(unsigned j=0;j<len;++j)p[j]=bytes[(head+j)%1024];
    if(mode==5)p[len-1]^=1;
    return len;
  }
};
int main(int argc,char**){
  Queue q;
  Scratch scratch;
  Timing r;
  uint8_t packet[113];
  assert(fread(packet,1,113,stdin)==113 && getchar()==EOF);
  uint64_t time=0;
  auto tick=[&](){return time+=7;};
  for(unsigned i=0;i<1024;++i)for(unsigned chunk=1;chunk<=8;chunk+=7)
    for(int checked=0;checked<=1;++checked){
      unsigned reads=0;
      auto clock=[&]()->uint64_t{
        unsigned k=reads++;
        if(k>1)assert(q.peeks==(k-1)/2);
        return (1ULL<<32)-10+uint64_t(k)*k;
      };
      assert(measure(q,scratch,packet,i,chunk,checked,clock,r)==Done);
      if(argc==2)assert(fwrite(&r,1,sizeof r,stdout)==sizeof r);
      assert(r.status==Done && r.baseline==1 && r.start==i && r.chunk==chunk);
      assert(r.guarded==unsigned(checked) && r.count==(chunk==1?113:15));
      assert(reads==2*r.count+2 && q.head==(i+113)%1024);
      for(unsigned j=0;j<113;++j)assert(r.elapsed[j]==(j<r.count?5+4*j:0));
    }
  for(unsigned fault=1;fault<=5;++fault){
    q.mode=fault;
    assert(measure(q,scratch,packet,999,8,true,tick,r)==
           (fault==1?Setup:fault<=3?Consume:Inspect));
    assert(r.status!=Done);
  }
  q.mode=0;
  assert(measure(q,scratch,packet,1024,8,true,tick,r)==BadInput);
  assert(measure(q,scratch,packet,0,0,true,tick,r)==BadInput);
  assert(measure(q,scratch,packet,0,1,true,[]{return 42ULL;},r)==Clock);
  for(unsigned pos=1;pos<32;++pos){
    unsigned k=0;
    auto rollback=[&]()->uint64_t{return k++==pos?0:100+k;};
    assert(measure(q,scratch,packet,0,8,true,rollback,r)==Clock);
    assert(r.status!=Done);
  }
  for(unsigned pos=1;pos<32;pos+=2){
    unsigned k=0;
    auto gap=[&]()->uint64_t{return k++==pos?(1ULL<<33):100+k;};
    assert(measure(q,scratch,packet,0,8,true,gap,r)==Clock);
  }
  if(argc==1)puts("4096 complete, 55 rejected");
}
