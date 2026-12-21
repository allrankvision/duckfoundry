#include <cassert>
#include <initializer_list>
#include <cstdint>
#include "m2_rt.h"
int main() {
 using namespace m2rt;
 for(unsigned r=0;r<7;r++)for(unsigned i=1;i<=5;i++)for(unsigned time:{0u,2699u,2700u,3399u,3400u}){
   assert(retry(r,true,i,time,false,true)==(r>=1&&r<=3&&i<4&&time<3400));
   assert(retry(r,false,i,time,false,true)==(r==3&&i<3&&time<2700));
   assert(!retry(r,true,i,time,true,true));assert(!retry(r,true,i,time,false,false));
 }
 sample(2,3001,4,true);sample(0,3002,0,false);sample(1,3003,5,true);
 assert(m[1]==3&&m[2]==2&&m[3]==1&&m[4]==3001&&m[5]==4&&m[6]==2&&m[7]==0);
 recording=true;
 for(unsigned i=0;i<500;i++)report(3000+i,0,2,i%2,3,i%2?0:3,0,512,262,0x40100,1512);
 assert(m[11]==500&&m[12]==250&&m[13]==500&&m[14]==250&&m[15]==500&&m[16]==500&&m[17]==250);
 assert(m[78]==3000&&m[122]==3011&&m[126]==3000&&m[138]==3006);
 for(unsigned i=1;i<=13;i++)report(3999,i,1,true,0,0,512,512,47,0x40100,10);
 assert(m[73]==1&&m[78]==3000);
 recording=false;report(4000,0,1,true,0,0,512,512,47,0x40100,10);assert(m[13]==500);
}
