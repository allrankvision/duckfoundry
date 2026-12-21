// Appended by the offline verifier to the archived fake-UART translation unit.
#include "m2_voltage_span.h"
using m2voltage::Span;
void spans(){
  constexpr uint32_t run=8, start=9774, count=2004;
  // Freeze a normal control and compare every paired and periodic report
  // (synthetic phases 53 and 99). A one-tick dip is between those reports.
  StatusSurvey control[21]{};
  VoltagePacket periodic[21]{};
  for(int k=0;k<=15;k++){
    survey={}; replyIssues=0; seq=start-1;
    Span span(run,start,count);
    unsigned pairs=0,voltages=0;
    for(uint32_t j=0;j<count;j++){
      now=j*10000;
      const bool dip=k && j==1010;
      auto row=sample(k?k-1:0,0,dip?74:81);
      assert(row.median==8100);
      assert(span.observe(run,start+j,row.window));
      if(j%100==53){
        if(k)assert(!memcmp(&control[pairs],&survey,sizeof survey));
        else control[pairs]=survey;
        ++pairs;
      }
      if(j%100==99){
        if(k)assert(!memcmp(&periodic[voltages],&row.periodic,sizeof row.periodic));
        else periodic[voltages]=row.periodic;
        ++voltages;
      }
      if(j+1<count)assert(!span.read(run,start,count));
    }
    assert(pairs==20 && voltages==20 && !replyIssues && survey.complete==count);
    const auto* r=span.read(run,start,count);
    assert(r && !r->quality.count && r->excursion.count==unsigned(k!=0));
    if(k){
      assert(r->excursion.first==start+1010 && r->outside==(1u<<(k-1)));
      assert(r->excursion.evidence.deciV[k-1]==74);
    }
    for(int i=0;i<15;i++){
      auto& a=r->axes[i];
      assert(a.valid==count && a.high==81 && a.highAt==start);
      assert(a.low==(i+1==k?74:81) && a.lowAt==start+(i+1==k?1010:0));
    }
    assert(!span.read(0,start,count) && !span.read(run,start+1,count) && !span.read(run,start,count-1));
  }
  // Check every possible single-tick position, including both endpoints.
  auto clean=sample(0,0).window;
  auto high=sample(0,0,87).window;
  for(unsigned dip=0;dip<count;dip++){
    Span span(run,start,count);
    for(unsigned j=0;j<count;j++) assert(span.observe(run,start+j,j==dip?high:clean));
    auto r=span.read(run,start,count);
    assert(r && r->excursion.first==start+dip && r->axes[0].highAt==start+dip && r->axes[0].high==87);
  }
  Span mixed(run,UINT32_MAX,5);
  assert(mixed.observe(run,UINT32_MAX,sample(1,6).window));
  assert(mixed.observe(run,0,sample(2,1,72).window));
  assert(mixed.observe(run,1,sample(3,7,88).window));
  assert(mixed.observe(run,2,sample(4,0,0).window));
  assert(mixed.observe(run,3,clean));
  auto r=mixed.read(run,UINT32_MAX,5);
  assert(r && r->quality.count==4 && r->quality.first==UINT32_MAX && r->missing==2);
  assert(r->alarm==4 && r->ambiguous==8 && r->invalid==16 && r->outside==4);
  assert(r->excursion.count==1 && !r->excursion.first && r->axes[2].low==72);
  assert(r->axes[1].valid==4 && r->axes[3].valid==4 && r->axes[3].high==81 && r->axes[4].valid==4);
  for(unsigned j=0;j<3;j++){
    Span bad(run,1,2);
    assert(bad.observe(run,1,clean));
    assert(!bad.observe(j==2?run+1:run,j==0?1:(j==1?3:2),clean));
    assert(!bad.observe(run,2,clean) && !bad.read(run,1,2));
  }
  printf("voltage span: 15 hidden dips, 2004 positions, mixed faults and wrap, %zu bytes\n",sizeof(Span));
}
