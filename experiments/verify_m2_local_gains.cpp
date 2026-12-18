#include <cassert>
#include <cstdio>
#include <cstdlib>
#include "m2_local_gains.h"
using namespace m2local;
static unsigned restore(Gains& g,uint32_t& t,int dropped=-1){
  unsigned done=0, attempts=0;
  while(!g.clean()){
    t+=10000;
    auto tx=g.next(t,true,false,true);
    assert(tx.op==Op::RestoreAndRead && tx.channel<14 && tx.kp==5 && tx.kd==10);
    bool ok=tx.channel!=dropped;
    if(!ok)dropped=-1;
    else{
      assert(!(done&(1u<<tx.channel)));
      done|=1u<<tx.channel;
    }
    g.answer(t+500,tx.op,tx.channel,ok,true,5,10);
    assert(++attempts<=15);
  }
  return done;
}
int main(){
  uint32_t t=0xffff0000u;
  Gains g;
  for(unsigned n=0;n<5;++n){
    for(unsigned i=0;i<43;++i){
      auto tx=g.next(t,true,true,true);
      assert(tx.channel==(i<15?i:(i-15)/2));
      assert(tx.op==(i<15?Op::VerifyOff:(i-15)%2?Op::ReadLive:Op::SetLive));
      g.answer(t+700,tx.op,tx.channel,true,true,tx.kp,tx.kd);
      t+=10000;
    }
    assert(g.ready() && !g.clean());
    if(n==0)for(int j=0;j<14;++j){
      Gains broken=g; broken.release(false);
      assert(restore(broken,t,j)==0x3fff && broken.fault());
      assert(broken.next(t,true,true,true).op==Op::None && !broken.ready());
    }
    g.release(false);
    assert(restore(g,t)==0x3fff && !g.fault());
  }
  for(unsigned k=0;k<43;++k){
    Gains failed;
    for(unsigned i=0;i<=k;++i){
      auto tx=failed.next(t,true,true,true);
      failed.answer(t+700,tx.op,tx.channel,i!=k,true,tx.kp,tx.kd);
      t+=10000;
    }
    assert(failed.fault() && !failed.ready());
    assert(restore(failed,t)==(k<15?0u:(1u<<((k-15)/2+1))-1));
    assert(failed.next(t,true,true,true).op==Op::None);
  }
  for(unsigned k=0;k<5;++k){
    Gains failed;
    auto tx=failed.next(t,true,true,true);
    failed.answer(t+(k==0?20001:100),tx.op,k==1?1:0,true,k!=2,k==3?24:5,k==4?0:10);
    assert(failed.fault());
  }
  puts("5 preparation and restore sequences; 43 setup faults, 14 rollback retries, 5 bad replies");
}
