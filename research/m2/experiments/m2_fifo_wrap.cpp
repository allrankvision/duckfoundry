// RAM-only model of the non-consuming ring_buf_peek contract.
#include "m2_fifo_peek.h"
#include <algorithm>
#include <cassert>
#include <cstdio>
#ifdef NDEBUG
#error assertions required
#endif

static constexpr unsigned size=1024;
static m2tx::Scratch scratch;
static uint8_t packet[113];

static void check(unsigned start,unsigned chunk,int truncate){
  uint8_t ring[size]{};
  for(unsigned j=0;j<113;++j)ring[(start+j)%size]=packet[j];
  m2restart::Submission sub{};
  uint16_t goals[15];
  for(unsigned j=0;j<15;++j)goals[j]=2001+5*j;
  m2tx::Goal goal(sub,goals);
  uint8_t slice[8];
  unsigned read=0,copied=0;
  while(read<113){
    const unsigned n=std::min(8u,113-read);
    auto peek=[&](uint8_t* out,size_t count){
      assert(count==(read?n:113));
      if(int(read)==truncate)--count;
      for(unsigned j=0;j<count;++j)out[j]=ring[(start+read+j)%size];
      copied+=count;
      return count;
    };
    bool ok=m2tx::inspect(goal,sub,scratch,113-read,slice,n,peek);
    if(int(read)==truncate){
      assert(!ok);
      truncate=-1;
      assert(!m2tx::inspect(goal,sub,scratch,113-read,slice,n,peek));
      return;
    }
    assert(ok && !memcmp(slice,packet+read,n));
    unsigned accepted=std::min(chunk,n);
    assert(goal.advance(accepted,n));
    read+=accepted;
  }
  assert(truncate<0 && copied==(chunk==8?218u:981u));
}

int main(){
  assert(fread(packet,1,sizeof packet,stdin)==sizeof packet && getchar()==EOF);
  for(unsigned start=0;start<size;++start){
    check(start,8,-1);
    check(start,1,-1);
  }
  for(int pos=0;pos<113;++pos)check(997,1,pos);
  for(int pos=0;pos<113;pos+=8)check(997,8,pos);
  puts("2048 complete, 128 truncated");
}
